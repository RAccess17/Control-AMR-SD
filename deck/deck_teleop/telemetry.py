"""Telemetría del robot (ICD v1.2 §4.7–4.8) en coordenadas de dibujo. Sin E/S."""
import math


def scan_points(r_cm, angle_min_deg=-180, step_deg=2, max_m=None):
    """Sectores del LiDAR → lista de (x, y) en metros en base_link (x adelante, y izquierda).
    Usa el centro de cada sector; descarta los vacíos (0) y los que pasan de `max_m`."""
    pts = []
    for i, r in enumerate(r_cm or ()):
        if not r:
            continue
        d = r / 100.0
        if max_m is not None and d > max_m:
            continue
        a = math.radians(angle_min_deg + (i + 0.5) * step_deg)
        pts.append((d * math.cos(a), d * math.sin(a)))
    return pts


def to_screen(x, y, cx, cy, px_per_m):
    """base_link → pantalla con el frente del robot hacia arriba (y izquierda = izquierda)."""
    return int(round(cx - y * px_per_m)), int(round(cy - x * px_per_m))


def nearest(r_cm):
    """Distancia (m) del obstáculo más cercano, o None."""
    v = [r for r in (r_cm or ()) if r]
    return min(v) / 100.0 if v else None
