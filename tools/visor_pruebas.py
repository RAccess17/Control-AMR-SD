"""Visor de pruebas del mando en la pantalla de la Steam Deck (Fase 1).

Guía las pruebas en pantalla, muestra el estado del mando en vivo y deja un registro JSON en stdout.
Pensado para lanzarse por SSH; abre una ventana a pantalla completa en la sesión de escritorio.

Cuidado del OLED (la Deck es el modelo Galileo):
- fondo negro puro (píxeles apagados) y texto gris, nunca blanco;
- todo el contenido se desplaza unos píxeles con el tiempo (sin elementos fijos);
- se cierra solo al terminar o al vencer el tiempo máximo; al cerrarse, la pantalla
  vuelve a su ahorro de energía normal (SDL solo lo inhibe mientras la ventana existe).

Salir: tocar "Salir" en la pantalla táctil, o mantener View + Menu 2 s.
No publica nada ni se conecta a la NUC.

Uso por SSH:
  XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 SDL_VIDEODRIVER=wayland \\
    ~/deck-teleop-venv/bin/python visor_pruebas.py [tiempo_max_s] [--solo-giro | --inclinacion]

--inclinacion: medición estática del volante con el acelerómetro (centro, izquierda, derecha;
3 s quieta en cada posición). Inclinación lateral = atan2(ax, √(ay² + az²)); + = izquierda.

Signo del giroscopio: se integra la velocidad angular desde que empieza el movimiento hasta
que la Deck queda quieta, y se reporta el ángulo neto (grados). Por eso se pide girar y
**mantener** la posición, no regresar al centro.
"""
import ctypes
import json
import math
import os
import statistics
import sys
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402
from pygame._sdl2 import controller  # noqa: E402

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
TIEMPO_MAX = float(ARGS[0]) if ARGS else 300.0
SOLO_GIRO = "--solo-giro" in sys.argv
SOLO_INCLINACION = "--inclinacion" in sys.argv
NEGRO = (0, 0, 0)
GRIS = (150, 150, 150)
GRIS_OSC = (70, 70, 70)
VERDE = (60, 150, 80)
AMBAR = (170, 130, 40)
T0 = time.monotonic()


def log(**kw):
    kw["t"] = round(time.monotonic() - T0, 2)
    print(json.dumps(kw, ensure_ascii=False), flush=True)


# ---------- mando e IMU ----------
pygame.init()
controller.init()
if pygame.joystick.get_count() == 0 or not controller.is_controller(0):
    log(error="sin GameController")
    sys.exit(1)
pad = controller.Controller(0)

sdl = None
for linea in open("/proc/self/maps"):
    if "libSDL2-2" in linea:
        sdl = ctypes.CDLL(linea.split()[-1])
        break
gc = None
if sdl:
    sdl.SDL_GameControllerOpen.restype = ctypes.c_void_p
    sdl.SDL_GameControllerOpen.argtypes = [ctypes.c_int]
    sdl.SDL_GameControllerSetSensorEnabled.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    sdl.SDL_GameControllerGetSensorData.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                                   ctypes.POINTER(ctypes.c_float), ctypes.c_int]
    gc = sdl.SDL_GameControllerOpen(0)
    for tipo in (1, 2):  # SDL_SENSOR_ACCEL, SDL_SENSOR_GYRO
        sdl.SDL_GameControllerSetSensorEnabled(gc, tipo, 1)
_buf = (ctypes.c_float * 3)()


def leer_sensor(tipo):
    if gc and sdl.SDL_GameControllerGetSensorData(gc, tipo, _buf, 3) == 0:
        return list(_buf)
    return [0.0, 0.0, 0.0]


def eje(a):
    return pad.get_axis(a) / 32767.0


B = {"A": pygame.CONTROLLER_BUTTON_A, "B": pygame.CONTROLLER_BUTTON_B,
     "X": pygame.CONTROLLER_BUTTON_X, "Y": pygame.CONTROLLER_BUTTON_Y,
     "LB": pygame.CONTROLLER_BUTTON_LEFTSHOULDER, "RB": pygame.CONTROLLER_BUTTON_RIGHTSHOULDER,
     "View": pygame.CONTROLLER_BUTTON_BACK, "Menu": pygame.CONTROLLER_BUTTON_START}

# ---------- ventana ----------
pantalla = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
pygame.display.set_caption("Visor de pruebas - deck-teleop")
pygame.mouse.set_visible(False)
W, H = pantalla.get_size()
f_titulo = pygame.font.Font(None, 56)
f_texto = pygame.font.Font(None, 38)
f_chico = pygame.font.Font(None, 28)
reloj = pygame.time.Clock()


def desplazamiento():
    """Corrimiento lento (±10 px) para que ningún píxel quede fijo."""
    t = time.monotonic() - T0
    return int(10 * math.sin(t / 23.0)), int(8 * math.sin(t / 31.0))


def texto(fuente, s, color, x, y, ox, oy):
    pantalla.blit(fuente.render(s, True, color), (x + ox, y + oy))


boton_salir = pygame.Rect(W - 150, 15, 130, 55)

# ---------- pasos guiados ----------
class Paso:
    def __init__(self, titulo, instruccion):
        self.titulo, self.instruccion, self.hecho, self.res = titulo, instruccion, False, None


pasos = [
    Paso("Botones", "Presiona A, B, X, Y, LB, RB, View y Menu (en cualquier orden)"),
    Paso("Sticks", "Stick izq. arriba y a la derecha; stick der. a la derecha"),
    Paso("Volante a la IZQUIERDA", "Desde el centro, gira como volante a la izquierda y MANTÉN"),
    Paso("Volante a la DERECHA", "Vuelve al centro y quieto; luego gira a la derecha y MANTÉN"),
    Paso("Cabeceo hacia ti", "Vuelve al centro y quieto; inclina la parte de arriba hacia ti y MANTÉN"),
    Paso("Reposo", "Deja la Deck quieta sobre la mesa (se miden 5 s de ruido)"),
    Paso("Inclinación: CENTRO", "Sostén la Deck como para jugar, derecha, y quédate quieto 3 s"),
    Paso("Inclinación: IZQUIERDA", "Inclínala como volante a la IZQUIERDA (~30°) y quédate quieto 3 s"),
    Paso("Inclinación: DERECHA", "Ahora inclínala como volante a la DERECHA (~30°) y quieto 3 s"),
]
incl_muestras = []
incl_base = None


def angulo_xz(a):
    """Inclinación lateral (volante) en grados: + = izquierda. No depende del cabeceo."""
    return math.degrees(math.atan2(a[0], math.hypot(a[1], a[2])))
vistos = set()
sticks = set()
calma_desde = None
reposo_muestras = []
imu_activa = False
salir_desde = None
indice = 6 if SOLO_INCLINACION else 2 if SOLO_GIRO else 0
fin_desde = None
angulo = 0.0          # grados integrados en el paso de giro actual
girando = False
listo_para_girar = False
t_prev = time.monotonic()

log(info="visor iniciado", pantalla=[W, H], driver=pygame.display.get_driver())

ejecutando = True
while ejecutando:
    ahora = time.monotonic()
    for ev in pygame.event.get():
        if ev.type == pygame.QUIT:
            ejecutando = False
        elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
            ejecutando = False
        elif ev.type == pygame.MOUSEBUTTONDOWN and boton_salir.collidepoint(ev.pos):
            ejecutando = False
        elif ev.type == pygame.FINGERDOWN and boton_salir.collidepoint((ev.x * W, ev.y * H)):
            ejecutando = False
    if ahora - T0 > TIEMPO_MAX:
        log(info="tiempo máximo alcanzado")
        ejecutando = False

    # salida con View + Menu sostenidos
    if pad.get_button(B["View"]) and pad.get_button(B["Menu"]):
        salir_desde = salir_desde or ahora
        if ahora - salir_desde > 2.0:
            ejecutando = False
    else:
        salir_desde = None

    dt, t_prev = ahora - t_prev, ahora
    gyro = leer_sensor(2)
    accel = leer_sensor(1)
    if any(abs(a) > 0.01 for a in accel):
        imu_activa = True
    lx, ly, rx, ry = (eje(pygame.CONTROLLER_AXIS_LEFTX), eje(pygame.CONTROLLER_AXIS_LEFTY),
                      eje(pygame.CONTROLLER_AXIS_RIGHTX), eje(pygame.CONTROLLER_AXIS_RIGHTY))
    lt, rt = eje(pygame.CONTROLLER_AXIS_TRIGGERLEFT), eje(pygame.CONTROLLER_AXIS_TRIGGERRIGHT)

    # ----- lógica del paso actual -----
    if indice < len(pasos):
        p = pasos[indice]
        g_norm = math.sqrt(sum(g * g for g in gyro))
        if indice == 0:
            for n, b in B.items():
                if pad.get_button(b) and n not in vistos:
                    vistos.add(n)
                    log(paso="botones", boton=n)
            if len(vistos) == len(B):
                p.hecho, p.res = True, sorted(vistos)
        elif indice == 1:
            for nombre, cond in (("izq_arriba", ly < -0.6), ("izq_derecha", lx > 0.6),
                                 ("der_derecha", rx > 0.6)):
                if cond and nombre not in sticks:
                    sticks.add(nombre)
                    log(paso="sticks", stick=nombre, lx=round(lx, 2), ly=round(ly, 2), rx=round(rx, 2))
            if len(sticks) == 3:
                p.hecho, p.res = True, sorted(sticks)
        elif indice in (2, 3, 4):
            if not imu_activa:
                if ahora - T0 > 2.0:  # dar tiempo a que lleguen los primeros datos de la IMU
                    p.hecho, p.res = True, "omitido: IMU en cero (¿Steam abierto?)"
            else:
                k = 0 if indice == 4 else 1  # cabeceo = eje X; volante = eje Y
                quieto = g_norm < 0.3
                calma_desde = (calma_desde or ahora) if quieto else None
                calmo = calma_desde is not None and ahora - calma_desde > 0.8
                if not listo_para_girar:
                    # el paso arranca con la Deck quieta, así no cuenta el regreso del paso anterior
                    if calmo:
                        listo_para_girar, angulo = True, 0.0
                else:
                    if not girando and abs(gyro[k]) > 0.8:
                        girando = True
                    if girando:
                        angulo += math.degrees(gyro[k] * dt)
                        if calmo and abs(angulo) > 15:
                            p.res = {"eje": "xyz"[k], "signo": 1 if angulo > 0 else -1,
                                     "angulo_grados": round(angulo, 1)}
                            log(paso=p.titulo, **p.res)
                            p.hecho = True
                            girando = listo_para_girar = False
                            calma_desde = None
                        elif calmo:  # se movió poco: reiniciar
                            girando, angulo = False, 0.0
        elif indice in (6, 7, 8):
            if not imu_activa:
                if ahora - T0 > 2.0:  # dar tiempo a que lleguen los primeros datos de la IMU
                    p.hecho, p.res = True, "omitido: IMU en cero (¿Steam abierto?)"
            elif g_norm < 0.3:
                incl_muestras.append(accel)
                if len(incl_muestras) >= 180:  # ≈ 3 s a 60 fps
                    media = [statistics.fmean(c) for c in zip(*incl_muestras)]
                    p.res = {"accel_media": [round(v, 2) for v in media],
                             "angulo_xz": round(angulo_xz(media), 1)}
                    if indice == 6:
                        incl_base = media
                    else:
                        d = angulo_xz(media) - angulo_xz(incl_base)
                        d = (d + 180) % 360 - 180
                        p.res |= {"delta_grados": round(d, 1), "signo": 1 if d > 0 else -1,
                                  "delta_ax": round(media[0] - incl_base[0], 2)}
                    log(paso=p.titulo, **p.res)
                    p.hecho = True
                    incl_muestras = []
            else:
                incl_muestras = []
        elif indice == 5:
            if not imu_activa:
                if ahora - T0 > 2.0:  # dar tiempo a que lleguen los primeros datos de la IMU
                    p.hecho, p.res = True, "omitido: IMU en cero (¿Steam abierto?)"
            elif g_norm < 0.2:
                reposo_muestras.append((gyro, accel))
                if len(reposo_muestras) >= 300:  # ≈ 5 s a 60 fps
                    gs = list(zip(*[m[0] for m in reposo_muestras]))
                    acs = list(zip(*[m[1] for m in reposo_muestras]))
                    p.res = {"gyro_media": [round(statistics.fmean(a), 4) for a in gs],
                             "gyro_desv": [round(statistics.pstdev(a), 4) for a in gs],
                             "accel_media": [round(statistics.fmean(a), 2) for a in acs]}
                    log(paso="reposo", **p.res)
                    p.hecho = True
            else:
                reposo_muestras.clear()
        if p.hecho:
            indice += 1
            if indice == len(pasos):
                fin_desde = ahora
                log(resumen={q.titulo: q.res for q in pasos})
    elif ahora - fin_desde > 8.0:
        ejecutando = False

    # ----- dibujo -----
    ox, oy = desplazamiento()
    pantalla.fill(NEGRO)
    pygame.draw.rect(pantalla, GRIS_OSC, boton_salir, 2, border_radius=10)
    texto(f_texto, "Salir", GRIS, boton_salir.x + 30, boton_salir.y + 13, 0, 0)

    if indice < len(pasos):
        texto(f_chico, f"Paso {indice + 1} de {len(pasos)}", GRIS_OSC, 60, 40, ox, oy)
        texto(f_titulo, pasos[indice].titulo, GRIS, 60, 75, ox, oy)
        texto(f_texto, pasos[indice].instruccion, GRIS, 60, 135, ox, oy)
        if indice == 0:
            for i, n in enumerate(B):
                c = VERDE if n in vistos else GRIS_OSC
                r = pygame.Rect(60 + i * 140 + ox, 190 + oy, 120, 60)
                pygame.draw.rect(pantalla, c, r, 0 if n in vistos else 2, border_radius=10)
                texto(f_texto, n, NEGRO if n in vistos else GRIS, r.x + 20, r.y + 15, 0, 0)
        if indice in (6, 7, 8) and imu_activa:
            avance = len(incl_muestras) / 180
            pygame.draw.rect(pantalla, GRIS_OSC, (60 + ox, 200 + oy, 400, 24), 2)
            pygame.draw.rect(pantalla, VERDE, (62 + ox, 202 + oy, int(396 * avance), 20))
            if incl_base is not None:
                d = (angulo_xz(accel) - angulo_xz(incl_base) + 180) % 360 - 180
                texto(f_texto, f"inclinación respecto al centro: {d:+.0f}°", GRIS, 500, 197, ox, oy)
        if indice in (2, 3, 4) and imu_activa:
            estado = ("gira y mantén" if listo_para_girar else "espera quieto...")
            texto(f_texto, f"{estado}   ángulo: {angulo:+.0f}°", GRIS, 60, 200, ox, oy)
        if indice in (2, 3, 4, 5) and not imu_activa:
            texto(f_texto, "Giroscopio en cero: cierra Steam para esta parte", AMBAR, 60, 200, ox, oy)
    else:
        texto(f_titulo, "Pruebas terminadas", VERDE, 60, 75, ox, oy)
        texto(f_texto, "El visor se cierra solo en unos segundos", GRIS, 60, 135, ox, oy)

    # sticks
    for cx, (x, y), etq in ((260, (lx, ly), "Stick izq."), (620, (rx, ry), "Stick der.")):
        pygame.draw.circle(pantalla, GRIS_OSC, (cx + ox, 470 + oy), 110, 2)
        pygame.draw.circle(pantalla, GRIS, (int(cx + x * 100) + ox, int(470 + y * 100) + oy), 14)
        texto(f_chico, etq, GRIS_OSC, cx - 45, 595, ox, oy)
    # gatillos
    for i, (v, etq) in enumerate(((lt, "LT"), (rt, "RT"))):
        x0 = 820 + i * 70
        pygame.draw.rect(pantalla, GRIS_OSC, (x0 + ox, 360 + oy, 40, 220), 2)
        alto = int(max(0.0, v) * 216)
        pygame.draw.rect(pantalla, GRIS, (x0 + 2 + ox, 578 - alto + oy, 36, alto))
        texto(f_chico, etq, GRIS_OSC, x0 + 5, 595, ox, oy)
    # giroscopio
    texto(f_chico, "Giroscopio (rad/s)" if imu_activa else "Giroscopio: sin datos",
          GRIS_OSC, 980, 340, ox, oy)
    for i, (v, etq) in enumerate(zip(gyro, "XYZ")):
        y0 = 385 + i * 70
        pygame.draw.rect(pantalla, GRIS_OSC, (1000 + ox, y0 + oy, 220, 30), 2)
        ancho = int(max(-1.0, min(1.0, v / 6.0)) * 108)
        x0 = 1110 + min(0, ancho)
        pygame.draw.rect(pantalla, GRIS, (x0 + ox, y0 + 2 + oy, abs(ancho), 26))
        texto(f_chico, etq, GRIS_OSC, 975, y0 + 4, ox, oy)
    texto(f_chico, "Salir: tocar «Salir» o mantener View + Menu 2 s", GRIS_OSC, 60, H - 60, ox, oy)

    pygame.display.flip()
    reloj.tick(60)

log(fin=True, pasos_completos=sum(p.hecho for p in pasos))
pygame.quit()
