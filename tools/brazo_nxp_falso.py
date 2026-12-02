#!/usr/bin/env python3
"""`brazo_nxp` falso para probar el ICD v1.10 (control del cobot) SIN el robot. No abre ningún puerto.

Imita lo que la Deck usa del nodo del equipo (leído de su `brazo_nxp.py` del 2-dic):
- nodo `brazo_nxp`; servicios `Trigger` `/cobot/{inicializar,homing,trabajo,pinza_abrir,pinza_cerrar,
  detener,rearmar}`;
- `/cobot/cmd` (solo con `--cmd`, como `permitir_cmd_texto:=true`) → `/cobot/respuesta` (JSON);
- `/cobot/estado` (2 Hz) y `/cobot/joint_states` (10 Hz).

Simula la NXP:
- **`xyz x y z` (mm):** resuelve con la cinemática de la Deck (`deck/deck_teleop/cobot.py`, pinza horizontal)
  y mueve cada eje a 20 °/s. Fuera de alcance ⇒ «fuera de alcance»; muy cerca del cuerpo ⇒ «[CHOQUE]».
- **`!` (`/cobot/detener`):** congela donde esté y deja la NXP en paro. Todo se rechaza («PARO activo»)
  hasta `rearmar`.
- **`/tlaloc/estop`:** igual que el real (paro del AMR). `rearmar` se niega mientras esté activo.
- **Una operación a la vez:** si hay otra en curso, responde «Ocupado».
- **Otros comandos de texto:** se imprimen como `TEXTO <cmd>`, para ver en la prueba que no llega nada fuera de la lista blanca.

Usarlo SIEMPRE en un dominio distinto al del equipo (37):
  ROS_DOMAIN_ID=99 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u brazo_nxp_falso.py [segundos] [--cmd]'
`cobot.py` debe estar junto a este archivo o en ../deck/deck_teleop/.
"""
import json
import math
import os
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [AQUI, os.path.join(AQUI, "..", "deck", "deck_teleop")]
import cobot  # noqa: E402

import rclpy  # noqa: E402
from rclpy.callback_groups import ReentrantCallbackGroup  # noqa: E402
from rclpy.executors import MultiThreadedExecutor  # noqa: E402
from sensor_msgs.msg import JointState  # noqa: E402
from std_msgs.msg import Bool, String  # noqa: E402
from std_srvs.srv import Trigger  # noqa: E402

Q_TRABAJO = [0.0, -29.8, -2.1, 0.0]
VEL = 20.0          # °/s, perfil de brazo_nxp


def main():
    assert os.environ.get("ROS_DOMAIN_ID") != "37", "no usar el dominio del equipo"
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dur = float(args[0]) if args else 600.0
    rclpy.init()
    n = rclpy.create_node("brazo_nxp")
    cb = ReentrantCallbackGroup()
    st = {"q": list(Q_TRABAJO), "meta": None, "paro": False, "paro_amr": False, "ocupado": False,
          "pinza": 0, "ultimo": "sin operaciones", "fin": None}
    lock = threading.Lock()
    pub_js = n.create_publisher(JointState, "/cobot/joint_states", 10)
    pub_est = n.create_publisher(String, "/cobot/estado", 10)
    pub_resp = n.create_publisher(String, "/cobot/respuesta", 10)

    def paso():                          # integra el movimiento a VEL °/s
        with lock:
            if st["meta"] is not None and not st["paro"]:
                listo = True
                for i in range(4):
                    d = st["meta"][i] - st["q"][i]
                    s = max(-VEL * 0.05, min(VEL * 0.05, d))
                    st["q"][i] += s
                    listo = listo and abs(d) < 1e-3
                if listo:
                    st["meta"] = None
            js = JointState()
            js.header.stamp = n.get_clock().now().to_msg()
            js.name = ["cobot_q1", "cobot_q2", "cobot_q3", "cobot_q4"]
            js.position = [math.radians(v) for v in st["q"]]
        pub_js.publish(js)

    def estado():
        with lock:
            en_t = all(abs(st["q"][i] - Q_TRABAJO[i]) <= 3 for i in range(4))
            pub_est.publish(String(data=(
                "homing=True homing_nxp=True en_trabajo=%s ocupado=%s pinza=%s paro_amr=%s q=[%s] ultimo=%s"
                % (en_t, st["ocupado"], st["pinza"], st["paro_amr"],
                   " ".join("%.1f" % v for v in st["q"]), st["ultimo"]))))

    def mover_a(q, timeout=90.0):
        """Mueve y espera como la NXP. (ok, líneas)."""
        with lock:
            if st["paro"] or st["paro_amr"]:
                return False, ["[MOVE] PARO activo: rearmar antes"]
            if st["ocupado"]:
                return False, ["Ocupado"]
            st["ocupado"], st["meta"] = True, list(q)
        t0 = time.monotonic()
        try:
            while time.monotonic() - t0 < timeout:
                with lock:
                    if st["paro"]:
                        st["meta"] = None
                        return False, ["[MOVE] PARO: detenido con !"]
                    if st["meta"] is None:
                        return True, ["[MOVE] OK"]
                time.sleep(0.05)
            return False, ["[MOVE] INCOMPLETO"]
        finally:
            with lock:
                st["ocupado"] = False

    def on_cmd(m):
        texto = m.data.strip()
        partes = texto.split()

        def hilo():
            if len(partes) == 4 and partes[0] == "xyz":
                try:
                    xyz = [float(v) for v in partes[1:]]
                except ValueError:
                    ok, lineas = False, ["Comando/argumentos invalidos"]
                else:
                    q = cobot.ik_mm(xyz)
                    if q is None:
                        ok, lineas = False, ["fuera de alcance"]
                    elif cobot.tramos_cerca(q, margen=0.02):
                        ok, lineas = False, ["[CHOQUE] trayectoria rechazada"]
                    else:
                        print(f"MOVER {texto} -> q={[round(v, 1) for v in q]}", flush=True)
                        ok, lineas = mover_a(q)
            else:
                print(f"TEXTO {texto}", flush=True)        # nada fuera de la lista blanca debería llegar
                ok, lineas = False, ["Comando/argumentos invalidos"]
            with lock:
                st["ultimo"] = "%s: %s" % (texto, "OK" if ok else "FALLO")
            pub_resp.publish(String(data=json.dumps({"cmd": texto, "ok": ok, "lineas": lineas})))
        threading.Thread(target=hilo, daemon=True).start()

    def servicio(nombre):
        def fn(_req, res):
            print(f"LLAMADO /cobot/{nombre}", flush=True)
            if nombre == "detener":
                with lock:
                    st["paro"], st["ultimo"] = True, "Detenido con ! (ejes sostenidos)"
                res.success, res.message = True, st["ultimo"]
                return res
            if nombre == "rearmar":
                with lock:
                    if st["paro_amr"]:
                        res.success, res.message = False, "Paro del AMR activo: primero liberarlo"
                        return res
                    st["paro"], st["ultimo"] = False, "Rearme enviado a la NXP"
                res.success, res.message = True, st["ultimo"]
                return res
            if nombre.startswith("pinza_"):
                with lock:
                    if st["paro"] or st["paro_amr"] or st["ocupado"]:
                        res.success, res.message = False, "pinza: FALLO. PARO activo u Ocupado"
                        return res
                    st["pinza"] = 1000 if nombre == "pinza_abrir" else 0
                time.sleep(1.0)
                res.success, res.message = True, "%s: OK" % nombre.replace("_", " ")
                return res
            if nombre == "trabajo":
                ok, lineas = mover_a(Q_TRABAJO)
                res.success, res.message = ok, "ir trabajo: " + ("OK" if ok else " | ".join(lineas))
                return res
            res.success, res.message = False, "no simulado"
            return res
        return fn

    def on_estop(m):
        with lock:
            if m.data and not st["paro_amr"]:
                st["paro"] = True
            st["paro_amr"] = bool(m.data)

    for nombre in ("inicializar", "homing", "trabajo", "pinza_abrir", "pinza_cerrar", "detener", "rearmar"):
        n.create_service(Trigger, "/cobot/" + nombre, servicio(nombre), callback_group=cb)
    if "--cmd" in sys.argv:
        n.create_subscription(String, "/cobot/cmd", on_cmd, 10, callback_group=cb)
    n.create_subscription(Bool, "/tlaloc/estop", on_estop, 10, callback_group=cb)
    n.create_timer(0.05, paso, callback_group=cb)
    n.create_timer(0.5, estado, callback_group=cb)
    print("brazo_nxp falso listo" + (" (con /cobot/cmd)" if "--cmd" in sys.argv else ""), flush=True)
    ex = MultiThreadedExecutor(num_threads=4)
    ex.add_node(n)
    t_end = time.monotonic() + dur
    while rclpy.ok() and time.monotonic() < t_end:
        ex.spin_once(timeout_sec=0.05)
    n.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
