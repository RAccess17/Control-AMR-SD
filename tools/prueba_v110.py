#!/usr/bin/env python3
"""Prueba integrada del ICD v1.10 sin robot (dominio 99): control seguro del cobot (ROS-19).

Necesita en la NUC, en DIR (por defecto /tmp/deck_teleop_v110):
- `bridge.py` y `cobot.py`;
- `brazo_nxp_falso.py` y `rutina_brazo_falsos.py`;
- `run.sh`: fija ROS_DOMAIN_ID=99, carga Jazzy y ejecuta `python3 -u`.

SSH: argumentos para llegar a la NUC.

Uso: python3 prueba_v110.py "ssh -T -J deck@100.104.214.106 ciberfisicos1@10.43.94.69" [DIR]
"""
import json
import shlex
import subprocess
import sys
import threading
import time

SSH = shlex.split(sys.argv[1]) if len(sys.argv) > 1 else ["ssh", "-T", "nuc-tec"]
DIR = sys.argv[2] if len(sys.argv) > 2 else "/tmp/deck_teleop_v110"
T0 = time.monotonic()
estado, resultados, logs = {}, [], []
modo_res, brazo_res = [], []
lock = threading.Lock()


def lanzar(*args):
    return subprocess.Popen(SSH + [f"{DIR}/run.sh", *args], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)


def leer(p, origen):
    for line in p.stdout:
        line = line.strip()
        t = time.monotonic() - T0
        if origen == "puente" and line.startswith("{"):
            m = json.loads(line)
            with lock:
                if m["t"] == "state":
                    estado.update(m)
                    continue
                if m["t"] == "cobot_mode_result":
                    modo_res.append(m)
                elif m["t"] == "cobot_result":
                    brazo_res.append(m)
                elif m["t"] in ("cobot_joints", "odom", "scan"):
                    continue
        logs.append((t, origen, line))
        print(f"{t:6.2f} [{origen}] {line[:160]}", flush=True)


def enviar(p, m):
    m.setdefault("v", 2)
    p.stdin.write(json.dumps(m) + "\n")
    p.stdin.flush()


def check(nombre, ok, extra=""):
    resultados.append((nombre, ok))
    print(f"{'OK  ' if ok else 'FALLA'} {nombre} {extra}", flush=True)


def esperar(cond, timeout=5.0):
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Deadman:
    """Manda cobot_hold cada 100 ms mientras está activo (como LB sostenido en la Deck)."""
    def __init__(self, p):
        self.p, self.on = p, False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            if self.on:
                try:
                    enviar(self.p, {"t": "cobot_hold"})
                except Exception:
                    return
            time.sleep(0.1)


def ultimo_brazo(aid, stages=("done", "stopped", "rejected", "timeout"), timeout=40.0):
    def hay():
        with lock:
            return [m for m in brazo_res if m.get("id") == aid and m["stage"] in stages]
    esperar(lambda: bool(hay()), timeout)
    r = hay()
    return r[-1] if r else None


def nxp_dice(texto):
    return any(o == "nxp" and texto in l for _, o, l in logs)


def limpiar():
    """Cierra los simuladores de este proyecto que hayan quedado (solo estos nombres de archivo, dominio 99)."""
    subprocess.run(SSH + ["pkill -f 'brazo_nxp_falso.py|rutina_brazo_falsos.py' ; true"], timeout=30,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


limpiar()
time.sleep(1.0)

# 1) brazo SIN /cobot/cmd: no se puede entrar al modo
nxp = lanzar("brazo_nxp_falso.py", "120")
threading.Thread(target=leer, args=(nxp, "nxp"), daemon=True).start()
rut = lanzar("rutina_brazo_falsos.py", "120", "--sin-brazo")
threading.Thread(target=leer, args=(rut, "rutina"), daemon=True).start()
time.sleep(3.0)
puente = lanzar("bridge.py", "--no-telemetry")
threading.Thread(target=leer, args=(puente, "puente"), daemon=True).start()
esperar(lambda: estado.get("cobot_ctl") is not None and estado.get("cobot") is not None, 15)
ctl = estado.get("cobot_ctl") or {}
check("sin permitir_cmd_texto ⇒ cmd_channel false", ctl.get("cmd_channel") is False)
enviar(puente, {"t": "cobot_mode", "on": True})
esperar(lambda: modo_res, 3)
check("… y no deja entrar al modo BRAZO", bool(modo_res) and modo_res[-1]["ok"] is False
      and "permitir_cmd_texto" in (modo_res[-1]["reason"] or ""), str(modo_res[-1:]))
nxp.terminate()
# cerrar ssh no cierra el proceso remoto: se cierra por nombre el brazo falso SIN --cmd
subprocess.run(SSH + ["pkill -f 'brazo_nxp_falso.py 120$' ; true"], timeout=30,
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(2.0)

# 2) brazo CON /cobot/cmd
nxp = lanzar("brazo_nxp_falso.py", "120", "--cmd")
threading.Thread(target=leer, args=(nxp, "nxp"), daemon=True).start()
check("con --cmd ⇒ cmd_channel true", esperar(lambda: (estado.get("cobot_ctl") or {}).get("cmd_channel") is True, 8))
modo_res.clear()
enviar(puente, {"t": "cobot_mode", "on": True})
esperar(lambda: modo_res, 3)
check("entra al modo BRAZO", bool(modo_res) and modo_res[-1]["ok"] and modo_res[-1]["on"])
dm = Deadman(puente)

# 3) sin deadman no se mueve; con deadman sí, y llega [MOVE] OK
enviar(puente, {"t": "cobot_move", "id": 1, "xyz": [240.0, -75.5, 320.0]})
r = ultimo_brazo(1, timeout=3)
check("sin cobot_hold ⇒ rechazado", r is not None and r["stage"] == "rejected" and "deadman" in r["reason"])
dm.on = True
time.sleep(0.3)
enviar(puente, {"t": "cobot_move", "id": 2, "xyz": [240.0, -75.5, 320.0]})
r = ultimo_brazo(2)
check("con deadman: paso corto hecho ([MOVE] OK)", r is not None and r["stage"] == "done" and r["ok"], str(r))
check("la NXP recibió solo xyz", nxp_dice("MOVER xyz 240.0 -75.5 320.0") and not nxp_dice("TEXTO"))

# 4) destinos inválidos: nunca llegan a la NXP
for i, (xyz, que) in enumerate((([450, -75.5, -150], "cerca"), ([1900, 0, 0], "alcance"),
                                (["soltar", 0, 0], "inválido"), ([690, -100, 466], "confirmar"))):
    enviar(puente, {"t": "cobot_move", "id": 10 + i, "xyz": xyz})
    r = ultimo_brazo(10 + i, timeout=3)
    check(f"rechazo ({que})", r is not None and r["stage"] == "rejected" and que in r["reason"], str(r))
enviar(puente, {"t": "cobot_action", "id": 20, "action": "soltar"})
r = ultimo_brazo(20, timeout=3)
check("acción fuera de la lista blanca rechazada", r is not None and r["stage"] == "rejected")
check("la NXP no recibió nada fuera de la lista", not nxp_dice("TEXTO"))

# 5) soltar el deadman a medio movimiento ⇒ /cobot/detener, y luego rearmar
enviar(puente, {"t": "cobot_move", "id": 30, "xyz": [690, -100, 466], "confirmed": True})
time.sleep(1.0)
dm.on = False
enviar(puente, {"t": "cobot_stop"})
r = ultimo_brazo(30, timeout=3)
check("cobot_stop a medio movimiento ⇒ stopped", r is not None and r["stage"] == "stopped", str(r))
check("… llamó a /cobot/detener", esperar(lambda: nxp_dice("LLAMADO /cobot/detener"), 3))
dm.on = True
time.sleep(0.3)
enviar(puente, {"t": "cobot_move", "id": 31, "xyz": [240.0, -75.5, 330.0]})
r = ultimo_brazo(31)
check("con la NXP en paro, el movimiento falla", r is not None and r["stage"] == "done" and not r["ok"], str(r))
enviar(puente, {"t": "cobot_action", "id": 32, "action": "rearmar"})
r = ultimo_brazo(32)
check("rearmar", r is not None and r["ok"], str(r))
enviar(puente, {"t": "cobot_action", "id": 33, "action": "pinza_abrir"})
r = ultimo_brazo(33)
check("pinza_abrir", r is not None and r["ok"], str(r))

# 6) perder el hold (como un corte de WiFi) congela el brazo
enviar(puente, {"t": "cobot_move", "id": 40, "xyz": [690, -100, 466], "confirmed": True})
time.sleep(1.0)
dm.on = False                        # sin cobot_stop: solo deja de llegar el hold
r = ultimo_brazo(40, timeout=3)
check("sin cobot_hold 0.5 s ⇒ stopped", r is not None and r["stage"] == "stopped", str(r))
dm.on = True
time.sleep(0.3)
enviar(puente, {"t": "cobot_action", "id": 41, "action": "rearmar"})
ultimo_brazo(41)

# 7) la rutina se ocupa ⇒ el puente sale solo del modo y no la detiene
enviar(puente, {"t": "cobot_move", "id": 50, "xyz": [690, -100, 466], "confirmed": True})
time.sleep(0.8)
modo_res.clear()
rut.stdin.write("ocupada\n")
rut.stdin.flush()
check("rutina ocupada ⇒ sale del modo BRAZO", esperar(lambda: modo_res and modo_res[-1]["on"] is False, 4),
      str(modo_res[-1:]))
check("… y congela su propio movimiento", (ultimo_brazo(50, timeout=2) or {}).get("stage") == "stopped")
check("… sin llamar a /rutina/detener", not any("LLAMADO /rutina/detener" in l for _, o, l in logs))
rut.stdin.write("libre\n")
rut.stdin.flush()

# 8) cerrar la sesión con un movimiento en curso ⇒ congela
time.sleep(2.5)
modo_res.clear()
enviar(puente, {"t": "cobot_mode", "on": True})
esperar(lambda: modo_res, 3)
enviar(puente, {"t": "cobot_action", "id": 60, "action": "rearmar"})
ultimo_brazo(60)
enviar(puente, {"t": "cobot_move", "id": 61, "xyz": [240.0, -75.5, 320.0], "confirmed": True})
esperar(lambda: any(m.get("id") == 61 and m["stage"] == "sent" for m in brazo_res), 3)
time.sleep(0.4)
n_det = sum("LLAMADO /cobot/detener" in l for _, o, l in logs)
dm.on = False
puente.stdin.close()
check("EOF con movimiento en curso ⇒ /cobot/detener",
      esperar(lambda: sum("LLAMADO /cobot/detener" in l for _, o, l in logs) > n_det, 4))

for p in (puente, nxp, rut):
    try:
        p.terminate()
    except Exception:
        pass
limpiar()
print("\nRESUMEN:", sum(ok for _, ok in resultados), "de", len(resultados), "OK", flush=True)
sys.exit(0 if all(ok for _, ok in resultados) else 1)
