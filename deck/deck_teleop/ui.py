"""Pantalla de la teleop en la Deck, con cuidado del OLED (modelo Galileo).

Reglas: fondo negro puro, texto gris (nunca blanco), contenido que se desplaza unos píxeles
con el tiempo. La app no oscurece la pantalla por su cuenta: la duerme el ahorro de energía del
sistema. Solo se impide mientras el mando se usó hace menos de `keep_awake_s` (el mando no cuenta
como actividad para el sistema).
"""
import importlib.util
import math
import threading
import time

import pygame

# z-buffer del gemelo 3D (ADR-0010 rev.); sin numpy se usa el orden del pintor
HAY_NUMPY = importlib.util.find_spec("numpy") is not None
RES_ZBUFFER = 1.5        # supermuestreo: el z-buffer se calcula a 1.5× y se reduce (menos aliasing)

NEGRO = (0, 0, 0)
GRIS = (150, 150, 150)
GRIS_OSC = (70, 70, 70)
VERDE = (60, 150, 80)
AMBAR = (170, 130, 40)
AZUL = (70, 110, 170)       # vector medido (distinto de los puntos grises del LiDAR)
GRIS_PARED = (120, 120, 120)  # paredes detectadas (sus puntos ya no se dibujan)
ROJO = (170, 60, 50)

# Tutorial del botón (i): (título, [líneas]). Texto corto: se lee en la Deck a un brazo de distancia.
TUTORIAL = [
    ("Controles", [
        "Start: armar la sesión (y el gate del robot)",
        "LB (mantener): permite moverse; al soltarlo el robot se detiene",
        "Stick izquierdo: adelante / atrás / lateral",
        "Stick derecho: girar",
        "B: PARO y congela el brazo. Start libera la base (no el brazo)",
        "Salir: tocar «Salir» o mantener View + X 2 s",
    ]),
    ("La pantalla", [
        "Y cambia de vista: General > AMR y navegación > Cobot",
        "General: un poco de todo · AMR: mapa, radar y modo",
        "Cobot: gemelo virtual del brazo, su estado y la cámara",
        "Radar: LiDAR (frente arriba). Paredes en líneas; ámbar < 0.5 m",
        "Flecha verde = ordenado · flecha azul = medido · arco = giro",
        "Arriba: estado, batería del AMR y de la Deck",
    ]),
    ("Mapa y destinos (Nav2)", [
        "En la vista AMR (Y una vez) el mapa va en grande",
        "Toca el mapa para elegir destino; arrastra para fijar el rumbo",
        "Rojo = no válido (obstáculo, fuera del mapa, sin ruta)",
        "A: confirmar el destino · X: cancelar",
        "X sin ventana abierta: cancela tu meta en curso",
        "Si Optix u otra computadora usa Nav2, la Deck no puede mandar metas",
    ]),
    ("Modo brazo", [
        "View 1 s (LB suelto, base quieta): entrar / salir del modo brazo",
        "Sticks: mueven el brazo fantasma (verde = se puede, rojo = no)",
        "LB + A: ir al fantasma · LB + cruceta / gatillos: pasos cortos",
        "Soltar LB a medio movimiento: el brazo se congela (Start 1.5 s: rearmar)",
        "LB + RB 0.5 s + A / X: abrir / cerrar pinza",
        "Botón trasero 0.5 s: guardar punto · tocar la lista: elegir",
    ]),
    ("Seguridad", [
        "Soltar LB o pulsar B detiene el robot de inmediato",
        "Si la conexión se cae, el robot se detiene solo",
        "Gate en FAULT: revisa el robot y pulsa Start para rearmar",
        "Con Nav2 en marcha los sticks no mueven el robot",
        "La pantalla se duerme sola (ahorro de energía de la Deck)",
        "Pruebas sin robot: icono «Teleop AMR (prueba)»",
    ]),
]


class Ui:
    def __init__(self, cfg):
        self.cfg = cfg
        self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.display.set_caption("deck-teleop")
        pygame.mouse.set_visible(False)
        self._awake = None                # último estado pedido al sistema (keep_awake)
        self.keep_awake(False)
        self.w, self.h = self.screen.get_size()
        self.f_big = pygame.font.Font(None, 60)
        self.f_mid = pygame.font.Font(None, 38)
        self.f_small = pygame.font.Font(None, 28)
        self.f_head = pygame.font.Font(None, 50)
        self.t0 = time.monotonic()
        self.exit_rect = pygame.Rect(self.w - 150, 15, 130, 55)
        self.info_rect = pygame.Rect(self.w - 215, 15, 55, 55)     # botón (i): tutorial
        self.tutorial_page = None         # None = cerrado; índice de TUTORIAL si está abierto
        self._walls = (None, [], [])      # (scan_rx, paredes, puntos fuera de paredes): por scan nuevo
        self.view = "general"             # "general" | "amr" | "cobot" (botón Y, en ciclo; ADR-0009)
        self._img_cache = (None, None)    # (seq, Surface) del último cuadro de cámara decodificado
        self._map_cache = (None, None)    # (id del mapa, Surface sin escalar)
        self._map_scaled_cache = {}       # (ancho, alto) -> Surface escalada
        self.deck_battery = None          # (porcentaje, cargando) de la Deck; lo actualiza la app
        self.planner = None               # GoalPlanner (ADR-0006 B); lo asigna la app
        self.arm = None                   # ArmControl (ICD v1.10); lo asigna la app
        from .gemelo3d import Camara
        self.cam3d = Camara("ISO")        # cámara del gemelo 3D grande (ADR-0010)
        self.cam3d_mini = Camara("ISO")   # miniatura de la vista General (fija)
        self.twin_rect = pygame.Rect(30, 108, 600, 400)
        self.vista_rects = {n: pygame.Rect(30 + i * 100, 518, 90, 40) for i, n in enumerate(("ISO", "Lado", "Arriba"))}
        self.zoom_rects = {"+": pygame.Rect(30, 568, 60, 40), "-": pygame.Rect(100, 568, 60, 40)}
        self.point_rects = []             # (índice, Rect) de la lista de puntos (modo BRAZO)
        self._fingers = {}                # dedos sobre el gemelo: id -> (x, y)
        self._map_geom = None             # (x0, y0, px_por_celda, mapa) del mapa completo dibujado

    def toggle_view(self):
        """Y: General → AMR y navegación → Cobot → General (ADR-0009)."""
        from .textos import siguiente_vista
        self.view = siguiente_vista(self.view)

    def tap_pos(self, ev):
        """Posición de un toque/clic (solo dedo o mouse real; SDL duplica toques como mouse)."""
        if ev.type == pygame.FINGERDOWN:
            return (ev.x * self.w, ev.y * self.h)
        if ev.type == pygame.MOUSEBUTTONDOWN and not getattr(ev, "touch", False):
            return ev.pos
        return None

    def handle_tutorial(self, ev):
        """Botón (i) y páginas del tutorial. True si el toque se usó aquí (no pasa al mapa)."""
        p = self.tap_pos(ev)
        if p is None:
            return self.tutorial_page is not None and ev.type in (
                pygame.FINGERMOTION, pygame.FINGERUP, pygame.MOUSEMOTION, pygame.MOUSEBUTTONUP)
        if self.info_rect.collidepoint(p):
            self.tutorial_page = None if self.tutorial_page is not None else 0
            return True
        if self.tutorial_page is not None:
            if p[0] < self.w / 3:
                self.tutorial_page = max(0, self.tutorial_page - 1)
            elif self.tutorial_page >= len(TUTORIAL) - 1:
                self.tutorial_page = None          # tocar en la última página cierra
            else:
                self.tutorial_page += 1
            return True
        return False

    def wants_exit(self, ev):
        if ev.type == pygame.MOUSEBUTTONDOWN and self.exit_rect.collidepoint(ev.pos):
            return True
        if ev.type == pygame.FINGERDOWN:
            return self.exit_rect.collidepoint((ev.x * self.w, ev.y * self.h))
        return False

    def _shift(self):
        t = time.monotonic() - self.t0
        return int(10 * math.sin(t / 23.0)), int(8 * math.sin(t / 31.0))

    def _text(self, font, s, color, x, y, ox, oy):
        self.screen.blit(font.render(s, True, color), (x + ox, y + oy))

    def keep_awake(self, awake):
        """True: impide que el sistema duerma la pantalla (SDL la inhibe); False: lo permite."""
        if awake != self._awake:
            pygame.display.set_allow_screensaver(not awake)
            self._awake = awake

    def draw(self, safety_state, link, output):
        ox, oy = self._shift()
        self.screen.fill(NEGRO)
        self._barra_superior(safety_state, link, ox, oy)
        if self.view == "amr":
            self._vista_amr(safety_state, link, output, ox, oy)
        elif self.view == "cobot":
            self._vista_cobot(link, ox, oy)
        else:
            self._vista_general(safety_state, link, output, ox, oy)
        self._ayuda(link, "Y: General > AMR > Cobot", ox, oy)
        self._tutorial()
        pygame.display.flip()

    # ------------------------------------------------------------ vistas (ADR-0009)
    def _vista_general(self, safety_state, link, output, ox, oy):
        """1. General: lo esencial de todo (estado, modo, radar, mapa, cobot y cámara)."""
        self._panel_conexion(link, 20, 90, 610, 150, ox, oy)
        self._panel_modo(safety_state, link, output, 650, 90, 610, 150, ox, oy)
        self._seccion(20, 250, 410, 480, "Radar", ox, oy)
        self._radar(link, output, ox, oy, centro=(225, 440), rad=165)
        self._seccion(440, 250, 400, 480, "Mapa", ox, oy)
        if link.map is not None:
            self._draw_map(link, 450 + ox, 270 + oy, 380, 330, detalle=False)
            self._texto_pose(link, 455, 612, ox, oy, corto=True)
            self._texto_meta_corta(link, 455, 668, ox, oy)
        else:
            self._text(self.f_small, "Sin mapa", GRIS_OSC, 460, 290, ox, oy)
        self._seccion(850, 250, 410, 480, "Cobot", ox, oy)
        self._gemelo3d(link, pygame.Rect(860, 268, 390, 190), ox, oy, self.cam3d_mini, mini=True)
        self._panel_camara(link, pygame.Rect(860, 468, 300, 169), ox, oy, mini=True)
        self._texto_brazo(link, 862, 690, ox, oy)

    def _vista_amr(self, safety_state, link, output, ox, oy):
        """2. AMR y navegación: modo (manual / autónomo), mapa (tocar para destino) y radar en grande."""
        self._panel_modo(safety_state, link, output, 20, 90, 1240, 125, ox, oy, ancho=True)
        nav = link.nav or {}
        titulo = ("Mapa  (toca para elegir destino)" if not nav or nav.get("can_send")
                  else f"Mapa  (metas deshabilitadas: {nav.get('blocked_reason') or 'Nav2 no disponible'})"[:62])
        self._seccion(20, 228, 700, 502, titulo, ox, oy)
        if link.map is not None:
            self._draw_map(link, 30 + ox, 246 + oy, 680, 424, detalle=True)
            self._destino(link)
            self._texto_pose(link, 40, 678, ox, oy)
        else:
            self._map_geom = None
            self._text(self.f_mid, "Sin mapa (~/mapas/*.yaml)", AMBAR, 50, 400, ox, oy)
        self._seccion(740, 228, 520, 502, "Radar  (LiDAR y velocidad)", ox, oy)
        self._radar(link, output, ox, oy, centro=(1000, 440), rad=180)

    def _vista_cobot(self, link, ox, oy):
        """3. Cobot: gemelo 3D (ADR-0010), estado del brazo y cámara; en modo BRAZO, los puntos y ayuda."""
        modo = bool(link.cobot_ctl and link.cobot_ctl.get("mode"))
        titulo = "Cobot  (modo BRAZO)" if modo else "Cobot  (gemelo 3D: arrastra para girar)"
        self._seccion(20, 90, 620, 640, titulo, ox, oy)
        self._gemelo3d(link, self.twin_rect, ox, oy, self.cam3d, fantasma=modo)
        for n, r in list(self.vista_rects.items()) + list(self.zoom_rects.items()):
            pygame.draw.rect(self.screen, GRIS_OSC, r.move(ox, oy), 1, border_radius=8)
            tw = self.f_small.size(n)[0]
            self._text(self.f_small, n, GRIS, r.x + (r.w - tw) // 2, r.y + 10, ox, oy)
        self._estado_brazo(link, 340, 522, ox, oy)
        if modo:
            self._seccion(660, 90, 600, 300, "Cámara del brazo", ox, oy)
            self._panel_camara(link, pygame.Rect(670, 108, 400, 225), ox, oy, mini=False)
            self._panel_brazo(link, 660, 405, 600, 325, ox, oy)
            return
        self._seccion(660, 90, 600, 440, "Cámara del brazo", ox, oy)
        self._panel_camara(link, pygame.Rect(670, 108, 580, 326), ox, oy, mini=False)
        self._panel_conexion(link, 660, 545, 600, 185, ox, oy)

    # ------------------------------------------------------------ paneles
    def _panel_conexion(self, link, x, y, w, h, ox, oy, compacta=False):
        """NUC, gate, sesión y el aviso más importante. `compacta`: columna angosta de las otras vistas."""
        from .models import motion_blocked
        from .textos import aviso_paro_brazo, linea_brazo_rutina
        self._seccion(x, y, w, h, "Estado" if compacta else "Conexión", ox, oy)
        if not link.connected:
            enlace, c_enlace = ("NUC: sin conexión" if compacta else "NUC: sin conexión (reintentando...)"), AMBAR
        elif not link.ready:
            enlace, c_enlace = "NUC: conectando...", AMBAR
        else:
            enlace, c_enlace = "NUC: conectado", VERDE
        gate = link.gate_state or "sin datos"
        c_gate = ROJO if gate == "FAULT" else VERDE if gate == "ARMED" else AMBAR
        sesion = "Sesión: armada" if link.armed else "Sesión: pulsa Start"
        c_ses = VERDE if link.armed else AMBAR
        # aviso: solo lo que pide hacer algo; si no hay, brazo y rutina (solo lectura)
        aviso, c_aviso = None, GRIS_OSC
        paro_brazo = aviso_paro_brazo(link, time.monotonic())
        if paro_brazo:
            aviso, c_aviso = paro_brazo[0], (ROJO if paro_brazo[1] == "rojo" else VERDE)
        elif motion_blocked(link):
            nav_activo = link.nav is not None and link.nav.get("status") in ("ACCEPTED", "EXECUTING")
            if link.rutina and link.rutina.get("ocupado"):
                aviso = f"Rutina: {link.rutina.get('paso') or '?'} (sticks bloqueados)"
            elif nav_activo:
                aviso = "Nav2 activo: sticks deshabilitados"
            else:
                aviso = "Otro programa publica en /cmd_vel_nav"
            c_aviso = ROJO
        elif gate == "FAULT":
            aviso, c_aviso = "Pulsa Start para rearmar", ROJO
        else:
            resumen = linea_brazo_rutina(link)
            if resumen:
                aviso = resumen
            elif link.last_message and not link.last_message.startswith("puente listo"):
                aviso = link.last_message
        if compacta:
            self._text(self.f_small, enlace, c_enlace, x + 14, y + 22, ox, oy)
            self._text(self.f_small, f"Gate: {gate}", c_gate, x + 14, y + 48, ox, oy)
            self._text(self.f_small, "Armada" if link.armed else "Start: armar", c_ses, x + 190, y + 48, ox, oy)
            if aviso:
                self._text(self.f_small, aviso[:27], c_aviso, x + 14, y + 74, ox, oy)
                if len(aviso) > 27 and h >= 130:
                    self._text(self.f_small, aviso[27:54], c_aviso, x + 14, y + 98, ox, oy)
            return
        self._text(self.f_mid, enlace, c_enlace, x + 20, y + 30, ox, oy)
        dom = self.cfg.ssh.ros_domain_id
        if dom != 37:   # 37 = dominio del equipo; cualquier otro es una prueba aislada
            self._text(self.f_small, f"PRUEBA (dominio {dom})", AMBAR, x + 420, y + 36, ox, oy)
        self._text(self.f_mid, f"Gate: {gate}", c_gate, x + 20, y + 70, ox, oy)
        self._text(self.f_mid, sesion, c_ses, x + 310, y + 70, ox, oy)
        if aviso:
            self._text(self.f_small, aviso[:50], c_aviso, x + 20, y + 112, ox, oy)

    def _panel_modo(self, safety_state, link, output, x, y, w, h, ox, oy, ancho=False):
        """Modo del AMR (manual / autónomo), velocidad ordenada contra medida y meta de Nav2."""
        from .textos import modo_amr
        self._seccion(x, y, w, h, "Modo del AMR", ox, oy)
        texto, tono = modo_amr(safety_state, link)
        col = {"verde": VERDE, "gris": GRIS, "rojo": ROJO, "ambar": AMBAR, "azul": AZUL}[tono]
        self._text(self.f_mid, texto, col, x + 20, y + 24, ox, oy)
        now = time.monotonic()
        self._text(self.f_small, f"Ordenada:  vx {output.vx:+.2f}  vy {output.vy:+.2f}  wz {output.wz:+.2f}",
                   VERDE, x + 20, y + 66, ox, oy)
        odom_ok = link.odom is not None and link.odom_rx is not None and now - link.odom_rx < 1.0
        if odom_ok:
            vx, vy, wz = link.odom
            self._text(self.f_small, f"Medida:     vx {vx:+.2f}  vy {vy:+.2f}  wz {wz:+.2f}",
                       AZUL, x + 20, y + 92, ox, oy)
        else:
            self._text(self.f_small, "Medida: sin datos", GRIS_OSC, x + 20, y + 92, ox, oy)
        if ancho:                       # vista AMR: la meta de Nav2 a la derecha de la franja
            self._texto_meta(link, x + 640, y + 22, ox, oy)

    def _texto_meta_corta(self, link, x, y, ox, oy):
        """Una línea con la meta de Nav2 (vista General)."""
        nav = link.nav
        if nav is None or link.nav_rx is None or time.monotonic() - link.nav_rx >= 5.0 or not nav.get("status"):
            self._text(self.f_small, "Meta: ninguna", GRIS_OSC, x, y, ox, oy)
            return
        resto = f" · {nav['remaining_m']:.1f} m" if nav.get("remaining_m") is not None else ""
        self._text(self.f_small, f"Nav2: {nav['status']}{resto}"[:30], GRIS, x, y, ox, oy)

    def _texto_brazo(self, link, x, y, ox, oy):
        from .textos import linea_brazo_rutina
        r = linea_brazo_rutina(link)
        self._text(self.f_small, (r or "Brazo: sin datos")[:34], GRIS_OSC if r else AMBAR, x, y, ox, oy)

    # ------------------------------------------------------------ gemelo del cobot (ADR-0009)
    def _q_brazo(self, link):
        """(q en grados, fresco) desde `cobot_joints` (≤ 5 Hz) o, si no hay, `state.cobot.q` (1 Hz)."""
        now = time.monotonic()
        if link.joints is not None and link.joints_rx is not None:
            return link.joints[0], now - link.joints_rx < 2.0
        if link.cobot and link.cobot.get("q") and len(link.cobot["q"]) == 4:
            return [float(v) for v in link.cobot["q"]], True
        return None, False

    def _gemelo3d(self, link, area, ox, oy, cam, mini=False, fantasma=False):
        """Gemelo 3D (ADR-0010): piso, AMR, LiDAR y brazo; en modo BRAZO, el fantasma del cursor."""
        from . import cobot, gemelo3d
        area = area.move(ox, oy)
        escala = min(area.w / 1.45, area.h / 1.05)
        p = cam.proyector(area.centerx, area.centery + area.h * 0.05, escala)
        q, fresco = self._q_brazo(link)
        pinza = (link.joints[1] if link.joints else None) or ((link.cobot or {}).get("pinza"))
        abierta = str(pinza).lower().startswith("abiert")
        self.screen.set_clip(area)
        try:
            for k in range(-6, 10):                                   # piso: rejilla de 10 cm
                a, b = p(k / 10, -0.6, 0)[:2], p(k / 10, 0.6, 0)[:2]
                pygame.draw.line(self.screen, (28, 28, 28), a, b, 1)
            for k in range(-6, 7):
                a, b = p(-0.6, k / 10, 0)[:2], p(0.9, k / 10, 0)[:2]
                pygame.draw.line(self.screen, (28, 28, 28), a, b, 1)
            # colores del AMR real (fotos del 2026-12-02), algo apagados para el OLED
            base = {"aluminio": (125, 128, 135), "mdf": (150, 118, 80), "lidar": (34, 34, 37), "negro": (48, 48, 50),
                    "boton_azul": (70, 120, 200),
                    "estop": (175, 45, 40), "amarillo": (175, 145, 40), "rueda": (38, 38, 40),
                    "rodillo": (185, 185, 180), "rodillo_sombra": (120, 120, 116),
                    "rodillo_negro": (62, 62, 65), "aluminio_brazo": (160, 163, 170), "blanco": (200, 200, 196),
                    "negro_brazo": (45, 45, 48), "pinza": (52, 52, 55), "cerca": AMBAR}

            def color(tono, k):
                k *= 0.5 if not fresco and tono in gemelo3d.TONOS_BRAZO else 1.0
                return tuple(max(1, min(255, int(c * k))) for c in base[tono])   # (0, 0, 0) es el fondo
            clave = (id(cam), area.size, None if q is None else tuple(round(v, 1) for v in q), abierta, fresco,
                     round(cam.yaw, 2), round(cam.pitch, 2), round(cam.dist, 3))
            surf = self._zbuffer(cam, clave, area, escala, q, abierta, color) if HAY_NUMPY else None
            if surf is not None:
                self.screen.blit(surf, area.topleft)
            else:                                 # sin numpy (o la primera imagen aún no está): orden del pintor
                self._pintor(cam, clave, p, q, abierta, color, mini)
            if fantasma and self.arm is not None and self.arm.cursor is not None:
                self._fantasma(link, p)
        finally:
            self.screen.set_clip(None)
        if q is None:
            self._text(self.f_small, "Sin datos del brazo", AMBAR, area.x + 10 - ox, area.y + 6 - oy, ox, oy)
        elif not fresco:
            self._text(self.f_small, "Sin datos recientes del brazo", AMBAR, area.x + 10 - ox, area.y + 6 - oy, ox, oy)
        elif not mini and cobot.tramos_cerca(q):
            self._text(self.f_small, "Ámbar: tramo a < 5 cm del cuerpo o del LiDAR", AMBAR,
                       area.x + 10 - ox, area.y + 6 - oy, ox, oy)

    def _zbuffer(self, cam, clave, area, escala, q, abierta, color):
        """Imagen del gemelo con z-buffer (gemelo3d.rasterizar) calculada en un hilo aparte, para que el ciclo
        de control (deadman, cobot_hold) nunca espere al dibujo. Devuelve la última imagen terminada."""
        from . import gemelo3d
        st = self.__dict__.setdefault("_zb", {}).setdefault(id(cam), {"clave": None, "surf": None,
                                                                       "hilo": None, "listo": None})
        if st["listo"] is not None:                       # convertir en el hilo principal
            k, img = st["listo"]
            st["listo"] = None
            s_ = pygame.surfarray.make_surface(img.swapaxes(0, 1))
            if s_.get_size() != area.size:
                s_ = pygame.transform.smoothscale(s_, area.size)
            s_.set_colorkey((0, 0, 0))
            st["clave"], st["surf"] = k, s_
        hilo = st["hilo"]
        if st["clave"] != clave and (hilo is None or not hilo.is_alive()):
            # se dibuja respecto al área sin el desplazamiento del OLED; la imagen se pega donde esté el área
            w, h = area.size
            p0 = cam.proyector(w / 2, h / 2 + h * 0.05, escala)
            piezas = gemelo3d.escena(q, abierta, trozos=False)
            cam_copia = gemelo3d.Camara()
            cam_copia.yaw, cam_copia.pitch, cam_copia.dist = cam.yaw, cam.pitch, cam.dist

            def trabajo():
                img = gemelo3d.rasterizar(piezas, p0, cam_copia, 0, 0, w, h, color, res=RES_ZBUFFER)
                st["listo"] = (clave, img)
            st["hilo"] = threading.Thread(target=trabajo, daemon=True)
            st["hilo"].start()
        return st["surf"]

    def _pintor(self, cam, clave, p, q, abierta, color, mini):
        """Respaldo sin numpy: orden del pintor por pieza (puede fallar donde las piezas se cruzan)."""
        from . import gemelo3d
        cache = self.__dict__.setdefault("_g3d_cache", {})
        if cache.get(id(cam), (None,))[0] != clave:
            cache[id(cam)] = (clave, gemelo3d.proyectar(gemelo3d.escena(q, abierta), p, cam))
        for it in cache[id(cam)][1]:
            if it[0] == "esfera":
                continue
            _, pts, tono, brillo = it
            col = color(tono, brillo)
            pygame.draw.polygon(self.screen, col, pts)
            if not mini and tono in ("aluminio", "mdf", "negro"):
                pygame.draw.polygon(self.screen, tuple(int(c * 0.6) for c in col), pts, 1)

    def _fantasma(self, link, p):
        """Brazo fantasma en el cursor: verde si el puente lo aceptaría, rojo si no (ROS-19)."""
        from . import cobot
        ok, motivo, qg = self.arm.cursor_check(link)
        col = VERDE if ok else ROJO
        x, y, z = (v / 1000.0 for v in self.arm.cursor)
        bx, by, bz = cobot.BASE_EN_ROBOT
        meta = p(bx + x, by + y, bz + z)[:2]
        if qg is not None:
            pts = [p(*v)[:2] for v in cobot.puntos_3d(qg)]
            pygame.draw.lines(self.screen, col, False, pts, 3)
            for v in pts[1:4]:
                pygame.draw.circle(self.screen, col, v, 5, 2)
        pygame.draw.circle(self.screen, col, meta, 9, 2)
        pygame.draw.line(self.screen, col, (meta[0] - 14, meta[1]), (meta[0] + 14, meta[1]), 1)
        pygame.draw.line(self.screen, col, (meta[0], meta[1] - 14), (meta[0], meta[1] + 14), 1)

    def _panel_brazo(self, link, x, y, w, h, ox, oy):
        """Modo BRAZO: cursor, lista de puntos (tocar para elegir), último resultado y controles."""
        from . import armctl
        a = self.arm
        self._seccion(x, y, w, h, "Modo BRAZO", ox, oy)
        if a is None:
            return
        ok, motivo, _ = a.cursor_check(link)
        cur = a.cursor
        txt = (f"Fantasma: x {cur[0]:.0f}  y {cur[1]:.0f}  z {cur[2]:.0f} mm" if cur else "Fantasma: sin datos")
        self._text(self.f_small, txt, GRIS, x + 14, y + 20, ox, oy)
        self._text(self.f_small, "se puede ir (LB + A)" if ok else f"no: {motivo}", VERDE if ok else ROJO,
                   x + 14, y + 46, ox, oy)
        # lista de puntos: 0 = pose de trabajo
        nombres = [armctl.TRABAJO] + [p["name"] for p in a.points]
        self.point_rects = []
        for i, n in enumerate(nombres[:8]):
            r = pygame.Rect(x + 14 + (i % 4) * 146, y + 80 + (i // 4) * 48, 138, 40)
            self.point_rects.append((i, r))
            sel = a.selected == i
            pygame.draw.rect(self.screen, VERDE if sel else GRIS_OSC, r.move(ox, oy), 2 if sel else 1, border_radius=8)
            etiqueta = "Trabajo" if i == 0 else n
            tw = self.f_small.size(etiqueta)[0]
            self._text(self.f_small, etiqueta, GRIS, r.x + (r.w - tw) // 2, r.y + 10, ox, oy)
        if a.message and time.monotonic() - a.message[2] < 15:
            col = {"verde": VERDE, "rojo": ROJO, "ambar": AMBAR, "azul": AZUL, "gris": GRIS}[a.message[1]]
            texto = a.message[0]
            self._text(self.f_small, texto[:52], col, x + 14, y + 180, ox, oy)
            if len(texto) > 52:
                self._text(self.f_small, texto[52:104], col, x + 14, y + 204, ox, oy)
        if a.confirm:
            pygame.draw.rect(self.screen, AMBAR, (x + 8 + ox, y + 174 + oy, w - 16, 56), 2, border_radius=8)
        for i, l in enumerate(("LB + A: ir al fantasma   ·   LB + cruceta / LT RT: pasos cortos",
                               "R3: fantasma al brazo   ·   botón trasero 0.5 s: guardar punto",
                               "X 1 s: borrar el punto elegido   ·   View 1 s: salir del modo")):
            self._text(self.f_small, l, GRIS_OSC, x + 14, y + 236 + i * 26, ox, oy)

    def handle_cobot_touch(self, ev, link, now):
        """Vista Cobot: botones ISO / Lado / Arriba, lista de puntos y cámara del gemelo (arrastrar, pellizcar)."""
        if ev.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION, pygame.MOUSEBUTTONUP) \
                and getattr(ev, "touch", False):
            return                                    # SDL duplica los toques como mouse: usar FINGER*
        fid = getattr(ev, "finger_id", "mouse")
        if ev.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
            pos = (ev.x * self.w, ev.y * self.h)
        elif ev.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION, pygame.MOUSEBUTTONUP):
            pos = ev.pos
        else:
            return
        if ev.type in (pygame.FINGERDOWN, pygame.MOUSEBUTTONDOWN):
            for n, r in self.vista_rects.items():
                if r.collidepoint(pos):
                    self.cam3d.vista(n)
                    return
            for n, r in self.zoom_rects.items():
                if r.collidepoint(pos):
                    self.cam3d.zoom(1.25 if n == "+" else 0.8)
                    return
            if link.cobot_ctl and link.cobot_ctl.get("mode") and self.arm is not None:
                for i, r in self.point_rects:
                    if r.collidepoint(pos):
                        self.arm.select(i, link, now)
                        return
            if self.twin_rect.collidepoint(pos):
                self._fingers[fid] = pos
            return
        if ev.type in (pygame.FINGERUP, pygame.MOUSEBUTTONUP):
            self._fingers.pop(fid, None)
            return
        if fid not in self._fingers:
            return
        if len(self._fingers) >= 2:                   # pellizco: acercar / alejar
            otros = [v for k, v in self._fingers.items() if k != fid]
            d0 = math.dist(self._fingers[fid], otros[0])
            d1 = math.dist(pos, otros[0])
            if d0 > 10:
                self.cam3d.zoom(d1 / d0)
        else:
            dx = pos[0] - self._fingers[fid][0]
            dy = pos[1] - self._fingers[fid][1]
            self.cam3d.orbitar(-dx * 0.4, dy * 0.3)
        self._fingers[fid] = pos

    def _estado_brazo(self, link, x, y, ox, oy):
        """Columna de texto: estado de brazo_nxp, ángulos y el último paro (solo lectura)."""
        from .textos import aviso_paro_brazo, texto_brazo
        c = link.cobot or {}
        q, fresco = self._q_brazo(link)
        filas = [("Estado", texto_brazo(link.cobot) or "sin datos", GRIS if link.cobot else AMBAR)]
        if link.cobot:
            filas.append(("Homing", "sí" if c.get("homing") else "no", GRIS if c.get("homing") else AMBAR))
            filas.append(("Paro AMR", "activo" if c.get("paro_amr") else "no", ROJO if c.get("paro_amr") else GRIS))
        pinza = (link.joints[1] if link.joints else None) or c.get("pinza")
        filas.append(("Pinza", str(pinza) if pinza else "?", GRIS))
        if q is not None:
            filas.append(("q1 q2", f"{q[0]:+.1f}°  {q[1]:+.1f}°", GRIS if fresco else GRIS_OSC))
            filas.append(("q3 q4", f"{q[2]:+.1f}°  {q[3]:+.1f}°", GRIS if fresco else GRIS_OSC))
        for i, (etq, val, col) in enumerate(filas):
            self._text(self.f_small, etq, GRIS_OSC, x, y + i * 27, ox, oy)
            self._text(self.f_small, val, col, x + 110, y + i * 27, ox, oy)
        paro = aviso_paro_brazo(link, time.monotonic(), ventana_s=60.0)
        if paro:
            self._text(self.f_small, paro[0][:28], ROJO if paro[1] == "rojo" else VERDE,
                       x, y + len(filas) * 27 + 4, ox, oy)

    def _panel_camara(self, link, area, ox, oy, mini):
        """Último cuadro de la cámara ajustado a `area`; oscurecido si es viejo (ICD v1.8)."""
        import io
        from .textos import estado_camara
        area = area.move(ox, oy)
        texto, tono, _ = estado_camara(link, time.monotonic())
        surf = None
        if link.image is not None:
            seq, _, _, jpeg, _ = link.image
            if self._img_cache[0] != seq:
                try:
                    self._img_cache = (seq, pygame.image.load(io.BytesIO(jpeg), "cuadro.jpg").convert())
                except (pygame.error, ValueError):
                    pass
            surf = self._img_cache[1]
        if surf is not None:
            sw, sh = surf.get_size()
            k = min(area.w / sw, area.h / sh)
            img = pygame.transform.smoothscale(surf, (max(1, int(sw * k)), max(1, int(sh * k))))
            if tono != "verde":                     # imagen vieja: oscurecida
                img.fill((90, 90, 90), special_flags=pygame.BLEND_MULT)
            self.screen.blit(img, img.get_rect(center=area.center))
        else:
            pygame.draw.rect(self.screen, (25, 25, 25), area, 1)
        col = {"verde": GRIS_OSC, "ambar": AMBAR, "rojo": ROJO, "gris": GRIS}[tono]
        if mini:
            corto = {"Cámara del equipo apagada (lanzar su camera.launch.py)": "Cámara del equipo apagada"}
            texto = corto.get(texto, texto)
            self._text(self.f_small, texto[:28], col, area.x + 2 - ox, area.bottom + 10 - oy, ox, oy)
        else:
            self._text(self.f_small, texto, col, area.x + 10 - ox, area.bottom + 10 - oy, ox, oy)

    def _tutorial(self):
        """Páginas del botón (i), sobre las secciones (la barra superior sigue visible)."""
        if self.tutorial_page is None:
            return
        titulo, lineas = TUTORIAL[self.tutorial_page]
        caja = pygame.Rect(60, 100, self.w - 120, 610)
        pygame.draw.rect(self.screen, NEGRO, caja)
        pygame.draw.rect(self.screen, GRIS_OSC, caja, 2, border_radius=14)
        self._text(self.f_big, titulo, GRIS, caja.x + 40, caja.y + 30, 0, 0)
        self._text(self.f_small, f"{self.tutorial_page + 1} / {len(TUTORIAL)}", GRIS_OSC,
                   caja.right - 90, caja.y + 44, 0, 0)
        for i, l in enumerate(lineas):
            self._text(self.f_mid, "·  " + l, GRIS, caja.x + 40, caja.y + 120 + i * 62, 0, 0)
        pie = ("Toca: siguiente   ·   toca a la izquierda: anterior   ·   (i): cerrar"
               if self.tutorial_page < len(TUTORIAL) - 1 else "Toca para cerrar   ·   toca a la izquierda: anterior")
        self._text(self.f_small, pie, GRIS_OSC, caja.x + 40, caja.bottom - 50, 0, 0)

    def _seccion(self, x, y, w, h, titulo, ox, oy):
        """Marco tenue con título: separa la pantalla en secciones."""
        pygame.draw.rect(self.screen, (40, 40, 40), (x + ox, y + oy, w, h), 1, border_radius=8)
        tw, th = self.f_small.size(titulo)
        pygame.draw.rect(self.screen, NEGRO, (x + 8 + ox, y - 10 + oy, tw + 8, th))
        self._text(self.f_small, titulo, GRIS_OSC, x + 12, y - 9, ox, oy)

    def _barra_superior(self, safety_state, link, ox, oy):
        """Igual en la vista normal y en el mapa completo."""
        pygame.draw.rect(self.screen, GRIS_OSC, self.exit_rect, 2, border_radius=10)
        self._text(self.f_mid, "Salir", GRIS, self.exit_rect.x + 30, self.exit_rect.y + 13, 0, 0)
        self._bat_x = self._baterias(link, None, 32, ox, oy, derecha=self.info_rect.x - 18)
        from .textos import estado_barra
        texto, tono = estado_barra(safety_state, link)
        color = {"verde": VERDE, "gris": GRIS, "rojo": ROJO, "ambar": AMBAR, "azul": AZUL}[tono]
        # si no cabe antes de las baterías, se usa la fuente mediana (misma regla en ambas vistas)
        fuente = self.f_head if self.f_head.size(texto)[0] <= self._bat_x - 50 else self.f_mid
        self._text(fuente, texto, color, 24, 22 if fuente is self.f_head else 30, ox, oy)
        pygame.draw.rect(self.screen, GRIS_OSC, self.info_rect, 2, border_radius=27)
        self._text(self.f_mid, "i", GRIS, self.info_rect.x + 23, self.info_rect.y + 13, 0, 0)

    def _texto_meta(self, link, x, y, ox, oy):
        """Meta en curso de Nav2 (ICD v1.5), la mande quien la mande."""
        nav = link.nav
        fresco = nav is not None and link.nav_rx is not None and time.monotonic() - link.nav_rx < 5.0
        if not fresco or (nav["goal"] is None and nav["status"] is None):
            self._text(self.f_small, "Meta: ninguna", GRIS_OSC, x, y, ox, oy)
            return
        st = nav["status"] or "sin estado"
        col = {"EXECUTING": VERDE, "ACCEPTED": VERDE, "SUCCEEDED": GRIS, "ABORTED": ROJO,
               "CANCELED": AMBAR, "CANCELING": AMBAR}.get(st, GRIS)
        if nav["goal"] is not None:
            gx, gy, gyaw = nav["goal"]
            self._text(self.f_small, f"Meta: x {gx:+.2f}  y {gy:+.2f}  {math.degrees(gyaw):+.0f}°", VERDE,
                       x, y, ox, oy)
        self._text(self.f_small, f"Nav2: {st}", col, x, y + 26, ox, oy)
        resto = []
        if nav["remaining_m"] is not None:
            resto.append(f"faltan {nav['remaining_m']:.1f} m")
        if nav["eta_s"] is not None:
            resto.append(f"~{nav['eta_s']} s")
        if resto:
            self._text(self.f_small, "  ·  ".join(resto), col, x, y + 52, ox, oy)

    def screen_to_world(self, px, py):
        """Toque en el mapa completo → (x, y) en `map`, o None si cae fuera del mapa."""
        from .telemetry import map_screen_to_world
        if self.view != "amr" or self._map_geom is None:
            return None
        x0, y0, k, m, mw, mh = self._map_geom
        if not (x0 <= px <= x0 + mw and y0 <= py <= y0 + mh):
            return None
        return map_screen_to_world(px, py, m, x0, y0, k)

    def _destino(self, link):
        """Punto elegido, aviso de estado y ventana de confirmación (ADR-0006 B)."""
        from .telemetry import world_to_map_screen
        g, geom = self.planner, self._map_geom
        if g is None or geom is None:
            return
        x0, y0, k, m, mw, mh = geom
        nav = link.nav or {}
        if g.candidate is not None and g.state != "IDLE" or (g.candidate is not None and g.valid is False):
            gx, gy, yaw = g.candidate
            col = ROJO if g.valid is False else VERDE if g.state in ("CONFIRM", "SENDING") else AMBAR
            p = world_to_map_screen(gx, gy, m, x0, y0, k)
            r = max(6, int(0.41 / m["resolution"] * k))          # huella del robot a escala
            pygame.draw.circle(self.screen, col, p, r, 2)
            f = world_to_map_screen(gx + 0.6 * math.cos(yaw), gy + 0.6 * math.sin(yaw), m, x0, y0, k)
            pygame.draw.line(self.screen, col, p, f, 3)
        # línea de ayuda / estado (arriba del mapa)
        if g.message:
            txt, col = g.message[0], ROJO if g.message[1] else VERDE
        elif g.state == "CHECKING":
            txt, col = "Verificando ruta con Nav2…", AMBAR
        elif not nav.get("can_send"):
            txt, col = f"Metas deshabilitadas: {nav.get('blocked_reason') or 'Nav2 no disponible'}", AMBAR
        elif nav.get("owner") == "deck":
            txt, col = "Toca el mapa para cambiar el destino   ·   X: cancelar mi meta", GRIS
        else:
            txt, col = "Toca el mapa para elegir un destino (arrastra para fijar el rumbo)", GRIS
        self._text(self.f_small, txt, col, 210, 98, 0, 0)
        # ventana de confirmación
        if g.state in ("CONFIRM", "SENDING"):
            gx, gy, yaw = g.candidate
            # la ventana va en la mitad del mapa opuesta al destino, para no taparlo
            py_dest = world_to_map_screen(gx, gy, m, x0, y0, k)[1]
            arriba = py_dest > y0 + mh / 2
            caja = pygame.Rect(x0 + mw // 2 - 320, (y0 + 20) if arriba else (y0 + mh - 210), 640, 190)
            pygame.draw.rect(self.screen, NEGRO, caja)
            pygame.draw.rect(self.screen, VERDE, caja, 2, border_radius=12)
            self._text(self.f_mid, "¿Enviar el robot a este destino?", GRIS, caja.x + 24, caja.y + 18, 0, 0)
            ruta = f"ruta de {g.path_m:.1f} m" if g.path_m is not None else "ruta verificada"
            self._text(self.f_small, f"x {gx:+.2f}  y {gy:+.2f} m   rumbo {math.degrees(yaw):+.0f}°   ·   {ruta}",
                       GRIS, caja.x + 24, caja.y + 70, 0, 0)
            if g.state == "SENDING":
                self._text(self.f_mid, "Enviando…", AMBAR, caja.x + 24, caja.y + 120, 0, 0)
            else:
                resta = max(0, int(g.deadline - time.monotonic())) if g.deadline else 0
                self._text(self.f_mid, f"A: confirmar     X: cancelar     ({resta} s)", VERDE,
                           caja.x + 24, caja.y + 120, 0, 0)

    def _ayuda(self, link, y_txt, ox, oy):
        if link.cobot_ctl and link.cobot_ctl.get("mode"):
            self._text(self.f_small, f"MODO BRAZO   LB: deadman   B: paro   View 1 s: salir   {y_txt}   "
                       "Salir: tocar o View + X 2 s", GRIS_OSC, 50, self.h - 40, ox, oy)
            return
        extra = f"   |   descartados: {link.dropped}" if link.dropped else ""
        wd = "   |   watchdog" if link.watchdog else ""
        self._text(self.f_small, f"Start: armar   LB: mover   B: paro   {y_txt}   "
                   "Salir: tocar o View + X 2 s" + extra + wd, GRIS_OSC, 50, self.h - 40, ox, oy)

    def _baterias(self, link, x, y, ox, oy, derecha=None):
        """Batería del AMR (ICD v1.4) y de la propia Deck. Con `derecha`, alineadas a ese borde."""
        nivel = link.battery_level
        if link.battery_v is None:
            amr, col = "AMR: sin dato", AMBAR if link.ready else GRIS_OSC
        else:
            pct = f" ({link.battery_pct} %)" if link.battery_pct is not None else ""
            amr = f"AMR: {link.battery_v:.1f} V{pct}"
            col = {"BAJA": AMBAR, "CRITICA": ROJO}.get(nivel, GRIS)
            if nivel in ("BAJA", "CRITICA"):
                amr += f" {nivel}"
        deck, dcol = None, GRIS
        if self.deck_battery is not None:
            p, cargando = self.deck_battery
            deck = f"Deck: {p} %" + (" (cargando)" if cargando else "")
            dcol = ROJO if p < 10 and not cargando else AMBAR if p < 20 and not cargando else GRIS
        ancho = self.f_mid.size(amr)[0]
        if derecha is not None:
            total = ancho + (34 + self.f_mid.size(deck)[0] if deck else 0)
            x = derecha - total
        self.screen.blit(self.f_mid.render(amr, True, col), (x + ox, y + oy))
        x_ini = x
        if deck:
            self._text(self.f_mid, "·", GRIS_OSC, x + ancho + 14, y, ox, oy)
            self._text(self.f_mid, deck, dcol, x + ancho + 34, y, ox, oy)
        return x_ini

    def _map_scaled(self, m, w, h):
        """Superficie del mapa escalada a (w, h); se arma una vez por mapa y tamaño."""
        if self._map_cache[0] != id(m):
            surf = pygame.Surface((m["width"], m["height"]))
            surf.fill(NEGRO)                                   # libre = negro (OLED)
            px = pygame.PixelArray(surf)
            cells, mw, mh = m["cells"], m["width"], m["height"]
            for fila in range(mh):
                yy = mh - 1 - fila                             # fila 0 del mapa = abajo
                base = fila * mw
                for col in range(mw):
                    v = cells[base + col]
                    if v == 100:
                        px[col, yy] = GRIS_PARED
                    elif v == 255:
                        px[col, yy] = (22, 22, 22)             # desconocido: casi negro
            del px
            self._map_cache = (id(m), surf)
            self._map_scaled_cache = {}
        key = (w, h)
        if key not in self._map_scaled_cache:
            self._map_scaled_cache[key] = pygame.transform.scale(self._map_cache[1], key)
        return self._map_scaled_cache[key]

    def _draw_map(self, link, bx, by, bw, bh, detalle):
        """Mapa del equipo (marco `map`, +x derecha, +y arriba) ajustado a la caja, con zonas y robot.
        Con `detalle`, también el LiDAR proyectado y los nombres de las zonas."""
        from .telemetry import fit_map, robot_to_map, scan_points, world_to_map_screen
        m = link.map
        k = fit_map(m["width"], m["height"], bw, bh)
        mw, mh = int(m["width"] * k), int(m["height"] * k)
        x0, y0 = bx + (bw - mw) // 2, by + (bh - mh) // 2
        if detalle:
            self._map_geom = (x0, y0, k, m, mw, mh)
        self.screen.blit(self._map_scaled(m, mw, mh), (x0, y0))
        pygame.draw.rect(self.screen, GRIS_OSC, (x0 - 1, y0 - 1, mw + 2, mh + 2), 1)
        for nombre, (zx, zy, _) in m["zones"].items():
            p = world_to_map_screen(zx, zy, m, x0, y0, k)
            pygame.draw.circle(self.screen, VERDE, p, 6 if detalle else 3, 2 if detalle else 0)
            if detalle:
                self._text(self.f_small, nombre, VERDE, p[0] + 8, p[1] - 10, 0, 0)
        now = time.monotonic()
        # ruta y meta de Nav2 (ICD v1.5): verde tenue la ruta, verde la meta con su rumbo
        nav = link.nav
        if nav is not None and link.nav_rx is not None and now - link.nav_rx < 5.0:
            activa = nav["status"] in ("ACCEPTED", "EXECUTING", "CANCELING")
            if activa and len(nav["path"]) >= 2:
                pygame.draw.lines(self.screen, (40, 110, 60), False,
                                  [world_to_map_screen(x, y, m, x0, y0, k) for x, y in nav["path"]],
                                  3 if detalle else 2)
            if nav["goal"] is not None and (activa or nav["status"] is None):
                gx, gy, gyaw = nav["goal"]
                g = world_to_map_screen(gx, gy, m, x0, y0, k)
                r = 9 if detalle else 5
                pygame.draw.circle(self.screen, VERDE, g, r, 2)
                pygame.draw.line(self.screen, VERDE, (g[0] - r, g[1]), (g[0] + r, g[1]), 1)
                pygame.draw.line(self.screen, VERDE, (g[0], g[1] - r), (g[0], g[1] + r), 1)
                f = world_to_map_screen(gx + 0.5 * math.cos(gyaw), gy + 0.5 * math.sin(gyaw), m, x0, y0, k)
                pygame.draw.line(self.screen, VERDE, g, f, 2)
        if link.pose is None or link.pose_rx is None or now - link.pose_rx >= 2.0:
            return
        if detalle and link.scan is not None and link.scan_rx is not None and now - link.scan_rx < 1.0:
            for sx, sy in scan_points(link.scan, -180, link.scan_step_deg, 8.0):
                wx, wy = robot_to_map(sx, sy, link.pose)
                pygame.draw.circle(self.screen, GRIS, world_to_map_screen(wx, wy, m, x0, y0, k), 2)
        # silueta del AMR a escala (medidas del URDF, como en RViz); en el minimapa, más grande
        from .telemetry import amr_polygons
        tam = 1.0 if detalle else 1.8
        colores = {"rueda": (55, 55, 55), "chasis": (140, 140, 145), "piso": (125, 105, 75)}
        for parte, poly in amr_polygons(link.pose, tam):
            pts = [world_to_map_screen(x, y, m, x0, y0, k) for x, y in poly]
            pygame.draw.polygon(self.screen, colores[parte], pts)
        # LiDAR (sensor azul) y flecha del frente, para que el rumbo se lea de un vistazo
        lx, ly = robot_to_map(0.185 * tam, 0.0, link.pose)
        pygame.draw.circle(self.screen, AZUL, world_to_map_screen(lx, ly, m, x0, y0, k),
                           max(2, int(0.05 * tam / m["resolution"] * k)))
        punta = [world_to_map_screen(*robot_to_map(px_ * tam, py_ * tam, link.pose), m, x0, y0, k)
                 for px_, py_ in ((0.42, 0.0), (0.30, 0.07), (0.30, -0.07))]
        pygame.draw.polygon(self.screen, AZUL, punta)

    def _texto_pose(self, link, x, y, ox, oy, corto=False):
        now = time.monotonic()
        if link.pose is None or link.pose_rx is None or now - link.pose_rx >= 2.0:
            self._text(self.f_small, "Sin posición", AMBAR, x, y, ox, oy)
            return
        px_, py_, yaw, frame = link.pose
        if corto:
            self._text(self.f_small, f"x {px_:+.2f}  y {py_:+.2f}  {math.degrees(yaw):+.0f}°", AZUL, x, y, ox, oy)
            self._text(self.f_small, "mapa" if frame == "map" else "odometría (aprox.)",
                       GRIS if frame == "map" else AMBAR, x, y + 26, ox, oy)
            return
        self._text(self.f_small, f"x {px_:+.2f}  y {py_:+.2f} m  rumbo {math.degrees(yaw):+.0f}°",
                   AZUL, x, y, ox, oy)
        fuente = "posición: mapa (AMCL/SLAM)" if frame == "map" else "posición: odometría (aprox., desde INICIO)"
        self._text(self.f_small, fuente, GRIS if frame == "map" else AMBAR, x, y + 26, ox, oy)

    def _radar(self, link, output, ox, oy, centro=(955, 400), rad=220, mini=False):
        """Vista superior: LiDAR (frente arriba), vector medido (gris) y ordenado (verde).
        `mini`: versión pequeña para la vista de cámara (sin textos)."""
        from .telemetry import extract_walls, nearest, points_off_walls, scan_points, to_screen
        cx, cy = centro[0] + ox, centro[1] + oy
        rng = self.cfg.ui.radar_range_m
        s = rad / rng
        now = time.monotonic()
        for k in range(1, int(rng) + 1):
            pygame.draw.circle(self.screen, GRIS_OSC, (cx, cy), int(k * s), 1)
        if not mini:
            self._text(self.f_small, f"{int(rng)} m", GRIS_OSC, cx + rad - 40, cy - 22, 0, 0)

        scan_ok = link.scan is not None and link.scan_rx is not None and now - link.scan_rx < 1.0
        if scan_ok and mini:
            d = nearest(link.scan)
            if d is not None and d < 0.5:
                self._text(self.f_small, f"¡{d:.2f} m!", AMBAR, cx - rad, cy + rad + 10, 0, 0)
        elif scan_ok:
            d = nearest(link.scan)
            txt = f"Obstáculo más cercano: {d:.2f} m" if d is not None else "Sin obstáculos cerca"
            self._text(self.f_small, txt, AMBAR if d is not None and d < 0.5 else GRIS_OSC,
                       cx - rad, cy + rad + 10, 0, 0)

        # robot (frente hacia arriba)
        pygame.draw.polygon(self.screen, GRIS, [(cx, cy - 14), (cx - 10, cy + 10), (cx + 10, cy + 10)], 2)

        # vectores: 1.0 * max_linear ocupa el 60 % del radio
        esc = 0.6 * rad / max(self.cfg.control.max_linear, 1e-6)

        def flecha(vx, vy, color, ancho):
            if abs(vx) < 1e-3 and abs(vy) < 1e-3:
                return
            ex, ey = to_screen(vx, vy, cx, cy, esc)
            pygame.draw.line(self.screen, color, (cx, cy), (ex, ey), ancho)
            ang = math.atan2(ey - cy, ex - cx)
            for da in (2.6, -2.6):
                pygame.draw.line(self.screen, color, (ex, ey),
                                 (int(ex + 14 * math.cos(ang + da)), int(ey + 14 * math.sin(ang + da))), ancho)

        def arco(wz, color, r_px, ancho):
            """Giro: arco desde el frente del robot con punta de flecha (no se confunde con los anillos)."""
            if abs(wz) < 0.02:
                return
            ext = min(abs(wz) / max(self.cfg.control.max_angular, 1e-6), 1.0) * math.pi * 0.9
            a0 = math.pi / 2                       # frente (arriba); antihorario (+wz) hacia la izquierda
            a1 = a0 + ext if wz > 0 else a0 - ext
            rect = pygame.Rect(cx - r_px, cy - r_px, 2 * r_px, 2 * r_px)
            pygame.draw.arc(self.screen, color, rect, min(a0, a1), max(a0, a1), ancho)
            # punta de flecha tangente al final del arco (ángulos de pantalla: y hacia abajo)
            ex, ey = cx + r_px * math.cos(a1), cy - r_px * math.sin(a1)
            tang = a1 + (math.pi / 2 if wz > 0 else -math.pi / 2)
            tx, ty = math.cos(tang), -math.sin(tang)
            nx, ny = -ty, tx
            pygame.draw.polygon(self.screen, color, [
                (ex + 12 * tx, ey + 12 * ty), (ex + 6 * nx, ey + 6 * ny), (ex - 6 * nx, ey - 6 * ny)])

        odom_ok = link.odom is not None and link.odom_rx is not None and now - link.odom_rx < 1.0
        flecha(output.vx, output.vy, VERDE, 2)
        arco(output.wz, VERDE, 24, 2)
        if odom_ok:
            vx, vy, wz = link.odom
            flecha(vx, vy, AZUL, 4)
            arco(wz, AZUL, 32, 4)
            if not mini:
                self._text(self.f_small, f"Medido: vx {vx:+.2f}  vy {vy:+.2f}  wz {wz:+.2f}",
                           AZUL, cx - rad, cy + rad + 40, 0, 0)
        if not scan_ok and not odom_ok:
            self._text(self.f_small, "Sin datos del robot", AMBAR, cx - rad, cy + rad + 10, 0, 0)

        # paredes (tramos rectos) debajo de los puntos
        if scan_ok:
            pts = scan_points(link.scan, -180, link.scan_step_deg, rng)
            sueltos = pts
            if self.cfg.ui.walls:
                if self._walls[0] != link.scan_rx:
                    w = extract_walls(pts, step_deg=link.scan_step_deg)
                    self._walls = (link.scan_rx, w, points_off_walls(pts, w))
                _, paredes, sueltos = self._walls
                for a, b in paredes:
                    pygame.draw.line(self.screen, GRIS_PARED, to_screen(*a, cx, cy, s),
                                     to_screen(*b, cx, cy, s), 5)

        # puntos del LiDAR al final: siempre por encima de los vectores (prioridad del usuario)
        # los puntos que forman parte de una pared no se dibujan (la pared ya los representa),
        # salvo los cercanos (< 0.5 m), que siempre se ven en ámbar
        if scan_ok:
            cercanos = [p for p in pts if p[0] ** 2 + p[1] ** 2 < 0.5 ** 2 and p not in sueltos]
            for x, y in sueltos + cercanos:
                px, py = to_screen(x, y, cx, cy, s)
                cerca = (x * x + y * y) < 0.5 ** 2
                r_pt = (3 if cerca else 2) if mini else (4 if cerca else 3)
                pygame.draw.circle(self.screen, AMBAR if cerca else GRIS, (px, py), r_pt)
