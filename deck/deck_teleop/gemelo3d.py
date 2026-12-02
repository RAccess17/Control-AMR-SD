"""Gemelo 3D del cobot por software (ADR-0010): cámara orbital, escena en caras y proyección.

Sin pygame: la UI recibe polígonos ya proyectados (pantalla, profundidad, tono) y los pinta en
orden del pintor. Coordenadas en `base_link` (m): x al frente, y a la izquierda, z hacia arriba.
"""
import math

from . import cobot

VISTAS = {"ISO": (45.0, 25.0), "Lado": (90.0, 0.0), "Arriba": (90.0, 89.0)}   # (yaw°, pitch°); frente a la derecha
CENTRO = (0.05, 0.0, 0.45)       # a dónde mira la cámara
DIST_REF = 3.2                   # distancia de la cámara con zoom 1 (más cerca ⇒ todo más grande)


class Camara:
    def __init__(self, vista="ISO"):
        self.yaw, self.pitch = VISTAS[vista]
        self.dist = DIST_REF

    def vista(self, nombre):
        self.yaw, self.pitch = VISTAS[nombre]
        self.dist = DIST_REF

    def orbitar(self, dyaw, dpitch):
        self.yaw = (self.yaw + dyaw + 180.0) % 360.0 - 180.0
        self.pitch = max(2.0, min(89.0, self.pitch + dpitch))   # nunca bajo el piso

    def zoom(self, factor):
        self.dist = max(1.4, min(6.0, self.dist / factor))

    def _ejes(self):
        """Posición del ojo y ejes (derecha, arriba, adelante) de la cámara."""
        yw, pt = math.radians(self.yaw), math.radians(self.pitch)
        f = (math.cos(pt) * math.cos(yw), math.cos(pt) * math.sin(yw), -math.sin(pt))   # mira hacia aquí
        ojo = tuple(CENTRO[i] - f[i] * self.dist for i in range(3))
        r = (f[1], -f[0], 0.0)                      # derecha = adelante × z
        n = math.hypot(r[0], r[1]) or 1.0
        r = (r[0] / n, r[1] / n, 0.0)
        u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
        return ojo, r, u, f

    def ojo(self):
        return self._ejes()[0]

    def proyector(self, cx, cy, escala):
        """Función p(x, y, z) → (sx, sy, profundidad) para un área centrada en (cx, cy)."""
        ojo, r, u, f = self._ejes()

        def p(x, y, z):
            d = (x - ojo[0], y - ojo[1], z - ojo[2])
            zc = d[0] * f[0] + d[1] * f[1] + d[2] * f[2]
            zc = max(zc, 0.05)
            xc = d[0] * r[0] + d[1] * r[1] + d[2] * r[2]
            yc = d[0] * u[0] + d[1] * u[1] + d[2] * u[2]
            k = escala * DIST_REF / zc          # antes `self.dist / zc`: el zoom se anulaba solo
            return cx + xc * k, cy - yc * k, zc
        return p


def caja(x0, x1, y0, y1, z0, z1):
    """Las 6 caras de una caja alineada a los ejes, con su normal hacia afuera."""
    v = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    caras = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
    normales = ((-1, 0, 0), (1, 0, 0), (0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1))
    return [([v[i] for i in c], n) for c, n in zip(caras, normales)]


def _base_ortogonal(d):
    ref = (0.0, 0.0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0.0, 0.0)
    e1 = [d[1] * ref[2] - d[2] * ref[1], d[2] * ref[0] - d[0] * ref[2], d[0] * ref[1] - d[1] * ref[0]]
    n1 = math.sqrt(sum(c * c for c in e1))
    e1 = [c / n1 for c in e1]
    e2 = [d[1] * e1[2] - d[2] * e1[1], d[2] * e1[0] - d[0] * e1[2], d[0] * e1[1] - d[1] * e1[0]]
    return e1, e2


def cilindro(a, b, radio, n=10, tapas=True):
    """Cilindro de `n` lados de `a` a `b` (tramo del brazo), con sus tapas."""
    d = [b[i] - a[i] for i in range(3)]
    L = math.sqrt(sum(c * c for c in d)) or 1e-9
    d = [c / L for c in d]
    e1, e2 = _base_ortogonal(d)
    ang = [2 * math.pi * k / n for k in range(n)]
    dirs = [tuple(math.cos(t) * e1[i] + math.sin(t) * e2[i] for i in range(3)) for t in ang]

    def pt(base, u):
        return tuple(base[i] + radio * u[i] for i in range(3))
    caras = []
    for k in range(n):
        u, w = dirs[k], dirs[(k + 1) % n]
        nrm = tuple(u[i] + w[i] for i in range(3))
        caras.append(([pt(a, u), pt(a, w), pt(b, w), pt(b, u)], nrm))
    if tapas:
        caras.append(([pt(a, u) for u in dirs], tuple(-c for c in d)))
        caras.append(([pt(b, u) for u in dirs], tuple(d)))
    return caras


def bloque(c, u, v, w, hu, hv, hw):
    """Caja orientada: centro `c`, ejes unitarios u, v, w y medias medidas hu, hv, hw."""
    def P(su, sv, sw):
        return tuple(c[k] + su * hu * u[k] + sv * hv * v[k] + sw * hw * w[k] for k in range(3))
    caras = []
    for eje_, (a, b2) in ((0, (1, 2)), (1, (0, 2)), (2, (0, 1))):
        for s_ in (1, -1):
            esq = []
            for sa, sb in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
                sg = [0, 0, 0]
                sg[eje_], sg[a], sg[b2] = s_, sa, sb
                esq.append(P(*sg))
            nrm = tuple(s_ * (u, v, w)[eje_][k] for k in range(3))
            caras.append((esq, nrm))
    return caras


def bota(c, d, eje, w, largo, ancho, alto0, alto1):
    """Cuerpo blanco de la carcasa que va del centro del motor `c` hacia atrás (−d) y se angosta: alto `alto0`
    junto al motor y `alto1` donde entra el tubo; `ancho` es la media medida a lo largo del eje de la junta."""
    fin = tuple(c[k] - d[k] * largo for k in range(3))

    def P(base, sa, sw, h):
        return tuple(base[k] + sa * ancho * eje[k] + sw * h * w[k] for k in range(3))
    cerca_ = [P(c, sa, sw, alto0) for sa, sw in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
    lejos = [P(fin, sa, sw, alto1) for sa, sw in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
    caras = [(cerca_, tuple(d)), (lejos, tuple(-x for x in d))]
    inclin = (alto0 - alto1) / max(largo, 1e-6)
    for k, (nx, nw) in enumerate(((0, 1), (-1, 0), (0, -1), (1, 0))):     # lado de cada arista
        j = (k + 1) % 4
        nrm = tuple(nx * eje[m] + nw * w[m] - abs(nw) * inclin * d[m] for m in range(3))
        caras.append(([cerca_[k], cerca_[j], lejos[j], lejos[k]], nrm))
    return caras


def tronco(c, r0, r1, z0, z1, n=6, giro=0.0):
    """Tronco de pirámide de `n` lados (eje vertical), de radio r0 abajo a r1 arriba."""
    ang = [giro + 2 * math.pi * k / n for k in range(n)]
    abajo = [(c[0] + r0 * math.cos(a), c[1] + r0 * math.sin(a), z0) for a in ang]
    arriba = [(c[0] + r1 * math.cos(a), c[1] + r1 * math.sin(a), z1) for a in ang]
    inclin = (r0 - r1) / max(z1 - z0, 1e-6)
    caras = []
    for k in range(n):
        a = giro + 2 * math.pi * (k + 0.5) / n
        caras.append(([abajo[k], abajo[(k + 1) % n], arriba[(k + 1) % n], arriba[k]],
                      (math.cos(a), math.sin(a), inclin)))
    caras.append((abajo, (0.0, 0.0, -1.0)))
    caras.append((arriba, (0.0, 0.0, 1.0)))
    return caras


# ---- Modelo visual, hecho con fotos del AMR (2026-12-02). La geometría de choques sigue en cobot.CUERPO.
# Chasis: marco de perfil de aluminio con 4 ruedas mecanum (discos negros con rodillos blancos).
# Adelante: caja de MDF con el LiDAR (negro), el paro de emergencia (rojo sobre amarillo), tres fusibles y un botón azul.
# Atrás: pedestal negro facetado bajo el brazo. Brazo: tubos de aluminio, motores en carcasas blancas
# con tapas negras, cable negro en espiral (no se dibuja) y pinza negra con la cámara encima.
TONOS_BRAZO = ("aluminio_brazo", "blanco", "negro_brazo", "cerca", "pinza")


# Rodillos de cada rueda, como en el AMR real: delantera izquierda y trasera derecha blancos;
# delantera derecha y trasera izquierda negros (mismo orden que cobot.RUEDAS).
RODILLOS = ("blanco", "negro", "negro", "blanco")


def rueda(xc, yc, rodillos="blanco", r=cobot.RADIO_RUEDA, ancho=0.07, n=16):
    """Rueda mecanum: disco negro con rodillos alrededor (caras alternadas, para que se vean los rodillos)."""
    caras = cilindro((xc, yc - ancho / 2, r), (xc, yc + ancho / 2, r), r, n)
    claro, oscuro = ("rodillo", "rodillo_sombra") if rodillos == "blanco" else ("rodillo_negro", "rueda")
    return [(v, nrm, (claro if k % 2 == 0 else oscuro) if k < n else "rueda")
            for k, (v, nrm) in enumerate(caras)]


def _eje_junta(q):
    """Dirección horizontal de los ejes de q2, q3 y q4 (perpendicular al plano del brazo)."""
    t1 = math.radians(q[0])
    return (-math.sin(t1), math.cos(t1), 0.0)


def _motor(c, eje, radio, largo, tono="blanco"):
    """Carcasa de motor: cilindro blanco con el eje de la junta; en las caras, el disco negro del motor."""
    a = tuple(c[i] - eje[i] * largo / 2 for i in range(3))
    b = tuple(c[i] + eje[i] * largo / 2 for i in range(3))
    caras = cilindro(a, b, radio, 12)
    return [(v, nrm, tono if k < 12 else "negro_brazo") for k, (v, nrm) in enumerate(caras)]


def _motor2(c, eje, radio, largo, hacia, frac_negro):
    """Carcasa del motor a lo largo del eje de la junta: blanca, con `frac_negro` del lado de la abrazadera
    (`hacia` = ±1) en negro; el disco del motor (tapa) negro del otro lado. Devuelve una o dos piezas."""
    a = tuple(c[k] - eje[k] * hacia * largo / 2 for k in range(3))     # lado blanco (disco del motor)
    b = tuple(c[k] + eje[k] * hacia * largo / 2 for k in range(3))     # lado de la abrazadera
    m = tuple(a[k] + (b[k] - a[k]) * (1 - frac_negro) for k in range(3))
    blanca = cilindro(a, m, radio, 12)
    piezas = [{"caras": [(v, n, "negro_brazo" if k == 12 else "blanco") for k, (v, n) in enumerate(blanca)]}]
    if frac_negro > 0:
        piezas.append({"caras": [(v, n, "negro_brazo") for v, n in cilindro(m, b, radio * 1.02, 12)]})
    return piezas


def escena(q, pinza_abierta=False, trozos=True):
    """Piezas del AMR y del brazo en `q` (o solo el AMR si q es None). Cada pieza es convexa:
    {"caras": [(vértices, normal, tono)]} o {"esfera": (centro, radio), "tono"}."""
    out = []

    def pieza(caras, tono):
        out.append({"caras": [(v, n, tono) for v, n in caras]})

    ch, sp, li, _ = cobot.CUERPO
    pieza(caja(*ch[1:]), "aluminio")             # chasis sólido (también donde se monta la base del brazo)
    pieza(caja(*sp[1:]), "mdf")                                            # caja de MDF al frente
    top = sp[6]
    # LiDAR negro (RPLidar) sobre su base, en la posición del URDF (ahí está el marco del escaneo)
    lx = cobot.LIDAR[0]
    pieza(caja(lx - 0.055, lx + 0.05, -0.045, 0.045, top, top + 0.018), "negro")
    pieza(cilindro((lx, 0.0, top + 0.018), (lx, 0.0, top + 0.06), 0.036, 12), "lidar")
    # borde izquierdo de la caja (fotos del 2026-12-02): paro de emergencia atrás, junto al brazo, y hacia el
    # frente, en fila, los tres fusibles y el botón azul iluminado
    ex, ey = 0.025, 0.12
    pieza(cilindro((ex, ey, top), (ex, ey, top + 0.006), 0.034, 12), "amarillo")
    pieza(cilindro((ex, ey, top + 0.006), (ex, ey, top + 0.032), 0.018, 12), "estop")
    for k in range(3):                                                    # fusibles
        fx = 0.078 + k * 0.03
        pieza(cilindro((fx, 0.14, top), (fx, 0.14, top + 0.018), 0.009, 8), "negro")
    pieza(cilindro((0.255, 0.14, top), (0.255, 0.14, top + 0.006), 0.008, 8), "boton_azul")
    bx, by, bz = cobot.BASE_EN_ROBOT
    # pedestal facetado, del tamaño de cobot.CUERPO["pedestal"] (si invadiera la caja de MDF, el orden fallaba)
    pieza(tronco((bx, by), 0.076, 0.058, ch[6], bz, n=6, giro=math.pi / 6), "negro")
    for (x, y), rod in zip(cobot.RUEDAS, RODILLOS):
        out.append({"caras": rueda(x, y, rod)})
    if q is None:
        return out
    pts = cobot.puntos_3d(q)
    cerca = cobot.tramos_cerca(q)
    eje = _eje_junta(q)               # eje de q2..q4; +eje va hacia el eje de q1 (d2 < 0)
    t1 = math.radians(q[0])
    rad = (math.cos(t1), math.sin(t1), 0.0)
    z_ = (0.0, 0.0, 1.0)

    def lado(p0, lam):
        """Punto `p0` corrido `lam` metros a lo largo del eje de las juntas."""
        return tuple(p0[k] + eje[k] * lam for k in range(3))

    # Fotos del 2026-12-02 (vista de arriba): los tubos NO van en un mismo plano. Cada tubo sale de la
    # abrazadera negra, a un lado de la carcasa del motor, y entra al bloque blanco bajo la carcasa siguiente;
    # por eso el brazo y el antebrazo van lado a lado. Se reparten los planos desde la pinza (λ = 0, el plano de
    # la cinemática del equipo) hacia adentro: así la pinza queda donde dice la cinemática y el hombro sobre q1.
    H = 0.042                                                       # de la cara de la carcasa al tubo que sale
    PLACA = 0.03                                                    # grosor de la placa hexagonal negra
    motores = ((0.058, 0.10), (0.050, 0.09), (0.044, 0.08))        # hombro, codo, muñeca: (radio, largo)
    plano = [0.0, 0.0, 0.0]                                         # λ del tubo que sale de cada junta
    centro = [0.0, 0.0, 0.0]                                        # λ del centro de cada carcasa
    centro[2] = plano[2] + 0.03 + motores[2][1] / 2     # muñeca (q4): separación de antes, la aprobada
    plano[1] = centro[2]
    centro[1] = plano[1] - H - motores[1][1] / 2
    plano[0] = centro[1]
    centro[0] = -cobot.D[1]                 # el hombro, sobre el eje de q1 (su abrazadera se ajusta a eso)

    # base: cuerpo blanco que gira sobre el pedestal y, de una pieza con él, el soporte vertical del hombro
    base = pts[0]
    hombro = lado(pts[1], centro[0])
    z_cuerpo = base[2] + 0.08
    pieza(bloque((base[0], base[1], (base[2] + z_cuerpo) / 2), eje, rad, z_, 0.07, 0.065,
                 (z_cuerpo - base[2]) / 2), "blanco")
    pieza(bloque((hombro[0], hombro[1], (z_cuerpo + hombro[2]) / 2), eje, rad, z_, 0.045, 0.055,
                 (hombro[2] - z_cuerpo) / 2), "blanco")

    radios = (0.022, 0.019, 0.016)

    def girar_plano(v, grados):
        """Gira `v` dentro del plano del brazo (radial, z)."""
        vr = v[0] * rad[0] + v[1] * rad[1]
        ca, sa = math.cos(math.radians(grados)), math.sin(math.radians(grados))
        r2, z2 = vr * ca - v[2] * sa, vr * sa + v[2] * ca
        return (r2 * rad[0], r2 * rad[1], z2)

    # El tubo no apunta al centro del motor siguiente: va desfasado por los ángulos fijos de la DH del equipo
    # (θ = signo·q + offset). El tubo de q2 queda 13.091° bajo la recta hombro-codo y el de q3, 14.639°
    # (180 − 165.361) del otro lado; por eso, en las fotos, el tubo entra abajo de la bota blanca y el motor queda
    # arriba (a2·sen 13.09° ≈ 9.5 cm). La pinza (offset de 180°) va alineada.
    desfase = (-cobot.THETA_OFF_DEG[1], 0.0, 0.0)   # q4 (muñeca) se dejó como la aprobó el usuario
    for i in range(3):
        a, b = lado(pts[i + 1], plano[i]), lado(pts[i + 2], plano[i])
        L = math.dist(a, b) or 1e-9
        d = girar_plano(tuple((b[k] - a[k]) / L for k in range(3)), desfase[i])   # dirección del tubo
        w = (d[1] * eje[2] - d[2] * eje[1], d[2] * eje[0] - d[0] * eje[2], d[0] * eje[1] - d[1] * eje[0])
        r_m, largo_m = motores[i]
        hacia = 1.0 if plano[i] > centro[i] else -1.0
        # salida (fotos): placa negra hexagonal en la cara del motor y funda negra cuadrada que sujeta el tubo
        if i < 2:
            cara = lado(pts[i + 1], centro[i] + hacia * largo_m / 2)
            pieza(cilindro(cara, tuple(cara[k] + eje[k] * hacia * PLACA for k in range(3)), r_m * 0.9, 6),
                  "negro_brazo")
            sale = min(0.10, L * 0.35)
            pieza(bloque(tuple(a[k] + d[k] * sale / 2 for k in range(3)), d, eje, w, sale / 2, 0.024, 0.024),
                  "negro_brazo")
        else:                                       # muñeca (q4): abrazadera hexagonal hacia la pinza, como antes
            sale = min(0.11, L * 0.4)
            pieza(cilindro(a, tuple(a[k] + d[k] * sale for k in range(3)), r_m * 0.72, 6), "negro_brazo")
        largo_tubo = L * math.cos(math.radians(desfase[i]))
        punta = tuple(a[k] + d[k] * largo_tubo for k in range(3))   # bajo el motor siguiente
        if i == 1:                                  # muñeca (q4): bloque blanco bajo la carcasa, como antes
            entra = min(0.09, L * 0.3)
            pieza(bloque(tuple(b[k] - d[k] * entra / 2 for k in range(3)), d, eje, w, entra / 2, 0.034, 0.034),
                  "blanco")
            fin = tuple(b[k] - d[k] * entra for k in range(3))
        elif i == 0:
            # entrada: «bota» blanca de la carcasa siguiente, que baja del motor hasta donde entra el tubo
            r_s, largo_s = motores[i + 1]
            c_sig = lado(pts[i + 2], centro[i + 1])
            hacia_motor = tuple(c_sig[k] - punta[k] for k in range(3))
            h = math.sqrt(sum(x * x for x in hacia_motor)) or 1e-9
            u = tuple(x / h for x in hacia_motor)
            wu = (u[1] * eje[2] - u[2] * eje[1], u[2] * eje[0] - u[0] * eje[2], u[0] * eje[1] - u[1] * eje[0])
            # un poco más angosta que el motor: caras coincidentes empatan en el z-buffer
            out.append({"caras": [(v, n, "blanco") for v, n in
                                  bota(c_sig, u, eje, wu, h + 0.035, largo_s / 2 * 0.97, r_s * 0.95, 0.045)]})
            fin = punta
        else:
            fin = tuple(b[k] - d[k] * 0.07 for k in range(3))      # cuerpo de la pinza
        ini = tuple(a[k] + d[k] * sale for k in range(3))
        tono = "cerca" if i in cerca else "aluminio_brazo"
        Lt = math.dist(ini, fin)
        n = max(1, round(Lt / 0.12)) if trozos else 1               # trozos: solo para el orden del pintor
        for k in range(n):
            pa = tuple(ini[m] + (fin[m] - ini[m]) * k / n for m in range(3))
            pb = tuple(ini[m] + (fin[m] - ini[m]) * (k + 1) / n for m in range(3))
            pieza(cilindro(pa, pb, radios[i], 10, tapas=(k == 0 or k == n - 1)), tono)
    for i, (r, largo) in enumerate(motores):
        hacia = 1.0 if plano[i] > centro[i] else -1.0               # lado de la abrazadera
        # el hombro tiene la mitad del lado de la abrazadera en negro (rotor), como en la foto
        out += _motor2(lado(pts[i + 1], centro[i]), eje, r, largo, hacia, 0.4 if i == 0 else 0.0)
    for dedo in pinza(q, pinza_abierta):
        pieza(dedo, "pinza")
    return out


def pinza(q, abierta):
    """Pinza negra: cuerpo, cámara encima y dos dedos (cada uno, una pieza convexa)."""
    pts = cobot.puntos_3d(q)
    a, b = pts[3], pts[4]
    d = [b[i] - a[i] for i in range(3)]
    L = math.sqrt(sum(c * c for c in d)) or 1e-9
    d = [c / L for c in d]
    arriba = (0.0, 0.0, 1.0)
    cuerpo_a = tuple(b[i] - 0.07 * d[i] for i in range(3))
    piezas = [cilindro(cuerpo_a, b, 0.03, 4)]                                     # cuerpo de la pinza
    cam = tuple(cuerpo_a[i] + 0.034 * arriba[i] for i in range(3))     # apoyada sobre el cuerpo
    piezas.append(cilindro(cam, tuple(cam[i] + 0.035 * d[i] for i in range(3)), 0.016, 6))   # cámara
    sep = 0.035 if abierta else 0.014
    for s_ in (1, -1):
        base = (b[0], b[1], b[2] + s_ * sep)
        punta = tuple(base[i] + 0.06 * d[i] for i in range(3))
        piezas.append(cilindro(base, punta, 0.011, 4))
    return piezas


def _caja_de(pieza):
    """(mínimos, máximos) de la pieza en x, y, z."""
    if "esfera" in pieza:
        c, r = pieza["esfera"]
        return tuple(v - r for v in c), tuple(v + r for v in c)
    vs = [v for verts, *_ in pieza["caras"] for v in verts]
    return tuple(min(v[i] for v in vs) for i in range(3)), tuple(max(v[i] for v in vs) for i in range(3))


def delante(a, b, ojo, eps=1e-6):
    """True si la pieza `a` tapa (o puede tapar) a `b`, False si es al revés, None si no se sabe.
    Si sus cajas se separan en algún eje, el plano entre ambas deja a una del lado del ojo: esa va
    delante (exacto para piezas convexas). Si se tocan o se cruzan, no se sabe."""
    (amin, amax), (bmin, bmax) = a, b
    for k in range(3):
        if amax[k] <= bmin[k] + eps:            # a del lado bajo, b del lado alto
            return ojo[k] < (amax[k] + bmin[k]) / 2
        if bmax[k] <= amin[k] + eps:
            return ojo[k] > (bmax[k] + amin[k]) / 2
    return None


def _envolvente(puntos):
    """Envolvente convexa 2D (cadena monótona), en sentido antihorario."""
    pts = sorted(set(puntos))
    if len(pts) <= 2:
        return pts

    def giro(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    abajo, arriba = [], []
    for q in pts:
        while len(abajo) >= 2 and giro(abajo[-2], abajo[-1], q) <= 0:
            abajo.pop()
        abajo.append(q)
    for q in reversed(pts):
        while len(arriba) >= 2 and giro(arriba[-2], arriba[-1], q) <= 0:
            arriba.pop()
        arriba.append(q)
    return abajo[:-1] + arriba[:-1]


def _silueta(pieza, p):
    """Polígono convexo que la pieza ocupa en pantalla."""
    if "esfera" in pieza:
        c, r = pieza["esfera"]
        sx, sy, _ = p(*c)
        k = abs(p(c[0], c[1], c[2] + r)[1] - sy) + 1
        return [(sx + k * math.cos(t * math.pi / 4), sy + k * math.sin(t * math.pi / 4)) for t in range(8)]
    return _envolvente([tuple(round(v, 2) for v in p(*x)[:2]) for verts, *_ in pieza["caras"] for x in verts])


def _se_tocan(a, b):
    """True si dos polígonos convexos se superponen en pantalla (ejes separadores)."""
    for poly in (a, b):
        n = len(poly)
        for k in range(n):
            (x0, y0), (x1, y1) = poly[k], poly[(k + 1) % n]
            nx, ny = y1 - y0, x0 - x1
            pa = [nx * x + ny * y for x, y in a]
            pb = [nx * x + ny * y for x, y in b]
            if max(pa) <= min(pb) + 1e-6 or max(pb) <= min(pa) + 1e-6:
                return False
    return True


def _plano_separador(a, b, ojo, eps=1e-6):
    """Busca entre los planos de las caras de `a` uno que deje a toda `b` afuera. Si lo hay, True si el ojo
    queda del lado de `a` (a va delante), False si del lado de `b`. Exacto para piezas convexas que no se
    cruzan, aunque sus cajas se traslapen (p. ej. el pedestal junto a la caja de MDF)."""
    vb = [v for verts, *_ in b["caras"] for v in verts]
    for verts, nrm, *_ in a["caras"]:
        p0 = verts[0]
        if all((v[0] - p0[0]) * nrm[0] + (v[1] - p0[1]) * nrm[1] + (v[2] - p0[2]) * nrm[2] >= -eps for v in vb):
            return (ojo[0] - p0[0]) * nrm[0] + (ojo[1] - p0[1]) * nrm[1] + (ojo[2] - p0[2]) * nrm[2] <= 0
    return None


def orden_piezas(piezas, ojo, p=None):
    """Índices de las piezas de la más lejana a la más cercana (orden del pintor).
    Solo se comparan piezas que se superponen en pantalla (con `p`): comparar piezas que no se tocan
    formaba ciclos (rueda trasera < rueda delantera < chasis < rueda trasera) y el chasis tapaba una
    rueda. Usa los planos separadores; la distancia al ojo solo decide lo que no se sabe."""
    n = len(piezas)
    cajas = [_caja_de(pz) for pz in piezas]
    sil = [_silueta(pz, p) for pz in piezas] if p is not None else None
    rects = [(min(x for x, _ in q), min(y for _, y in q), max(x for x, _ in q), max(y for _, y in q))
             for q in sil] if sil is not None else None
    dist = []
    for mn, mx in cajas:
        c = [(mn[i] + mx[i]) / 2 for i in range(3)]
        dist.append(math.sqrt(sum((c[i] - ojo[i]) ** 2 for i in range(3))))
    antes = [set() for _ in range(n)]          # antes[j]: piezas que hay que pintar antes que j
    for i in range(n):
        for j in range(i + 1, n):
            if rects is not None:
                a, b = rects[i], rects[j]
                if a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1] or not _se_tocan(sil[i], sil[j]):
                    continue                        # no se tocan en pantalla: no importa el orden
            d = delante(cajas[i], cajas[j], ojo)
            if d is None and "caras" in piezas[i] and "caras" in piezas[j]:
                d = _plano_separador(piezas[i], piezas[j], ojo)
                if d is None:
                    e = _plano_separador(piezas[j], piezas[i], ojo)
                    d = None if e is None else not e
            if d is True:
                antes[i].add(j)
            elif d is False:
                antes[j].add(i)
    pendientes, orden = set(range(n)), []
    while pendientes:
        libres = [i for i in pendientes if not (antes[i] & pendientes)]
        # sin libres = ciclo (no pasa con piezas separadas): se rompe con la más lejana
        i = max(libres or pendientes, key=lambda k: dist[k])
        orden.append(i)
        pendientes.remove(i)
    return orden


def proyectar(piezas, p, cam, luz=(-0.4, 0.3, 0.85)):
    """Lista para dibujar, de lejos a cerca, **por pieza** (`orden_piezas`). Cada pieza es convexa, así que sus
    caras visibles no se tapan entre sí; ordenar cara por cara, o las piezas por la distancia a su centro,
    dejaba ver aristas de abajo o tapaba ruedas con el chasis al girar:
    ("poly", [(sx, sy)], tono, brillo) o ("esfera", (sx, sy), radio_px, tono)."""
    ojo = cam.ojo()
    derecha = cam._ejes()[1]
    n_l = math.sqrt(sum(c * c for c in luz))
    luz = tuple(c / n_l for c in luz)
    out = []
    for pz in [piezas[i] for i in orden_piezas(piezas, ojo, p)]:
        items = []
        if "esfera" in pz:
            centro, r = pz["esfera"]
            sx, sy, _ = p(*centro)
            bx, _, _ = p(*(centro[i] + r * derecha[i] for i in range(3)))
            items.append(("esfera", (sx, sy), max(2.0, abs(bx - sx)), pz["tono"]))
        else:
            caras = []
            for verts, nrm, tono in pz["caras"]:
                fc = [sum(v[i] for v in verts) / len(verts) for i in range(3)]
                if sum((fc[i] - ojo[i]) * nrm[i] for i in range(3)) >= 0:
                    continue                          # de espaldas a la cámara
                pr = [p(*v) for v in verts]
                n = math.sqrt(sum(x * x for x in nrm)) or 1.0
                brillo = 0.45 + 0.55 * max(0.0, sum(nrm[i] / n * luz[i] for i in range(3)))
                caras.append((sum(z for _, _, z in pr) / len(pr),
                              ("poly", [(sx, sy) for sx, sy, _ in pr], tono, brillo)))
            caras.sort(key=lambda f: -f[0])
            items = [it for _, it in caras]
        out += items
    return out


# ---------------------------------------------------------------- z-buffer (rev. 2026-12-02)
def rasterizar(piezas, p, cam, x0, y0, ancho, alto, color_de, luz=(-0.4, 0.3, 0.85), res=1.0):
    """Dibuja la escena con **profundidad por píxel** (z-buffer) y devuelve una imagen RGB (alto × ancho × 3,
    uint8) del área cuya esquina en pantalla es (x0, y0); el fondo queda en (0, 0, 0).

    A diferencia del orden del pintor, aquí ninguna cara puede quedar encima de otra que está más cerca, ni
    siquiera donde las piezas se cruzan (el tubo que entra en la carcasa del motor). Necesita numpy.
    `color_de(tono, brillo)` → (r, g, b); nunca debe dar (0, 0, 0), que es el fondo. Con `res` < 1 dibuja a
    menor resolución (la imagen mide ancho·res × alto·res; la UI la escala y así suaviza los bordes)."""
    import numpy as np
    ancho, alto = max(1, int(ancho * res)), max(1, int(alto * res))
    zbuf = np.zeros((alto, ancho), np.float32)          # 1/z del punto más cercano; 0 = vacío
    img = np.zeros((alto, ancho, 3), np.uint8)
    ojo = cam.ojo()
    n_l = math.sqrt(sum(c * c for c in luz))
    luz = tuple(c / n_l for c in luz)
    for pz in piezas:
        for verts, nrm, *resto in pz.get("caras", ()):
            tono = resto[0] if resto else pz.get("tono")
            fc = [sum(v[i] for v in verts) / len(verts) for i in range(3)]
            if sum((fc[i] - ojo[i]) * nrm[i] for i in range(3)) >= 0:
                continue                                  # de espaldas a la cámara
            n = math.sqrt(sum(x * x for x in nrm)) or 1.0
            brillo = 0.45 + 0.55 * max(0.0, sum(nrm[i] / n * luz[i] for i in range(3)))
            col = np.array(color_de(tono, brillo), np.uint8)
            pr = [p(*v) for v in verts]
            _poligono([((sx - x0) * res, (sy - y0) * res, 1.0 / z) for sx, sy, z in pr], col, zbuf, img, np)
    return img


def _poligono(pts, col, zbuf, img, np):
    """Rasteriza un polígono convexo plano en una sola pasada: dentro = todas las aristas del mismo lado;
    1/z sale del plano de la cara (es lineal en pantalla)."""
    alto, ancho = zbuf.shape
    xs = [q[0] for q in pts]
    ys = [q[1] for q in pts]
    xmin, xmax = max(int(math.floor(min(xs))), 0), min(int(math.ceil(max(xs))), ancho - 1)
    ymin, ymax = max(int(math.floor(min(ys))), 0), min(int(math.ceil(max(ys))), alto - 1)
    if xmin > xmax or ymin > ymax:
        return
    # plano 1/z = A·x + B·y + C con tres vértices no alineados
    a, b, c = pts[0], pts[1], pts[2]
    det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    k = 3
    while abs(det) < 1e-9 and k < len(pts):
        c = pts[k]
        det = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        k += 1
    if abs(det) < 1e-9:
        return
    A = ((b[2] - a[2]) * (c[1] - a[1]) - (c[2] - a[2]) * (b[1] - a[1])) / det
    B = ((c[2] - a[2]) * (b[0] - a[0]) - (b[2] - a[2]) * (c[0] - a[0])) / det
    C = a[2] - A * a[0] - B * a[1]
    X = np.arange(xmin, xmax + 1, dtype=np.float32)[None, :] + 0.5
    Y = np.arange(ymin, ymax + 1, dtype=np.float32)[:, None] + 0.5
    signo = 1.0 if det > 0 else -1.0
    dentro = None
    n = len(pts)
    for i in range(n):
        (x0, y0), (x1, y1) = pts[i][:2], pts[(i + 1) % n][:2]
        e = ((x1 - x0) * (Y - y0) - (y1 - y0) * (X - x0)) * signo >= -1e-3
        dentro = e if dentro is None else dentro & e
    inv_z = A * X + B * Y + C
    zona = zbuf[ymin:ymax + 1, xmin:xmax + 1]
    mas_cerca = dentro & (inv_z > zona)
    if not mas_cerca.any():
        return
    zona[mas_cerca] = inv_z[mas_cerca]
    img[ymin:ymax + 1, xmin:xmax + 1][mas_cerca] = col
