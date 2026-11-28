"""Transporte: sesión SSH con `bridge.py` (ADR-0004) o consola (`--dry-run`). Borde con la red."""
import json
import queue
import subprocess
import sys
import threading
import time

from . import protocol


def ssh_command(ssh_cfg):
    remote = (f"ROS_DOMAIN_ID={int(ssh_cfg.ros_domain_id)} bash -c "
              f"'source /opt/ros/{ssh_cfg.ros_distro}/setup.bash && "
              f"exec python3 -u {ssh_cfg.bridge_path}'")
    return ["ssh", "-T", "-o", "BatchMode=yes",
            "-o", f"ConnectTimeout={int(ssh_cfg.connect_timeout_s)}",
            "-o", "ServerAliveInterval=1", "-o", "ServerAliveCountMax=3",
            ssh_cfg.host, remote]


class SshTransport:
    def __init__(self, ssh_cfg, log=print):
        self.cfg = ssh_cfg
        self.log = log
        self.proc = None
        self.inbox = queue.Queue()
        self.started_at = None

    def start(self):
        self.proc = subprocess.Popen(ssh_command(self.cfg), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, bufsize=1)
        self.started_at = time.monotonic()
        threading.Thread(target=self._pump, args=(self.proc.stdout, True), daemon=True).start()
        threading.Thread(target=self._pump, args=(self.proc.stderr, False), daemon=True).start()

    def _pump(self, stream, is_stdout):
        for line in stream:
            if is_stdout:
                m = protocol.decode(line)
                if m is not None:
                    self.inbox.put(m)
                else:
                    self.log(f"[nuc stdout no válido] {line.rstrip()}")
            else:
                self.log(f"[nuc] {line.rstrip()}")

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def send(self, msg):
        if not self.alive():
            return False
        try:
            self.proc.stdin.write(protocol.encode(msg))
            self.proc.stdin.flush()
            return True
        except (BrokenPipeError, OSError):
            return False

    def receive(self):
        out = []
        while True:
            try:
                out.append(self.inbox.get_nowait())
            except queue.Empty:
                return out

    def close(self):
        if self.proc is None:
            return
        try:
            self.proc.stdin.close()      # EOF ⇒ el puente publica cero y sale (ROS-04)
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()
        self.proc = None


class ConsoleTransport:
    """`--dry-run`: imprime lo que mandaría y simula un puente que responde."""

    def __init__(self, log=print):
        self.log = log
        self.inbox = queue.Queue()
        self.started_at = None
        self._alive = False

    def start(self):
        self._alive = True
        self.started_at = time.monotonic()
        self.inbox.put({"v": 2, "t": "ready", "topic": "(dry-run)", "ros_domain_id": None,
                        "gate_state": "SIMULADO", "other_publishers": 0})

    def alive(self):
        return self._alive

    def send(self, msg):
        print(json.dumps(msg, separators=(",", ":")), file=sys.stdout, flush=True)
        if msg["t"] == "arm":
            self.inbox.put({"v": 2, "t": "arm_result", "success": True, "message": "armado (dry-run)"})
        elif msg["t"] == "cmd":
            self._last = (msg["linear"]["x"], msg["linear"]["y"], msg["angular"]["z"])
        return True

    def _fake_telemetry(self):
        """Telemetría simulada: odom = último comando; scan = un cuarto de 4 × 3 m."""
        import math
        now = time.monotonic()
        if now - getattr(self, "_t_tel", 0.0) < 0.2:
            return
        self._t_tel = now
        vx, vy, wz = getattr(self, "_last", (0.0, 0.0, 0.0))
        self.inbox.put({"v": 2, "t": "odom", "vx": vx, "vy": vy, "wz": wz})
        r = []
        for i in range(180):
            a = math.radians(-180 + (i + 0.5) * 2)
            c, s_ = math.cos(a), math.sin(a)
            dx = (2.5 if c > 0 else 1.5) / abs(c) if abs(c) > 1e-6 else 1e9
            dy = (1.5 if s_ > 0 else 1.5) / abs(s_) if abs(s_) > 1e-6 else 1e9
            r.append(int(min(dx, dy) * 100))
        self.inbox.put({"v": 2, "t": "scan", "frame": "base_link", "angle_min_deg": -180,
                        "step_deg": 2, "r_cm": r, "max_m": 12.0})

    def receive(self):
        if self._alive:
            self._fake_telemetry()
        out = []
        while True:
            try:
                out.append(self.inbox.get_nowait())
            except queue.Empty:
                return out

    def close(self):
        self._alive = False
