"""Prueba de latencia Deck -> NUC por SSH (no publica nada en ROS ni deja archivos en la NUC).

Uso en la Deck: python3 prueba_latencia_ssh.py <alias_ssh> [segundos]
Resultados de referencia: docs/pruebas/2026-11-27-latencia-ssh.md
"""
import json
import subprocess
import sys
import time

host = sys.argv[1]
dur = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
base = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
        "-o", "ServerAliveInterval=1", "-o", "ServerAliveCountMax=3", host]

# 1) Arranque de sesión: ssh + source de Jazzy + import de lo que usará bridge.py
arranque = []
for _ in range(3):
    t = time.monotonic()
    r = subprocess.run(base + ["ROS_DOMAIN_ID=37 bash -c 'source /opt/ros/jazzy/setup.bash && "
                               "python3 -c \"import rclpy, geometry_msgs.msg, std_msgs.msg, std_srvs.srv; print(1)\"'"],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    arranque.append((time.monotonic() - t) * 1000)
    if r.returncode != 0:
        print("error en arranque:", r.stderr.strip())
print("arranque de sesion (ms):", " ".join(f"{a:.0f}" for a in arranque))

# 2) Eco por stdin a 20 Hz
eco = "import sys\nfor l in sys.stdin:\n    sys.stdout.write(l); sys.stdout.flush()"
p = subprocess.Popen(base + [f"python3 -u -c '{eco}'"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True, bufsize=1)
rtt = []
n = int(dur * 20)
for i in range(n):
    t = time.monotonic()
    p.stdin.write(json.dumps({"v": 2, "t": "cmd", "seq": i}) + "\n")
    p.stdin.flush()
    p.stdout.readline()
    rtt.append((time.monotonic() - t) * 1000)
    time.sleep(max(0.0, 0.05 - (time.monotonic() - t)))
p.stdin.close()
p.wait(timeout=10)
s = sorted(rtt)
k = len(s)
print(f"eco {k} msgs ida y vuelta (ms): min={s[0]:.1f} p50={s[k // 2]:.1f} p95={s[int(k * .95)]:.1f} "
      f"p99={s[int(k * .99)]:.1f} max={s[-1]:.1f}")
print(f"  >100 ms: {sum(r > 100 for r in s)}   >300 ms (watchdog): {sum(r > 300 for r in s)}")
