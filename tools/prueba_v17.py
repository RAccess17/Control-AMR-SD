#!/usr/bin/env python3
"""Prueba integrada del ICD v1.7 sin robot (dominio 99): ROS-02 por actividad, rutina ocupada y
paro que congela el brazo (ROS-15).

Necesita en la NUC, en DIR (por defecto /tmp/deck_teleop_v17): bridge.py, gate_falso.py,
rutina_brazo_falsos.py y run.sh (fija ROS_DOMAIN_ID=99, carga Jazzy y ejecuta python3 -u).
SSH: lista de argumentos para llegar a la NUC (p. ej. desde la laptop: vía la Deck).

Uso: python3 prueba_v17.py "ssh -T deck@100.104.214.106 ssh -T nuc-tec" [DIR]
"""
import json
import shlex
import subprocess
import sys
import threading
import time

SSH = shlex.split(sys.argv[1]) if len(sys.argv) > 1 else ["ssh", "-T", "nuc-tec"]
DIR = sys.argv[2] if len(sys.argv) > 2 else "/tmp/deck_teleop_v17"
T0 = time.monotonic()
eventos = []          # (t, origen, línea)
estado = {}           # último `state` del puente


def lanzar(nombre, *args):
    return subprocess.Popen(SSH + [f"{DIR}/run.sh", nombre, *args], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)


def leer(p, origen):
    for line in p.stdout:
        line = line.strip()
        t = time.monotonic() - T0
        eventos.append((t, origen, line))
        if origen == "puente" and line.startswith("{"):
            m = json.loads(line)
            if m["t"] == "state":
                estado.update(m)
            if m["t"] in ("odom", "scan", "map", "pose", "state"):
                continue
        print(f"{t:6.2f} [{origen}] {line}", flush=True)


def enviar(p, m):
    m.setdefault("v", 2)
    p.stdin.write(json.dumps(m) + "\n")
    p.stdin.flush()


def mover(p, seq0, vx, dur):
    seq = seq0
    t_end = time.monotonic() + dur
    while time.monotonic() < t_end:
        enviar(p, {"t": "cmd", "seq": seq, "linear": {"x": vx, "y": 0.0, "z": 0.0},
                   "angular": {"x": 0.0, "y": 0.0, "z": 0.0}})
        seq += 1
        time.sleep(0.05)
    return seq


def hay(origen, texto, desde):
    return any(o == origen and texto in l and t >= desde for t, o, l in eventos)


def esperar_state(cond, timeout=4.0):
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        if estado and cond(estado):
            return True
        time.sleep(0.1)
    return False


resultados = []


def check(nombre, ok):
    resultados.append((nombre, ok))
    print(f"{'OK  ' if ok else 'FALLA'} {nombre}", flush=True)


gate = lanzar("gate_falso.py", "90")
falsos = lanzar("rutina_brazo_falsos.py")
threading.Thread(target=leer, args=(gate, "gate"), daemon=True).start()
threading.Thread(target=leer, args=(falsos, "falsos"), daemon=True).start()
time.sleep(4)
puente = lanzar("bridge.py", "--no-telemetry")
threading.Thread(target=leer, args=(puente, "puente"), daemon=True).start()
t_end = time.monotonic() + 15
while time.monotonic() < t_end and not any('"t":"ready"' in l for _, o, l in eventos if o == "puente"):
    time.sleep(0.1)
ready = [json.loads(l) for _, o, l in eventos if o == "puente" and '"t":"ready"' in l]
check("ready con publicadores callados ⇒ other_active false",
      bool(ready) and ready[0].get("other_publishers", 0) >= 1 and ready[0].get("other_active") is False)

enviar(puente, {"t": "estop", "active": False})
enviar(puente, {"t": "arm"})
time.sleep(1.0)
t = time.monotonic() - T0
seq = mover(puente, 0, 0.1, 1.0)
time.sleep(0.3)
check("con publicadores callados los sticks mueven (0.1 llega al gate)", hay("gate", "RX +0.10", t))
seq = mover(puente, seq, 0.0, 0.5)

falsos.stdin.write("publicar\n"); falsos.stdin.flush()
time.sleep(0.8)
check("otro nodo publicando ⇒ other_active true", esperar_state(lambda s: s.get("other_active") is True))
t = time.monotonic() - T0
seq = mover(puente, seq, 0.2, 1.0)
time.sleep(0.3)
check("con otro nodo publicando el puente no publica 0.2", not hay("gate", "RX +0.20", t))
falsos.stdin.write("callar\n"); falsos.stdin.flush()
check("al callarse, other_active vuelve a false", esperar_state(lambda s: s.get("other_active") is False))

falsos.stdin.write("ocupada\n"); falsos.stdin.flush()
check("rutina ocupada en state", esperar_state(lambda s: (s.get("rutina") or {}).get("ocupado") is True))
check("brazo en state", (estado.get("cobot") or {}).get("homing") is True)
t = time.monotonic() - T0
seq = mover(puente, seq, 0.15, 1.0)
time.sleep(0.3)
check("rutina ocupada ⇒ el puente no publica 0.15", not hay("gate", "RX +0.15", t))

t = time.monotonic() - T0
enviar(puente, {"t": "estop", "active": True, "freeze_arm": True})
time.sleep(2.0)
check("B nuevo ⇒ llama /cobot/detener", hay("falsos", "LLAMADO /cobot/detener", t))
check("B nuevo con rutina ocupada ⇒ llama /rutina/detener", hay("falsos", "LLAMADO /rutina/detener", t))
check("stop_result cobot y rutina", hay("puente", '"target":"cobot","success":true', t)
      and hay("puente", '"target":"rutina","success":true', t))
check("el gate recibió el desarme", hay("gate", "SRV disarm", t))

enviar(puente, {"t": "estop", "active": False})
falsos.stdin.write("ocupada\n"); falsos.stdin.flush()
time.sleep(1.0)
t = time.monotonic() - T0
enviar(puente, {"t": "estop", "active": True})            # reenvío sin freeze_arm
time.sleep(1.5)
check("estop sin freeze_arm no toca brazo ni rutina",
      not hay("falsos", "LLAMADO", t) and not hay("puente", "stop_result", t))

puente.stdin.close()
time.sleep(1.0)
falsos.stdin.write("salir\n"); falsos.stdin.flush()
for p in (puente, falsos, gate):
    try:
        p.terminate()
    except Exception:
        pass
print("\nRESUMEN:", sum(ok for _, ok in resultados), "de", len(resultados), "OK", flush=True)
sys.exit(0 if all(ok for _, ok in resultados) else 1)
