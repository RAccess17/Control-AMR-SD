"""Gemelo del cobot de 4 GDL (ADR-0009). Solo cálculo, sin E/S ni pygame.

Geometría copiada (solo lectura, 2026-12-01) de los archivos del equipo:
- `tlaloc_cobot/cinematica.py`: `Parametros` (DH estándar corregida con el CAD) y `puntos_plano`;
- `tlaloc_bringup/urdf/tlaloc.urdf` v3: `cobot_base` sobre `base_link`.
Si el equipo cambia la geometría, hay que actualizar este archivo. Las pruebas comparan contra
valores calculados con su `fk_cobot` / `puntos_plano`.
"""
import math

A = (0.0, 0.41761, 0.38000, 0.22000)          # a_i (m)
D = (0.17995, -0.07550, 0.0, 0.0)              # d_i (m); d2 = desfase lateral del plano del brazo
THETA_OFF_DEG = (0.0, 13.091, -165.361, 180.0)
SIGNO_DH = (1.0, 1.0, -1.0, 1.0)
Q_MIN_DEG = (-90.0, -180.0, -315.0, -175.0)
Q_MAX_DEG = (90.0, 0.0, 0.0, 175.0)
BASE_EN_ROBOT = (-0.100, 0.0, 0.28)            # cobot_base en base_link (m), del URDF

# Cuerpo del AMR (base_link, m; del URDF v3: el piso está en z = 0)
# (nombre, x0, x1, y0, y1, z0, z1)
CUERPO = (
    ("chasis", -0.285, 0.285, -0.1675, 0.1675, 0.023, 0.178),         # chasis + piso medio
    ("segundo piso", -0.025, 0.285, -0.1675, 0.1675, 0.178, 0.273),   # al frente, bajo el LiDAR
    ("LiDAR", 0.150, 0.220, -0.035, 0.035, 0.273, 0.335),             # láser en (0.185, 0, 0.315)
    ("pedestal", -0.170, -0.030, -0.070, 0.070, 0.178, 0.280),        # bajo el hombro del brazo
)
RUEDAS = ((0.20, 0.215), (0.20, -0.215), (-0.20, 0.215), (-0.20, -0.215))   # (x, y) del centro
RADIO_RUEDA = 0.103
LIDAR = (0.185, 0.315)
AVISO_M = 0.05       # tramo a menos de esto del cuerpo, del LiDAR o del piso ⇒ ámbar (solo aviso visual)


def theta(q_deg):
    """θ_i = signo_i · q_i + offset_i (rad)."""
    return [SIGNO_DH[i] * math.radians(q_deg[i]) + math.radians(THETA_OFF_DEG[i]) for i in range(4)]


def puntos_plano(q_deg):
    """Puntos en el plano del brazo, como `puntos_plano` del equipo: [(r, z)] de hombro, codo, muñeca y
    pinza (TCP), con r = distancia horizontal desde el eje de q1 y z desde `cobot_base` (m)."""
    th = theta(q_deg)
    e2 = -th[1]
    e3 = e2 - th[2]
    e4 = e3 - th[3]
    p2 = (0.0, D[0])
    p3 = (p2[0] + A[1] * math.cos(e2), p2[1] + A[1] * math.sin(e2))
    p4 = (p3[0] + A[2] * math.cos(e3), p3[1] + A[2] * math.sin(e3))
    tcp = (p4[0] + A[3] * math.cos(e4), p4[1] + A[3] * math.sin(e4))
    return [p2, p3, p4, tcp]


def a_robot(q_deg, punto):
    """(r, z) del plano del brazo → (x, y, z) en `base_link` (vista superior con el giro de q1)."""
    r, z = punto
    t1 = math.radians(q_deg[0]) * SIGNO_DH[0] + math.radians(THETA_OFF_DEG[0])
    d2 = D[1]
    x = r * math.cos(t1) - d2 * math.sin(t1)
    y = r * math.sin(t1) + d2 * math.cos(t1)
    return BASE_EN_ROBOT[0] + x, BASE_EN_ROBOT[1] + y, BASE_EN_ROBOT[2] + z


def lateral(q_deg):
    """Vista lateral en `base_link`: [(x, z)] de base, hombro, codo, muñeca y TCP, proyectados sobre el
    plano x-z del robot (con el giro de q1, el brazo se acorta en la proyección)."""
    pts = [(BASE_EN_ROBOT[0], BASE_EN_ROBOT[2])]
    for p in puntos_plano(q_deg):
        x, _, z = a_robot(q_deg, p)
        pts.append((x, z))
    return pts


def superior(q_deg):
    """Vista superior en `base_link`: [(x, y)] de base, hombro, codo, muñeca y TCP."""
    pts = [(BASE_EN_ROBOT[0], BASE_EN_ROBOT[1])]
    for p in puntos_plano(q_deg):
        x, y, _ = a_robot(q_deg, p)
        pts.append((x, y))
    return pts


def fuera_de_limites(q_deg):
    return [i for i in range(4) if not Q_MIN_DEG[i] - 1e-6 <= q_deg[i] <= Q_MAX_DEG[i] + 1e-6]


def _dist_caja(x, y, z, caja):
    _, x0, x1, y0, y1, z0, z1 = caja
    dx = max(x0 - x, 0.0, x - x1)
    dy = max(y0 - y, 0.0, y - y1)
    dz = max(z0 - z, 0.0, z - z1)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def puntos_3d(q_deg):
    """[(x, y, z)] en `base_link` (m) de base, hombro, codo, muñeca y TCP."""
    return [BASE_EN_ROBOT] + [a_robot(q_deg, p) for p in puntos_plano(q_deg)]


def tramos_cerca(q_deg, margen=AVISO_M):
    """Índices de los tramos (0 = hombro-codo, 1 = codo-muñeca, 2 = muñeca-TCP) que pasan a menos de
    `margen` del cuerpo del AMR, del LiDAR o del piso (en 3D). En la Deck y en el puente bloquea los
    destinos (ADR-0005 rev. 2); la revisión real de choques la hace el firmware del equipo. El pedestal
    no cuenta para el tramo que sale del hombro (siempre está junto a él)."""
    pts = puntos_3d(q_deg)[1:]          # hombro, codo, muñeca, TCP
    malos = []
    for i in range(3):
        a, b = pts[i], pts[i + 1]
        for k in range(1, 21):
            t = k / 20
            x, y, z = (a[j] + (b[j] - a[j]) * t for j in range(3))
            if z < margen or any(_dist_caja(x, y, z, c) < margen for c in CUERPO
                                 if not (i == 0 and c[0] == "pedestal")):
                malos.append(i)
                break
    return malos


# ---------------------------------------------------------------- control (ADR-0005 rev. 2)
# Marco 0 del brazo: origen en cobot_base, x al frente con q1 = 0, z hacia arriba; en mm, como el
# comando `xyz` de la NXP. La NXP elige q4; la Deck supone la pinza horizontal para el fantasma.
LEJOS_MM = 150.0            # destino más lejos que esto del TCP actual ⇒ hay que confirmarlo


def tcp_mm(q_deg):
    """TCP en el marco 0 del brazo (mm)."""
    x, y, z = a_robot(q_deg, puntos_plano(q_deg)[3])
    return ((x - BASE_EN_ROBOT[0]) * 1000.0, (y - BASE_EN_ROBOT[1]) * 1000.0,
            (z - BASE_EN_ROBOT[2]) * 1000.0)


def _a_limites(i, q):
    for k in (0, -360.0, 360.0, -720.0, 720.0):
        if Q_MIN_DEG[i] - 1e-6 <= q + k <= Q_MAX_DEG[i] + 1e-6:
            return q + k
    return q


def ik_mm(xyz_mm):
    """q1..q4 (grados) que llevan el TCP a `xyz_mm` con la pinza horizontal, o None si no se puede.
    Prueba codo arriba y codo abajo y devuelve la primera solución dentro de los límites."""
    x, y, z = (v / 1000.0 for v in xyz_mm)
    d2 = D[1]
    rr = x * x + y * y - d2 * d2
    if rr <= 1e-9:
        return None
    r = math.sqrt(rr)
    t1 = math.atan2(y, x) - math.atan2(d2, r)
    wx, wz = r - A[3], z                      # muñeca (pinza horizontal: e4 = 0)
    dx, dz = wx, wz - D[0]
    L = math.hypot(dx, dz)
    if L > A[1] + A[2] - 1e-6 or L < abs(A[1] - A[2]) + 1e-6:
        return None
    base = math.atan2(dz, dx)
    alfa = math.acos(max(-1.0, min(1.0, (A[1] ** 2 + L * L - A[2] ** 2) / (2 * A[1] * L))))
    for e2 in (base + alfa, base - alfa):
        cx, cz = A[1] * math.cos(e2), D[0] + A[1] * math.sin(e2)
        e3 = math.atan2(wz - cz, wx - cx)
        th = (t1, -e2, e2 - e3, e3)
        q = [_a_limites(i, math.degrees((th[i] - math.radians(THETA_OFF_DEG[i])) / SIGNO_DH[i]))
             for i in range(4)]
        q[0] = math.degrees(t1)              # θ1 = q1 (signo 1, sin desfase)
        if not fuera_de_limites(q):
            return q
    return None


def validar_destino(xyz_mm, q_actual=None, confirmado=False):
    """(ok, motivo, q) de un destino `xyz` (mm). Mismas reglas en la Deck y en el puente (ROS-19)."""
    try:
        xyz = [float(v) for v in xyz_mm]
    except (TypeError, ValueError):
        return False, "destino inválido", None
    if len(xyz) != 3 or not all(math.isfinite(v) and abs(v) < 2000.0 for v in xyz):
        return False, "destino inválido", None
    q = ik_mm(xyz)
    if q is None:
        return False, "fuera de alcance o de límites", None
    if tramos_cerca(q):
        return False, "muy cerca del cuerpo o del LiDAR", q
    if q_actual is not None and not confirmado:
        if math.dist(tcp_mm(q_actual), xyz) > LEJOS_MM:
            return False, "lejos: hay que confirmar", q
    return True, None, q
