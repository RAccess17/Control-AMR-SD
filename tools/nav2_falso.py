#!/usr/bin/env python3
"""Nav2 falso para probar el envío de metas SIN el robot (ADR-0006, ICD v1.6).

Ofrece las acciones `navigate_to_pose` (acepta, publica /plan y feedback durante ~6 s y termina en
SUCCEEDED; se puede cancelar) y `compute_path_to_pose` (ruta recta desde (0, 0); sin ruta si x > 8 m).
Con `--optix` crea además un nodo `optix_bridge` con un cliente de la acción, para comprobar que la
Deck queda bloqueada cuando "Optix está conectado".

Usarlo SIEMPRE en un dominio distinto al del equipo:
  ROS_DOMAIN_ID=99 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u nav2_falso.py [segundos] [--optix]'
"""
import math
import sys
import time

import rclpy
from geometry_msgs.msg import PoseStamped
from nav2_msgs.action import ComputePathToPose, NavigateToPose
from nav_msgs.msg import Path
from rclpy.action import ActionClient, ActionServer, CancelResponse, GoalResponse
from rclpy.executors import MultiThreadedExecutor

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
DUR = float(ARGS[0]) if ARGS else 300.0
OPTIX = "--optix" in sys.argv


def ruta(gx, gy, n=20):
    p = Path()
    p.header.frame_id = "map"
    for i in range(n + 1):
        ps = PoseStamped()
        ps.header.frame_id = "map"
        ps.pose.position.x, ps.pose.position.y = gx * i / n, gy * i / n
        ps.pose.orientation.w = 1.0
        p.poses.append(ps)
    return p


def main():
    rclpy.init()
    n = rclpy.create_node("bt_navigator")          # mismo nombre que el servidor real
    plan_pub = n.create_publisher(Path, "/plan", 10)

    def nav_exec(handle):
        g = handle.request.pose.pose.position
        print(f"NAV meta recibida x={g.x:.2f} y={g.y:.2f}", flush=True)
        plan_pub.publish(ruta(g.x, g.y))
        total = math.hypot(g.x, g.y)
        fb = NavigateToPose.Feedback()
        for i in range(30):
            if handle.is_cancel_requested:
                handle.canceled()
                print("NAV meta CANCELADA", flush=True)
                return NavigateToPose.Result()
            fb.distance_remaining = total * (1 - i / 30)
            fb.estimated_time_remaining.sec = int((30 - i) * 0.2)
            handle.publish_feedback(fb)
            time.sleep(0.2)
        handle.succeed()
        print("NAV meta SUCCEEDED", flush=True)
        return NavigateToPose.Result()

    def path_exec(handle):
        g = handle.request.goal.pose.position
        res = ComputePathToPose.Result()
        if g.x > 8.0:
            print(f"PATH sin ruta a x={g.x:.2f}", flush=True)
            handle.succeed()
            return res
        res.path = ruta(g.x, g.y)
        print(f"PATH ruta a x={g.x:.2f} y={g.y:.2f}", flush=True)
        handle.succeed()
        return res

    ActionServer(n, NavigateToPose, "navigate_to_pose", nav_exec,
                 goal_callback=lambda _g: GoalResponse.ACCEPT,
                 cancel_callback=lambda _h: CancelResponse.ACCEPT)
    ActionServer(n, ComputePathToPose, "compute_path_to_pose", path_exec)
    nodos = [n]
    if OPTIX:
        o = rclpy.create_node("optix_bridge")
        ActionClient(o, NavigateToPose, "navigate_to_pose")
        nodos.append(o)
        print("cliente optix_bridge simulado", flush=True)
    ex = MultiThreadedExecutor()
    for x in nodos:
        ex.add_node(x)
    print("nav2 falso listo", flush=True)
    t = time.monotonic()
    while time.monotonic() - t < DUR:
        ex.spin_once(timeout_sec=0.05)
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
