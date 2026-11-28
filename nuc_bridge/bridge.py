#!/usr/bin/env python3
"""Puente de teleoperación Steam Deck → ROS 2 (lado NUC), según docs/interfaz-teleop.md (ICD v1.0).

Lo lanza la propia sesión SSH de la Deck; vive solo mientras dura la sesión.
- stdin:  líneas JSON de la Deck (`cmd`, `estop`, `arm`).
- stdout: líneas JSON hacia la Deck (`ready`, `arm_result`, `state`).
- stderr: log en texto.

Entra a la cadena del equipo por `/cmd_vel_nav` (Twist), así que todo pasa por su
`motion_safety_gate`. No publica en topics de otros nodos ni toca su configuración.

Estructura: `BridgeCore` es lógica pura (sin ROS, probada con pytest); `main()` la conecta a rclpy.
Dependencias: solo Python estándar + rclpy, geometry_msgs, std_msgs, std_srvs (ROS-07).
"""
import argparse
import json
import math
import os
import queue
import signal
import sys
import threading
import time

SCHEMA_V = 2
MAX_LINEAR = 0.35     # m/s, techo bajo los 0.40 del gate (ADR-0003)
MAX_ANGULAR = 0.60    # rad/s, techo bajo los 0.70 del gate (ADR-0003)
WATCHDOG_S = 0.30     # ROS-01: menor que los 0.5 s del gate
EOF_ZERO_S = 0.30     # ROS-04
STATE_PERIOD_S = 1.0
ODOM_PERIOD_S = 0.1   # ROS-11: odom ≤ 10 Hz
SCAN_PERIOD_S = 0.2   # ROS-11: scan ≤ 5 Hz
SCAN_BINS = 360       # sectores de 1° (ICD v1.3; antes 180 de 2°)
LASER_DEFAULT = (0.185, 0.0, math.pi / 2)   # TF base_link -> laser medida el 2026-11-27
ZERO = (0.0, 0.0, 0.0)


def log(msg):
    try:
        print(f"[deck_teleop_bridge] {msg}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass   # stderr cerrado (se cayó la sesión SSH): el log no debe tumbar el puente


def _clamp(v, m):
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        return 0.0
    return max(-m, min(m, float(v)))


def saturate(msg):
    """ROS-06: (vx, vy, wz) saturados; el resto de los campos se descarta (queda en cero)."""
    lin = msg.get("linear") or {}
    ang = msg.get("angular") or {}
    return (_clamp(lin.get("x", 0.0), MAX_LINEAR),
            _clamp(lin.get("y", 0.0), MAX_LINEAR),
            _clamp(ang.get("z", 0.0), MAX_ANGULAR))


def is_zero(cmd):
    return all(abs(c) <= 1e-9 for c in cmd)


def reduce_scan(angle_min, angle_inc, ranges, range_min, range_max, tf=LASER_DEFAULT,
                bins=SCAN_BINS):
    """LaserScan → `bins` distancias (cm) en base_link: el punto más cercano de cada sector.

    `tf` = (tx, ty, yaw) de base_link → laser. Sector i cubre [-180° + i·360/bins, …).
    0 = sin lectura. Puntos fuera de [range_min, range_max] o no finitos se ignoran."""
    tx, ty, yaw = tf
    c, s_ = math.cos(yaw), math.sin(yaw)
    out = [0] * bins
    step = 2 * math.pi / bins
    for i, r in enumerate(ranges):
        if not (isinstance(r, (int, float)) and math.isfinite(r)) or r < range_min or r > range_max:
            continue
        a = angle_min + i * angle_inc
        lx, ly = r * math.cos(a), r * math.sin(a)
        x, y = tx + c * lx - s_ * ly, ty + s_ * lx + c * ly
        k = int((math.atan2(y, x) + math.pi) / step) % bins
        d = int(round(math.hypot(x, y) * 100))
        if d > 0 and (out[k] == 0 or d < out[k]):
            out[k] = d
    return out


class BridgeCore:
    """Lógica del puente, sin E/S. Cada método devuelve una lista de acciones:

    ("publish", (vx, vy, wz))   publicar en el topic de velocidad
    ("call", "arm" | "disarm")  llamar al servicio del gate
    ("send", dict)              escribir una línea JSON hacia la Deck
    """

    def __init__(self, topic="/cmd_vel_nav", ros_distro="jazzy", ros_domain_id=None, telemetry=True):
        self.topic = topic
        self.ros_distro = ros_distro
        self.ros_domain_id = ros_domain_id
        self.session_armed = False   # la sesión nunca arma sola: hace falta `arm` (ROS-04, ICD 4.3)
        self.estop = False
        self.arm_pending = False
        self.last_seq = -1
        self.last_cmd_rx = None
        self.moving = False          # el último comando publicado no fue cero
        self.dropped = 0
        self.watchdog_fired = False
        self.gate_state = None
        self.motion_enabled = None
        self.other_publishers = 0
        self.last_state_tx = None
        self.telemetry = telemetry
        self.last_odom_tx = None
        self.last_scan_tx = None

    # ------------------------------------------------------------ salida inicial
    def ready(self):
        return [("send", {"v": SCHEMA_V, "t": "ready", "ros_distro": self.ros_distro,
                          "ros_domain_id": self.ros_domain_id, "topic": self.topic,
                          "msg_type": "geometry_msgs/msg/Twist", "gate_state": self.gate_state,
                          "other_publishers": self.other_publishers})]

    # ------------------------------------------------------------ entrada
    @staticmethod
    def parse(line):
        """dict válido o None (ROS-05: JSON inválido, `v` o `t` desconocidos)."""
        try:
            msg = json.loads(line)
        except (ValueError, TypeError):
            log(f"descartado (JSON inválido): {line[:80]!r}")
            return None
        if not isinstance(msg, dict) or msg.get("v") != SCHEMA_V:
            log(f"descartado (v desconocido): {str(line)[:80]!r}")
            return None
        if msg.get("t") not in ("cmd", "estop", "arm"):
            log(f"descartado (t desconocido): {str(line)[:80]!r}")
            return None
        return msg

    def process_lines(self, lines, now):
        """Procesa todo lo que llegó en este ciclo. Anti-atraso: de los `cmd` solo se aplica
        el de mayor `seq`; `estop` y `arm` se aplican todos, en orden."""
        actions = []
        best = None
        for line in lines:
            msg = self.parse(line)
            if msg is None:
                continue
            if msg["t"] == "cmd":
                seq = msg.get("seq")
                if not isinstance(seq, int):
                    log("descartado (cmd sin seq entero)")
                    continue
                if best is not None:
                    self.dropped += 1
                    if seq <= best.get("seq", -1):
                        continue
                best = msg
            elif msg["t"] == "estop":
                actions += self.on_estop(bool(msg.get("active")))
            elif msg["t"] == "arm":
                actions += self.on_arm()
        if best is not None:
            actions += self.on_cmd(best, now)
        return actions

    def on_cmd(self, msg, now):
        seq = msg["seq"]
        if seq <= self.last_seq:
            self.dropped += 1          # atrasado respecto a lo ya aplicado
            return []
        self.last_seq = seq
        self.last_cmd_rx = now
        self.watchdog_fired = False
        if self.estop or not self.session_armed or self.other_publishers > 0:
            return []
        cmd = saturate(msg)
        self.moving = not is_zero(cmd)
        return [("publish", cmd)]

    def on_estop(self, active):
        if active:
            was = self.estop
            self.estop = True
            self.session_armed = False
            self.moving = False
            acts = [("publish", ZERO)]
            if not was:
                acts.append(("call", "disarm"))
            return acts
        self.estop = False        # liberar el e-stop no arma: hace falta `arm`
        return []

    def on_arm(self):
        if self.arm_pending:
            return []
        self.estop = False
        self.arm_pending = True
        self.moving = False
        return [("publish", ZERO), ("call", "arm")]

    def on_arm_result(self, success, message):
        self.arm_pending = False
        self.session_armed = bool(success)
        acts = []
        if success:
            acts.append(("publish", ZERO))   # el gate exige un comando neutral tras armar
        acts.append(("send", {"v": SCHEMA_V, "t": "arm_result", "success": bool(success),
                              "message": str(message)}))
        return acts

    # ------------------------------------------------------------ periódico
    def tick(self, now):
        acts = []
        # ROS-01: watchdog
        if (self.moving and self.last_cmd_rx is not None
                and now - self.last_cmd_rx > WATCHDOG_S):
            self.moving = False
            self.watchdog_fired = True
            acts.append(("publish", ZERO))
            log("watchdog: sin cmd en %.0f ms -> cero" % (WATCHDOG_S * 1000))
        # ROS-02: si aparecen otros publicadores en pleno movimiento, parar
        if self.moving and self.other_publishers > 0:
            self.moving = False
            acts.append(("publish", ZERO))
            log("otro publicador en el topic -> cero y sin publicar")
        if self.last_state_tx is None or now - self.last_state_tx >= STATE_PERIOD_S:
            self.last_state_tx = now
            acts.append(("send", self.state_msg()))
        return acts

    def state_msg(self):
        return {"v": SCHEMA_V, "t": "state", "last_seq": self.last_seq, "estop": self.estop,
                "watchdog": self.watchdog_fired, "dropped": self.dropped,
                "gate_state": self.gate_state, "motion_enabled": self.motion_enabled,
                "other_publishers": self.other_publishers, "session_armed": self.session_armed}

    # ------------------------------------------------------------ telemetría (ROS-11)
    def on_odom(self, vx, vy, wz, now):
        if not self.telemetry or (self.last_odom_tx is not None
                                  and now - self.last_odom_tx < ODOM_PERIOD_S):
            return []
        self.last_odom_tx = now
        return [("send", {"v": SCHEMA_V, "t": "odom", "vx": round(vx, 3), "vy": round(vy, 3),
                          "wz": round(wz, 3)})]

    def on_scan(self, r_cm, max_m, now):
        if not self.telemetry or (self.last_scan_tx is not None
                                  and now - self.last_scan_tx < SCAN_PERIOD_S):
            return []
        self.last_scan_tx = now
        return [("send", {"v": SCHEMA_V, "t": "scan", "frame": "base_link", "angle_min_deg": -180,
                          "step_deg": 360 // len(r_cm), "r_cm": r_cm, "max_m": round(max_m, 1)})]

    def on_eof(self):
        """ROS-04: el que llama publica cero durante EOF_ZERO_S y termina."""
        self.moving = False
        return [("publish", ZERO)]


# ============================================================ ROS-10: una sola sesión
MARKER = "deck_teleop/bridge.py"


def find_stale_bridges(procs, self_pid, uid, ancestors=()):
    """PIDs de otros puentes de este proyecto del mismo usuario.

    `procs`: iterable de (pid, uid, argv). Solo cuenta procesos Python cuyo argumento es
    exactamente este script (…/deck_teleop/bridge.py); nunca el propio ni sus ancestros
    (el shell de la sesión actual también menciona la ruta)."""
    out = []
    for pid, puid, argv in procs:
        if pid == self_pid or pid in ancestors or puid != uid or not argv:
            continue
        if not os.path.basename(argv[0]).startswith("python"):
            continue
        if any(a.endswith(MARKER) for a in argv[1:]):
            out.append(pid)
    return out


def _read_procs():
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/cmdline", "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
            uid = os.stat(f"/proc/{d}").st_uid
        except OSError:
            continue
        yield int(d), uid, argv


def _ancestors(pid):
    out = set()
    while pid > 1:
        try:
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        out.add(pid)
    return out


def close_stale_bridges(timeout_s=2.0):
    """ROS-10: SIGTERM a los puentes viejos (publican cero y salen); SIGKILL si no salen."""
    import signal as _signal
    me = os.getpid()
    stale = find_stale_bridges(_read_procs(), me, os.getuid(), _ancestors(me))
    if not stale:
        return []
    log(f"ROS-10: cerrando puentes anteriores {stale}")
    for pid in stale:
        try:
            os.kill(pid, _signal.SIGTERM)
        except OSError:
            pass
    t_end = time.monotonic() + timeout_s
    vivos = list(stale)
    while vivos and time.monotonic() < t_end:
        time.sleep(0.1)
        vivos = [p for p in vivos if os.path.exists(f"/proc/{p}")]
    for pid in vivos:
        log(f"ROS-10: {pid} no salió, SIGKILL")
        try:
            os.kill(pid, _signal.SIGKILL)
        except OSError:
            pass
    return stale


# ============================================================ ROS 2
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--topic", default="/cmd_vel_nav")
    ap.add_argument("--arm-service", default="/tlaloc/arm_motion")
    ap.add_argument("--disarm-service", default="/tlaloc/disarm_motion")
    ap.add_argument("--state-topic", default="/tlaloc/motion_state")
    ap.add_argument("--enabled-topic", default="/tlaloc/motion_enabled")
    ap.add_argument("--rate-hz", type=float, default=50.0)
    ap.add_argument("--no-telemetry", action="store_true", help="no enviar odom/scan (ROS-11)")
    ap.add_argument("--odom-topic", default="/odom")
    ap.add_argument("--scan-topic", default="/scan")
    args = ap.parse_args(argv)

    close_stale_bridges()      # ROS-10, antes de crear el publicador

    import rclpy
    from geometry_msgs.msg import Twist
    from std_msgs.msg import Bool, String
    from std_srvs.srv import Trigger

    rclpy.init()
    try:
        node = rclpy.create_node("deck_teleop_bridge")   # ROS-09: nombre propio
    except Exception as e:      # p. ej. SIGTERM de otro puente (ROS-10) durante el arranque
        log(f"no se pudo crear el nodo ({e.__class__.__name__}); salir")
        rclpy.try_shutdown()
        return
    pub = node.create_publisher(Twist, args.topic, 10)
    clients = {"arm": node.create_client(Trigger, args.arm_service),
               "disarm": node.create_client(Trigger, args.disarm_service)}
    domain = os.environ.get("ROS_DOMAIN_ID")
    core = BridgeCore(args.topic, os.environ.get("ROS_DISTRO", "?"),
                      int(domain) if domain and domain.isdigit() else None,
                      telemetry=not args.no_telemetry)
    lock = threading.RLock()

    def on_state(msg):
        core.gate_state = msg.data

    def on_enabled(msg):
        core.motion_enabled = bool(msg.data)

    node.create_subscription(String, args.state_topic, on_state, 10)

    # ---- telemetría de solo lectura (ROS-11)
    laser_tf = [LASER_DEFAULT]
    if core.telemetry:
        from nav_msgs.msg import Odometry
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan

        def on_odom(m):
            t = m.twist.twist
            with lock:
                run(core.on_odom(t.linear.x, t.linear.y, t.angular.z, time.monotonic()))

        def on_scan(m):
            now = time.monotonic()
            if core.last_scan_tx is not None and now - core.last_scan_tx < SCAN_PERIOD_S:
                return                      # no reducir scans que no se van a enviar
            r = reduce_scan(m.angle_min, m.angle_increment, m.ranges, m.range_min, m.range_max,
                            laser_tf[0])
            with lock:
                run(core.on_scan(r, m.range_max, now))

        node.create_subscription(Odometry, args.odom_topic, on_odom, 10)
        node.create_subscription(LaserScan, args.scan_topic, on_scan, qos_profile_sensor_data)
    node.create_subscription(Bool, args.enabled_topic, on_enabled, 10)

    # Se cerró la sesión (stdout roto, SIGHUP/SIGTERM): hay que publicar cero y salir.
    # Sin esto, el primer `state` tras caerse la SSH lanzaba BrokenPipeError y el proceso
    # moría sin publicar cero (encontrado en la prueba del 2026-11-27).
    closed = threading.Event()

    def send(obj):
        if closed.is_set():
            return
        try:
            sys.stdout.write(json.dumps(obj, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        except (OSError, ValueError):
            closed.set()

    def on_signal(signum, _frame):
        closed.set()

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, on_signal)

    def publish(cmd):
        t = Twist()
        t.linear.x, t.linear.y, t.angular.z = cmd
        pub.publish(t)

    def call(name):
        cli = clients[name]
        if not cli.service_is_ready():
            log(f"servicio {name} no disponible")
            if name == "arm":
                run(core.on_arm_result(False, "servicio de arme no disponible (¿corre la base del robot?)"))
            return
        fut = cli.call_async(Trigger.Request())

        def done(f):
            res = f.result()
            if name == "arm":
                with lock:
                    run(core.on_arm_result(res is not None and res.success,
                                           res.message if res is not None else "sin respuesta"))
            elif res is not None:
                log(f"disarm: {res.message}")
        fut.add_done_callback(done)

    def run(actions):
        for kind, val in actions:
            if kind == "publish":
                publish(val)
            elif kind == "call":
                call(val)
            elif kind == "send":
                send(val)

    # stdin en un hilo: el lazo principal nunca se bloquea
    lines = queue.Queue()
    eof = threading.Event()

    def reader():
        for line in sys.stdin:
            lines.put(line)
        eof.set()

    threading.Thread(target=reader, daemon=True).start()

    def count_others():
        return max(0, node.count_publishers(args.topic) - 1)

    # esperar un momento a que el descubrimiento DDS vea a los demás (y leer la TF del LiDAR)
    tf_buf = None
    if core.telemetry:
        try:
            import tf2_ros
            from rclpy.time import Time as RosTime
            tf_buf = tf2_ros.Buffer()
            tf2_ros.TransformListener(tf_buf, node)
        except ImportError:
            log("tf2_ros no disponible: TF del LiDAR por defecto")
    t_start = time.monotonic()
    while True:
        rclpy.spin_once(node, timeout_sec=0.05)
        elapsed = time.monotonic() - t_start
        if tf_buf and laser_tf[0] is LASER_DEFAULT:
            try:
                tr = tf_buf.lookup_transform("base_link", "laser", RosTime()).transform
                q = tr.rotation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
                laser_tf[0] = (tr.translation.x, tr.translation.y, yaw)
            except Exception:
                pass
        tf_listo = not tf_buf or laser_tf[0] is not LASER_DEFAULT
        if (elapsed >= 0.5 and tf_listo) or elapsed >= 2.0:
            break
    if core.telemetry:
        fuente = "por defecto" if laser_tf[0] is LASER_DEFAULT else "TF"
        log("TF base_link->laser (%s): x=%.3f y=%.3f yaw=%.1f°"
            % (fuente, laser_tf[0][0], laser_tf[0][1], math.degrees(laser_tf[0][2])))
    core.other_publishers = count_others()
    run(core.ready())
    log(f"listo: topic={args.topic} dominio={domain} otros_publicadores={core.other_publishers}")

    period = 1.0 / args.rate_hz
    last_count = time.monotonic()
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.0)
            now = time.monotonic()
            if now - last_count >= 1.0:
                core.other_publishers = count_others()
                last_count = now
            batch = []
            while True:
                try:
                    batch.append(lines.get_nowait())
                except queue.Empty:
                    break
            with lock:
                if batch:
                    run(core.process_lines(batch, now))
                run(core.tick(now))
            if closed.is_set() or (eof.is_set() and lines.empty()):
                log("sesión cerrada (EOF, stdout roto o señal): cero y salir")
                break
            time.sleep(period)
    except KeyboardInterrupt:
        pass
    except Exception as e:      # cualquier fallo inesperado termina igual: en cero
        log(f"error: {e!r}")
    finally:
        # ROS-04: siempre terminar publicando cero durante EOF_ZERO_S
        core.on_eof()
        t_end = time.monotonic() + EOF_ZERO_S
        while time.monotonic() < t_end:
            try:
                publish(ZERO)
            except Exception:
                break
            time.sleep(0.05)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
