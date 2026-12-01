#!/usr/bin/env python3
"""Cámara falsa para probar el ICD v1.8 SIN la cámara del equipo (no abre ningún dispositivo).

Publica `/camera/image_transport/compressed` (`sensor_msgs/CompressedImage`, JPEG) como lo hace el
`republish` del `camera.launch.py` del equipo: por defecto 1280×720 a 30 fps, con un patrón que se mueve
y la hora, para ver en la Deck que la imagen está viva.

Usarlo SIEMPRE en un dominio distinto al del equipo (37):
  ROS_DOMAIN_ID=99 bash -c 'source /opt/ros/jazzy/setup.bash && python3 -u camara_falsa.py [segundos] [ancho alto fps]'
"""
import os
import sys
import time

import cv2
import numpy as np
import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 120.0
W = int(sys.argv[2]) if len(sys.argv) > 2 else 1280
H = int(sys.argv[3]) if len(sys.argv) > 3 else 720
FPS = float(sys.argv[4]) if len(sys.argv) > 4 else 30.0


def main():
    assert os.environ.get("ROS_DOMAIN_ID") != "37", "no usar el dominio del equipo"
    rclpy.init()
    n = rclpy.create_node("camara_falsa_prueba")
    pub = n.create_publisher(CompressedImage, "/camera/image_transport/compressed", qos_profile_sensor_data)
    base = np.zeros((H, W, 3), np.uint8)
    for x in range(0, W, 80):
        cv2.line(base, (x, 0), (x, H), (60, 60, 60), 1)
    for y in range(0, H, 80):
        cv2.line(base, (0, y), (W, y), (60, 60, 60), 1)
    cuenta = [0]

    def publicar():
        img = base.copy()
        t = time.monotonic()
        cx = int(W / 2 + W / 3 * np.sin(t))
        cv2.circle(img, (cx, H // 2), H // 8, (40, 160, 220), -1)
        cv2.putText(img, f"CAMARA FALSA  {time.strftime('%H:%M:%S')}  #{cuenta[0]}", (40, 80),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.6, (200, 200, 200), 3)
        ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok:
            return
        m = CompressedImage()
        m.header.stamp = n.get_clock().now().to_msg()
        m.header.frame_id = "camera_optical_frame"
        m.format = "bgr8; jpeg compressed bgr8"
        m.data = enc.tobytes()
        pub.publish(m)
        cuenta[0] += 1

    n.create_timer(1.0 / FPS, publicar)
    print(f"camara falsa lista: {W}x{H} @ {FPS:.0f} fps", flush=True)
    t_end = time.monotonic() + DUR
    while rclpy.ok() and time.monotonic() < t_end:
        rclpy.spin_once(n, timeout_sec=0.05)
    print(f"fin camara falsa, cuadros publicados: {cuenta[0]}", flush=True)
    n.destroy_node()
    rclpy.try_shutdown()


if __name__ == "__main__":
    main()
