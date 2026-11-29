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


# ---------------------------------------------------------------- paredes (split-and-merge)
def _dist_to_line(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    n = math.hypot(dx, dy)
    if n < 1e-9:
        return math.hypot(x - x1, y - y1)
    return abs(dy * (x - x1) - dx * (y - y1)) / n


def _split(pts, tol):
    """Divide recursivamente donde un punto se aleja más de `tol` de la recta extremo–extremo."""
    if len(pts) < 3:
        return [pts]
    a, b = pts[0], pts[-1]
    k, dmax = 0, -1.0
    for i in range(1, len(pts) - 1):
        d = _dist_to_line(pts[i], a, b)
        if d > dmax:
            k, dmax = i, d
    if dmax <= tol:
        return [pts]
    return _split(pts[:k + 1], tol) + _split(pts[k:], tol)


def _fit(pts):
    """Recta de mínimos cuadrados (total) y extremos proyectados: más estable que unir los extremos."""
    n = len(pts)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    syy = sum((p[1] - my) ** 2 for p in pts)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
    ang = 0.5 * math.atan2(2 * sxy, sxx - syy)
    ux, uy = math.cos(ang), math.sin(ang)
    ts = [(p[0] - mx) * ux + (p[1] - my) * uy for p in pts]
    return (mx + min(ts) * ux, my + min(ts) * uy), (mx + max(ts) * ux, my + max(ts) * uy)


def _merge(segs, max_ang_deg, max_off, max_gap):
    """Une tramos consecutivos casi colineales (mismo muro partido por ruido)."""
    out = []
    for seg in segs:
        if out:
            a, b = _fit(out[-1])
            c, d = _fit(seg)
            ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
            ang2 = math.atan2(d[1] - c[1], d[0] - c[0])
            dang = abs((ang1 - ang2 + math.pi / 2) % math.pi - math.pi / 2)
            off = max(_dist_to_line(c, a, b), _dist_to_line(d, a, b))
            hueco = math.hypot(seg[0][0] - out[-1][-1][0], seg[0][1] - out[-1][-1][1])
            if dang <= math.radians(max_ang_deg) and off <= max_off and hueco <= max_gap:
                out[-1] = out[-1] + seg[1:] if out[-1][-1] == seg[0] else out[-1] + seg
                continue
        out.append(seg)
    return out


def merge_collinear(walls, max_ang_deg=10.0, max_off=0.08, max_gap=0.60):
    """Une paredes casi colineales aunque no sean vecinas (un muro tapado en partes por objetos).
    Repite hasta que no haya más uniones; la pared unida va de la proyección mínima a la máxima."""
    walls = list(walls)
    cambio = True
    while cambio:
        cambio = False
        for i in range(len(walls)):
            for j in range(i + 1, len(walls)):
                (a, b), (c, d) = walls[i], walls[j]
                ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
                ang2 = math.atan2(d[1] - c[1], d[0] - c[0])
                dang = abs((ang1 - ang2 + math.pi / 2) % math.pi - math.pi / 2)
                if dang > math.radians(max_ang_deg):
                    continue
                if max(_dist_to_line(c, a, b), _dist_to_line(d, a, b)) > max_off:
                    continue
                hueco = min(math.hypot(p[0] - q[0], p[1] - q[1]) for p in (a, b) for q in (c, d))
                # ¿se solapan a lo largo de la recta? (entonces el hueco entre extremos no importa)
                ux, uy = math.cos(ang1), math.sin(ang1)
                t_ab = sorted(((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) for p in (a, b))
                t_cd = sorted(((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) for p in (c, d))
                solapan = t_cd[0] <= t_ab[1] and t_ab[0] <= t_cd[1]
                if hueco > max_gap and not solapan:
                    continue
                largo1 = math.hypot(b[0] - a[0], b[1] - a[1])
                largo2 = math.hypot(d[0] - c[0], d[1] - c[1])
                # recta del más largo, extendida a los extremos de ambos
                (p0, p1) = (a, b) if largo1 >= largo2 else (c, d)
                ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
                ux, uy = math.cos(ang), math.sin(ang)
                ts = [((p[0] - p0[0]) * ux + (p[1] - p0[1]) * uy) for p in (a, b, c, d)]
                walls[i] = ((p0[0] + min(ts) * ux, p0[1] + min(ts) * uy),
                            (p0[0] + max(ts) * ux, p0[1] + max(ts) * uy))
                del walls[j]
                cambio = True
                break
            if cambio:
                break
    return walls


def extract_walls(points, gap=0.35, tol=0.06, min_pts=5, min_len=0.30, step_deg=1.0,
                  merge_ang_deg=12.0, merge_off=0.08):
    """Puntos del LiDAR ordenados por ángulo → paredes [((x1, y1), (x2, y2)), …] en metros.

    1) corta donde dos puntos vecinos están más lejos que `gap` (que crece con la distancia, porque
       a lo lejos los sectores del LiDAR quedan más separados);
    2) divide cada grupo donde se curva más de `tol` (esquinas);
    3) une tramos contiguos casi colineales (un muro partido por ruido);
    4) conserva los tramos con ≥ `min_pts` puntos y ≥ `min_len` de largo, ajustados por mínimos cuadrados."""
    paso = math.radians(step_deg)
    grupos, actual = [], []
    for p in points:
        if actual:
            r = math.hypot(*p)
            g = max(gap, 3.0 * r * paso)       # 3 sectores de separación a esa distancia
        if actual and math.hypot(p[0] - actual[-1][0], p[1] - actual[-1][1]) > g:
            grupos.append(actual)
            actual = []
        actual.append(p)
    if actual:
        grupos.append(actual)
    paredes = []
    for g in grupos:
        for seg in _merge(_split(g, tol), merge_ang_deg, merge_off, gap):
            if len(seg) < min_pts:
                continue
            a, b = _fit(seg)
            if math.hypot(b[0] - a[0], b[1] - a[1]) >= min_len:
                paredes.append((a, b))
    return merge_collinear(paredes)


def _dist_to_segment(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    n2 = dx * dx + dy * dy
    t = 0.0 if n2 < 1e-12 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / n2))
    return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))


def points_off_walls(points, walls, tol=0.08):
    """Los puntos que NO caen sobre ninguna pared (a más de `tol` de todos los segmentos)."""
    return [p for p in points if all(_dist_to_segment(p, a, b) > tol for a, b in walls)]


# ---------------------------------------------------------------- mapa (ICD v1.4)
def fit_map(width, height, box_w, box_h):
    """Píxeles de pantalla por celda para que el mapa quepa en la caja, conservando proporción."""
    return min(box_w / width, box_h / height)


def world_to_map_screen(x, y, m, x0, y0, px_per_cell):
    """Punto del marco `map` (m) → pantalla. (x0, y0) = esquina superior izquierda del mapa dibujado;
    +x a la derecha, +y hacia arriba (fila 0 del mapa = abajo)."""
    ox, oy = m["origin"][0], m["origin"][1]
    col = (x - ox) / m["resolution"]
    fila = (y - oy) / m["resolution"]
    return int(round(x0 + col * px_per_cell)), int(round(y0 + (m["height"] - fila) * px_per_cell))


def robot_to_map(px, py, pose):
    """Punto en base_link → marco de la pose (map u odom)."""
    x, y, yaw = pose[0], pose[1], pose[2]
    c, s = math.cos(yaw), math.sin(yaw)
    return x + c * px - s * py, y + s * px + c * py


# ---------------------------------------------------------------- silueta del AMR (vista superior)
# Medidas del URDF del equipo (tlaloc_bringup/urdf/tlaloc.urdf), en base_link (m): lo mismo que
# dibuja RViz visto desde arriba. (cx, cy, largo_x, ancho_y, parte)
AMR_TOP_VIEW = (
    (0.212, 0.212, 0.206, 0.084, "rueda"),     # ruedas mecanum (Ø 0.206 m, ancho 0.084 m)
    (0.212, -0.212, 0.206, 0.084, "rueda"),
    (-0.212, 0.212, 0.206, 0.084, "rueda"),
    (-0.212, -0.212, 0.206, 0.084, "rueda"),
    (0.0, 0.0, 0.57, 0.335, "chasis"),         # chasis de aluminio 0.57 × 0.335
    (0.13, 0.0, 0.31, 0.33, "piso"),           # segundo piso (MDF)
)


def amr_polygons(pose, escala=1.0):
    """Rectángulos de la silueta del AMR en el marco de la pose: [(parte, [(x, y) × 4]), …]."""
    out = []
    for cx, cy, lx, ly, parte in AMR_TOP_VIEW:
        esquinas = [(cx + sx * lx / 2, cy + sy * ly / 2) for sx, sy in ((1, 1), (1, -1), (-1, -1), (-1, 1))]
        out.append((parte, [robot_to_map(x * escala, y * escala, pose) for x, y in esquinas]))
    return out


def map_screen_to_world(px, py, m, x0, y0, px_per_cell):
    """Inversa de world_to_map_screen: pantalla → marco `map` (m)."""
    col = (px - x0) / px_per_cell
    fila = m["height"] - (py - y0) / px_per_cell
    return m["origin"][0] + col * m["resolution"], m["origin"][1] + fila * m["resolution"]
