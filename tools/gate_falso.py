#!/usr/bin/env python3
"""Gate falso para probar la teleop SIN el robot (imita la interfaz del motion_safety_gate del equipo).

Ofrece /tlaloc/arm_motion y /tlaloc/disarm_motion, publica /tlaloc/motion_state y registra lo que
llega a /cmd_vel_nav (una línea cada vez que cambia el valor).

Usarlo SIEMPRE en un dominio distinto al del equipo (37), para no cruzarse con nada suyo:
  ROS_DOMAIN_ID=99 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u gate_falso.py [segundos]'
y lanzar la Deck con `--domain 99`. No deja archivos en la NUC.
"""
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from std_msgs.msg import String
from std_srvs.srv import Trigger

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 300.0


def main():
    rclpy.init()
    n = rclpy.create_node("gate_falso_prueba")
    estado = ["BLOCKED"]
    st = n.create_publisher(String, "/tlaloc/motion_state", 10)

    def arm(_req, res):
        estado[0] = "ARMED"
        res.success, res.message = True, "Rearmado (gate falso)"
        print("SRV arm", flush=True)
        return res

    def disarm(_req, res):
        estado[0] = "BLOCKED"
        res.success, res.message = True, "BLOCKED (gate falso)"
        print("SRV disarm", flush=True)
        return res

    n.create_service(Trigger, "/tlaloc/arm_motion", arm)
    n.create_service(Trigger, "/tlaloc/disarm_motion", disarm)
    ultimo, cuenta = [None], [0]

    def rx(m):
        v = (round(m.linear.x, 2), round(m.linear.y, 2), round(m.angular.z, 2))
        cuenta[0] += 1
        if v != ultimo[0]:
            print(f"RX {v[0]:+.2f} {v[1]:+.2f} {v[2]:+.2f}  (n={cuenta[0]})", flush=True)
            ultimo[0] = v

    n.create_subscription(Twist, "/cmd_vel_nav", rx, 10)
    n.create_timer(0.5, lambda: st.publish(String(data=estado[0])))
    print("gate falso listo", flush=True)
    t = time.monotonic()
    while time.monotonic() - t < DUR:
        rclpy.spin_once(n, timeout_sec=0.05)
    print(f"fin gate falso, mensajes recibidos: {cuenta[0]}", flush=True)
    n.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
