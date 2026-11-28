"""Prueba automática de corte de sesión (se corre en la Deck, contra el dominio 99 + gate_falso.py).

Avanza a 0.20 m/s a 20 Hz, congela el proceso ssh 2 s (como un WiFi trabado: debe actuar el
watchdog y, al reanudar, descartarse lo atrasado) y luego lo mata con SIGKILL (el puente debe
publicar cero y salir). Imprime lo que responde el puente.

Uso: python3 prueba_corte_sesion.py [alias_ssh] [dominio]
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time

host = sys.argv[1] if len(sys.argv) > 1 else "nuc-tec"
dom = int(sys.argv[2]) if len(sys.argv) > 2 else 99
assert dom != 37, "no usar el dominio del equipo para esta prueba"
remote = (f"ROS_DOMAIN_ID={dom} bash -c 'source /opt/ros/jazzy/setup.bash && "
          "exec python3 -u ~/deck_teleop/bridge.py'")
p = subprocess.Popen(["ssh", "-T", "-o", "BatchMode=yes", host, remote], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
T0 = time.monotonic()


def ts():
    return f"{time.monotonic() - T0:6.2f}"


ready = threading.Event()


def lector():
    for line in p.stdout:
        line = line.strip()
        if '"t":"ready"' in line:
            ready.set()
        if line:
            print(f"{ts()} NUC {line}", flush=True)


threading.Thread(target=lector, daemon=True).start()
if not ready.wait(15):
    print("sin ready", flush=True)
    sys.exit(1)


def enviar(m):
    p.stdin.write(json.dumps(m) + "\n")
    p.stdin.flush()


enviar({"v": 2, "t": "estop", "active": False})
enviar({"v": 2, "t": "arm"})
time.sleep(1.0)
seq = 0
congelado = matado = False
t_inicio = time.monotonic()
while True:
    t = time.monotonic() - t_inicio
    if not congelado and t > 3.0:
        print(f"{ts()} DECK congelo ssh 2 s (seguimos escribiendo: se acumula)", flush=True)
        os.kill(p.pid, signal.SIGSTOP)
        t_c = time.monotonic()
        while time.monotonic() - t_c < 2.0:
            enviar({"v": 2, "t": "cmd", "seq": seq, "linear": {"x": 0.2, "y": 0, "z": 0},
                    "angular": {"x": 0, "y": 0, "z": 0}})
            seq += 1
            time.sleep(0.05)
        os.kill(p.pid, signal.SIGCONT)
        print(f"{ts()} DECK reanudo ssh", flush=True)
        congelado = True
    if not matado and t > 8.0:
        print(f"{ts()} DECK SIGKILL al ssh con el robot a 0.20 m/s", flush=True)
        os.kill(p.pid, signal.SIGKILL)
        matado = True
        break
    enviar({"v": 2, "t": "cmd", "seq": seq, "linear": {"x": 0.2, "y": 0, "z": 0},
            "angular": {"x": 0, "y": 0, "z": 0}})
    seq += 1
    time.sleep(0.05)
p.wait()
print(f"{ts()} fin (seq enviados: {seq})", flush=True)
