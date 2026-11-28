#!/usr/bin/env python3
"""Monitor de SOLO LECTURA del gate del equipo para las pruebas de la Fase 3.

Imprime (con hora) cada cambio en lo que el gate deja pasar a los motores (/tlaloc/cmd_vel_safe),
en su estado (/tlaloc/motion_state), en /tlaloc/motion_enabled, en el paro del firmware
(/tlaloc/estop) y en el número de publicadores de /cmd_vel_nav. Solo se suscribe; no publica nada.

Uso en la NUC (con la base del equipo corriendo):
  ROS_DOMAIN_ID=37 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u monitor_gate.py [segundos]'
"""
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from std_msgs.msg import Bool, String

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 1200.0


def main():
    rclpy.init()
    n = rclpy.create_node("monitor_gate_deck_teleop")
    ultimo = {}

    def show(clave, valor):
        if ultimo.get(clave) != valor:
            ultimo[clave] = valor
            print(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} {clave}: {valor}",
                  flush=True)

    n.create_subscription(Twist, "/tlaloc/cmd_vel_safe", lambda m: show(
        "safe", f"{m.linear.x:+.2f} {m.linear.y:+.2f} {m.angular.z:+.2f}"), 10)
    n.create_subscription(String, "/tlaloc/motion_state", lambda m: show("gate", m.data), 10)
    n.create_subscription(Bool, "/tlaloc/motion_enabled", lambda m: show("enabled", m.data), 10)
    n.create_subscription(Bool, "/tlaloc/estop", lambda m: show("estop_fw", m.data), 10)
    n.create_timer(0.5, lambda: show("pubs_cmd_vel_nav", n.count_publishers("/cmd_vel_nav")))
    print("monitor listo", flush=True)
    t = time.monotonic()
    while time.monotonic() - t < DUR:
        rclpy.spin_once(n, timeout_sec=0.05)
    n.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
