"""Prueba automática del envío de metas por el puente (se corre en la Deck contra nav2_falso.py, dominio 99).

1) verifica una meta alcanzable y otra sin ruta; 2) envía una y la cancela; 3) envía otra y espera
SUCCEEDED. Imprime lo que responde el puente. Con Optix simulado, todo debe responder "bloqueado".

Uso: python3 prueba_metas.py [alias_ssh] [dominio]
"""
import json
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
ultimo_nav = {}


def lector():
    for line in p.stdout:
        line = line.strip()
        if '"t":"nav"' in line:
            m = json.loads(line)
            clave = (m.get("status"), m.get("owner"), m.get("can_send"), m.get("blocked_reason"))
            if ultimo_nav.get("k") != clave:
                ultimo_nav["k"] = clave
                print(f"{time.monotonic() - T0:6.2f} NAV status={m['status']} owner={m['owner']} "
                      f"can_send={m['can_send']} motivo={m['blocked_reason']} faltan={m['remaining_m']}",
                      flush=True)
        elif '"t":"goal' in line or "deck_teleop_bridge" in line:
            print(f"{time.monotonic() - T0:6.2f} {line}", flush=True)


threading.Thread(target=lector, daemon=True).start()


def enviar(m):
    m["v"] = 2
    p.stdin.write(json.dumps(m) + "\n")
    p.stdin.flush()


time.sleep(4)
enviar({"t": "goal_check", "id": 1, "x": 2.0, "y": 1.0, "yaw": 0.0})
enviar({"t": "goal_check", "id": 2, "x": 9.0, "y": 0.0, "yaw": 0.0})
time.sleep(2)
enviar({"t": "goal_send", "id": 3, "x": 2.0, "y": 1.0, "yaw": 0.0})
time.sleep(2.5)
enviar({"t": "goal_cancel", "id": 3})
time.sleep(2)
enviar({"t": "goal_send", "id": 4, "x": 1.0, "y": -1.0, "yaw": 1.57})
time.sleep(8)
p.stdin.close()
p.wait(timeout=10)
print(f"{time.monotonic() - T0:6.2f} fin", flush=True)
