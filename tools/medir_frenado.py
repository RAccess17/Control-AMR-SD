#!/usr/bin/env python3
"""Mide la distancia de frenado con la odometría del EKF del equipo (SOLO LECTURA, Fase 3).

Cada vez que lo que el gate deja pasar a los motores (/tlaloc/cmd_vel_safe) cae de ≥ 0.10 m/s a cero,
toma la pose de /odom (EKF) en ese instante y espera a que el robot quede quieto (|v| < 0.01 m/s
durante 0.3 s). Imprime distancia y tiempo de frenado, y la velocidad medida justo antes.
También imprime los cambios de estado del gate. Solo se suscribe; no publica nada.

Uso en la NUC, con la base del equipo corriendo:
  ROS_DOMAIN_ID=37 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u medir_frenado.py [segundos]'
"""
import math
import sys
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from std_msgs.msg import String

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 1500.0


def hora():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int(t * 1000) % 1000:03d}"


def main():
    rclpy.init()
    n = rclpy.create_node("medir_frenado_deck_teleop")
    st = {"cmd": 0.0, "odom": None, "v": 0.0, "evento": None, "quieto_desde": None,
          "gate": None, "n": 0}

    def on_cmd(m):
        v = math.hypot(m.linear.x, m.linear.y)
        if st["cmd"] >= 0.10 and v < 1e-6 and st["odom"] is not None and st["evento"] is None:
            st["evento"] = {"t": time.monotonic(), "p": st["odom"], "v0": st["v"], "cmd0": st["cmd"],
                            "hora": hora()}
            print(f"{hora()} PARO ordenado (cmd {st['cmd']:.2f} m/s, medida {st['v']:.2f} m/s)", flush=True)
        st["cmd"] = v

    def on_odom(m):
        p = m.pose.pose.position
        st["odom"] = (p.x, p.y)
        st["v"] = math.hypot(m.twist.twist.linear.x, m.twist.twist.linear.y)
        ev = st["evento"]
        if ev is None:
            return
        if st["v"] < 0.01:
            st["quieto_desde"] = st["quieto_desde"] or time.monotonic()
            if time.monotonic() - st["quieto_desde"] >= 0.3:
                d = math.hypot(p.x - ev["p"][0], p.y - ev["p"][1])
                t = st["quieto_desde"] - ev["t"]
                st["n"] += 1
                print(f"{hora()} FRENADO #{st['n']}: {d * 100:.1f} cm en {t:.2f} s "
                      f"(desde {ev['v0']:.2f} m/s medidos; paro a las {ev['hora']})", flush=True)
                st["evento"], st["quieto_desde"] = None, None
        else:
            st["quieto_desde"] = None
        if ev is not None and time.monotonic() - ev["t"] > 5.0:
            print(f"{hora()} aviso: el robot no quedó quieto en 5 s tras el paro", flush=True)
            st["evento"], st["quieto_desde"] = None, None

    def on_gate(m):
        if m.data != st["gate"]:
            st["gate"] = m.data
            print(f"{hora()} gate: {m.data}", flush=True)

    n.create_subscription(Twist, "/tlaloc/cmd_vel_safe", on_cmd, 20)
    n.create_subscription(Odometry, "/odom", on_odom, 50)
    n.create_subscription(String, "/tlaloc/motion_state", on_gate, 10)
    print("medidor de frenado listo", flush=True)
    t0 = time.monotonic()
    while time.monotonic() - t0 < DUR:
        rclpy.spin_once(n, timeout_sec=0.02)
    n.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
