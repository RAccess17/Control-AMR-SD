#!/usr/bin/env python3
"""Prueba integrada del ICD v1.8 sin robot (dominio 99): cámara bajo demanda (ROS-17).

Necesita en la NUC, en DIR (por defecto /tmp/deck_teleop_v18): bridge.py, camara_falsa.py y run.sh
(fija ROS_DOMAIN_ID=99, carga Jazzy y ejecuta python3 -u). SSH: argumentos para llegar a la NUC.

Uso: python3 prueba_camara.py "ssh -T -J deck@100.104.214.106 ciberfisicos1@10.43.94.69" [DIR]
"""
import json
import shlex
import subprocess
import sys
import threading
import time

SSH = shlex.split(sys.argv[1]) if len(sys.argv) > 1 else ["ssh", "-T", "nuc-tec"]
DIR = sys.argv[2] if len(sys.argv) > 2 else "/tmp/deck_teleop_v18"
T0 = time.monotonic()
imgs, logs, estado = [], [], {}
resultados = []


def lanzar(*args):
    return subprocess.Popen(SSH + [f"{DIR}/run.sh", *args], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)


def leer(p, origen):
    for line in p.stdout:
        line = line.strip()
        t = time.monotonic() - T0
        if origen == "puente" and line.startswith("{"):
            m = json.loads(line)
            if m["t"] == "image":
                imgs.append((t, m["seq"], m["w"], m["h"], len(m["data"]), m["age_ms"]))
                continue
            if m["t"] == "state":
                estado.update(m)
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
        time.sleep(0.1)
    return False


puente = lanzar("bridge.py", "--no-telemetry")
threading.Thread(target=leer, args=(puente, "puente"), daemon=True).start()
esperar(lambda: estado.get("camera") is not None, 15)
check("sin cámara del equipo ⇒ available false", (estado.get("camera") or {}).get("available") is False)
enviar(puente, {"t": "camera", "on": True, "fps": 3, "max_w": 320})
time.sleep(2.0)
check("sin cámara del equipo no llegan cuadros", not imgs)
enviar(puente, {"t": "camera", "on": False})

camara = lanzar("camara_falsa.py", "60")
threading.Thread(target=leer, args=(camara, "camara"), daemon=True).start()
check("con la cámara falsa ⇒ available true",
      esperar(lambda: (estado.get("camera") or {}).get("available") is True, 6))
time.sleep(2.0)
check("sin pedir la cámara no se envían cuadros", not imgs)

enviar(puente, {"t": "camera", "on": True, "fps": 3, "max_w": 320})
time.sleep(0.5)
t0 = time.monotonic() - T0
time.sleep(5.0)
t1 = time.monotonic() - T0
ventana = [i for i in imgs if t0 <= i[0] <= t1]
fps = len(ventana) / (t1 - t0)
check("a ~3 fps", 2.4 <= fps <= 3.4, f"({fps:.2f} fps)")
check("reducido a 320 px de ancho (1280x720 ⇒ 320x180)", bool(ventana) and all(i[2] == 320 and i[3] == 180 for i in ventana))
tam = max((i[4] for i in ventana), default=0)
check("cuadros pequeños (≤ 30 KB en base64)", 0 < tam <= 30_000, f"(máx {tam} B)")
edad = max((i[5] for i in ventana), default=-1)
check("edad del cuadro baja (< 300 ms)", 0 <= edad < 300, f"(máx {edad} ms)")
check("state.camera.on y resized", (estado.get("camera") or {}).get("on") is True
      and (estado.get("camera") or {}).get("resized") is True)

enviar(puente, {"t": "camera", "on": True, "fps": 5, "max_w": 320})
time.sleep(0.5)
t0 = time.monotonic() - T0
time.sleep(4.0)
t1 = time.monotonic() - T0
fps5 = len([i for i in imgs if t0 <= i[0] <= t1]) / (t1 - t0)
check("fps se puede cambiar en vivo (~5)", 4.2 <= fps5 <= 5.6, f"({fps5:.2f} fps)")

enviar(puente, {"t": "camera", "on": False})
time.sleep(1.0)
n = len(imgs)
time.sleep(2.0)
check("al soltar la cámara dejan de llegar cuadros", len(imgs) == n)
check("el puente cerró la suscripción", any("suscripción cerrada" in l for _, o, l in logs if o == "puente"))

puente.stdin.close()
time.sleep(1.0)
for p in (puente, camara):
    try:
        p.terminate()
    except Exception:
        pass
print("\nRESUMEN:", sum(ok for _, ok in resultados), "de", len(resultados), "OK", flush=True)
sys.exit(0 if all(ok for _, ok in resultados) else 1)
