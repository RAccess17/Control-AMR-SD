#!/usr/bin/env python3
"""Rutina y brazo falsos para probar el ICD v1.7 SIN el robot (imitan `rutina` y `brazo_nxp` del equipo).

- Nodo `rutina` (mismo nombre que el del equipo): publica `/rutina/estado` (JSON, 2 Hz), ofrece
  `/rutina/detener` y tiene un publicador en `/cmd_vel_nav` callado (como el real).
- Publica `/cobot/estado` (2 Hz, formato de `brazo_nxp`) y ofrece `/cobot/detener`.
- Publica `/cobot/joint_states` (q1..q4) a 10 Hz para el gemelo de la Deck (ICD v1.9): quieto en la
  pose de transporte, o con `--auto` moviéndose despacio alrededor de ella.
- `--auto`: no lee stdin (sirve en segundo plano) y corre `segundos` (por defecto 600).
- `--sin-brazo`: solo la rutina (para usarlo junto con `brazo_nxp_falso.py`, ICD v1.10).
- Órdenes por stdin, una por línea: `ocupada`, `libre`, `publicar` (manda 0.05 m/s a 10 Hz en
  `/cmd_vel_nav`, como si otro nodo moviera el robot), `callar`, `salir`.
- Imprime `LLAMADO <servicio>` cada vez que alguien llama a un servicio de paro.

Usarlo SIEMPRE en un dominio distinto al del equipo (37):
  ROS_DOMAIN_ID=99 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u rutina_brazo_falsos.py'
"""
import json
import math
import os
import sys
import threading
import time

import rclpy
from geometry_msgs.msg import Twist
from sensor_msgs.msg import JointState
from std_msgs.msg import String
from std_srvs.srv import Trigger


def main():
    assert os.environ.get("ROS_DOMAIN_ID") != "37", "no usar el dominio del equipo"
    rclpy.init()
    n = rclpy.create_node("rutina")
    st = {"ocupado": False, "paso": "LIBRE", "publicar": False, "ultimo": "listo"}
    pub_r = n.create_publisher(String, "/rutina/estado", 10)
    pub_c = n.create_publisher(String, "/cobot/estado", 10)
    pub_v = n.create_publisher(Twist, "/cmd_vel_nav", 10)
    pub_j = n.create_publisher(JointState, "/cobot/joint_states", 10)
    auto = "--auto" in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dur = float(args[0]) if args else 600.0
    t0 = time.monotonic()
    q_transporte = [0.0, -33.2, -16.9, -11.3]

    def articulaciones():
        t = time.monotonic() - t0
        q = list(q_transporte)
        if auto:                                  # movimiento suave y dentro de los límites
            q[0] += 40 * math.sin(t / 6)
            q[1] += 15 * math.sin(t / 5)
            q[2] += 25 * math.sin(t / 7)
            q[3] += 20 * math.sin(t / 4)
        js = JointState()
        js.header.stamp = n.get_clock().now().to_msg()
        js.name = ["cobot_q1", "cobot_q2", "cobot_q3", "cobot_q4"]
        js.position = [math.radians(v) for v in q]
        pub_j.publish(js)

    def estado():
        pub_r.publish(String(data=json.dumps({"ocupado": st["ocupado"], "paso": st["paso"],
                                              "ultimo": "", "ok": None, "ciclos": 0,
                                              "correccion_mm": None})))
        if "--sin-brazo" in sys.argv:
            return
        pub_c.publish(String(data="homing=True homing_nxp=True en_trabajo=True ocupado=False "
                                  "pinza=cerrada paro_amr=False q=[0.0 -27.0 -2.1 0.0] "
                                  f"ultimo={st['ultimo']}"))

    def mover():
        if st["publicar"]:
            t = Twist()
            t.linear.x = 0.05
            pub_v.publish(t)

    def detener_rutina(_req, res):
        print("LLAMADO /rutina/detener", flush=True)
        st["ocupado"], st["paso"] = False, "DETENIDA"
        res.success, res.message = True, "Rutina detenida (falsa)"
        return res

    def detener_cobot(_req, res):
        print("LLAMADO /cobot/detener", flush=True)
        st["ultimo"] = "Detenido con ! (ejes sostenidos)"
        res.success, res.message = True, st["ultimo"]
        return res

    sin_brazo = "--sin-brazo" in sys.argv
    n.create_service(Trigger, "/rutina/detener", detener_rutina)
    if not sin_brazo:
        n.create_service(Trigger, "/cobot/detener", detener_cobot)
        n.create_timer(0.1, articulaciones)
    n.create_timer(0.5, estado)
    n.create_timer(0.1, mover)

    salir = threading.Event()

    def lector():
        for line in sys.stdin:
            o = line.strip()
            if o == "ocupada":
                st["ocupado"], st["paso"] = True, "AGARRANDO"
            elif o == "libre":
                st["ocupado"], st["paso"] = False, "LIBRE"
            elif o in ("publicar", "callar"):
                st["publicar"] = o == "publicar"
            elif o == "salir":
                break
            print(f"orden: {o}", flush=True)
        salir.set()

    if not auto:
        threading.Thread(target=lector, daemon=True).start()
    print("falsos listos" + (" (auto)" if auto else ""), flush=True)
    while rclpy.ok() and not salir.is_set() and time.monotonic() - t0 < dur:
        rclpy.spin_once(n, timeout_sec=0.05)
    n.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
