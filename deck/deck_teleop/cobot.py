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

# Cuerpo del AMR en la vista lateral (base_link, m; del URDF v3: el piso está en z = 0)
# (nombre, x0, x1, z0, z1)
CUERPO = (
    ("chasis", -0.285, 0.285, 0.023, 0.178),          # chasis + piso medio
    ("segundo piso", -0.025, 0.285, 0.178, 0.273),    # al frente, bajo el LiDAR
    ("LiDAR", 0.150, 0.220, 0.273, 0.335),            # láser en (0.185, 0.315)
    ("pedestal", -0.170, -0.030, 0.178, 0.280),       # bajo el hombro del brazo
)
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


def _dist_caja(x, z, caja):
    _, x0, x1, z0, z1 = caja
    dx = max(x0 - x, 0.0, x - x1)
    dz = max(z0 - z, 0.0, z - z1)
    return math.hypot(dx, dz)


def tramos_cerca(q_deg, margen=AVISO_M):
    """Índices de los tramos (0 = hombro-codo, 1 = codo-muñeca, 2 = muñeca-TCP) que, en la vista
    lateral, pasan a menos de `margen` del cuerpo del AMR, del LiDAR o del piso. Solo aviso visual:
    la revisión real de choques la hace el firmware del equipo. El pedestal no cuenta para el tramo
    que sale del hombro (siempre está junto a él)."""
    pts = lateral(q_deg)[1:]          # hombro, codo, muñeca, TCP
    malos = []
    for i in range(3):
        (xa, za), (xb, zb) = pts[i], pts[i + 1]
        cerca = False
        for k in range(1, 21):
            t = k / 20
            x, z = xa + (xb - xa) * t, za + (zb - za) * t
            if z < margen or any(_dist_caja(x, z, c) < margen for c in CUERPO
                                 if not (i == 0 and c[0] == "pedestal")):
                cerca = True
                break
        if cerca:
            malos.append(i)
    return malos
