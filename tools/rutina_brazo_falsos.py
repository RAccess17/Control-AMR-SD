#!/usr/bin/env python3
"""Rutina y brazo falsos para probar el ICD v1.7 SIN el robot (imitan `rutina` y `brazo_nxp` del equipo).

- Nodo `rutina` (mismo nombre que el del equipo): publica `/rutina/estado` (JSON, 2 Hz), ofrece
  `/rutina/detener` y tiene un publicador en `/cmd_vel_nav` callado (como el real).
- Publica `/cobot/estado` (2 Hz, formato de `brazo_nxp`) y ofrece `/cobot/detener`.
- Órdenes por stdin, una por línea: `ocupada`, `libre`, `publicar` (manda 0.05 m/s a 10 Hz en
  `/cmd_vel_nav`, como si otro nodo moviera el robot), `callar`, `salir`.
- Imprime `LLAMADO <servicio>` cada vez que alguien llama a un servicio de paro.

Usarlo SIEMPRE en un dominio distinto al del equipo (37):
  ROS_DOMAIN_ID=99 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u rutina_brazo_falsos.py'
"""
import json
import os
import sys
import threading

import rclpy
from geometry_msgs.msg import Twist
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

    def estado():
        pub_r.publish(String(data=json.dumps({"ocupado": st["ocupado"], "paso": st["paso"],
                                              "ultimo": "", "ok": None, "ciclos": 0,
                                              "correccion_mm": None})))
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

    n.create_service(Trigger, "/rutina/detener", detener_rutina)
    n.create_service(Trigger, "/cobot/detener", detener_cobot)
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

    threading.Thread(target=lector, daemon=True).start()
    print("falsos listos", flush=True)
    while rclpy.ok() and not salir.is_set():
        rclpy.spin_once(n, timeout_sec=0.05)
    n.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
