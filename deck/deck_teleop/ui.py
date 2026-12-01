"""Pantalla de la teleop en la Deck, con cuidado del OLED (modelo Galileo).

Reglas: fondo negro puro, texto gris (nunca blanco), contenido que se desplaza unos píxeles
con el tiempo y pantalla en negro tras `idle_blank_s` sin tocar el mando (salvo un punto tenue
que se mueve). Mientras la ventana existe SDL inhibe el apagado de pantalla; al cerrar la app
vuelve el ahorro de energía normal.
"""
import math
import time

import pygame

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
        "Conexión: NUC, gate del equipo y si la sesión está armada",
        "Velocidad ordenada: lo que mandas con los sticks",
        "Radar: LiDAR (frente arriba). Paredes en líneas; ámbar < 0.5 m",
        "Flecha verde = ordenado · flecha azul = medido · arco = giro",
        "Mapa: posición del robot, zonas y la meta de Nav2",
        "Arriba: batería del AMR y de la Deck",
    ]),
    ("Mapa y destinos (Nav2)", [
        "Y: abrir / cerrar el mapa completo",
        "Toca el mapa para elegir destino; arrastra para fijar el rumbo",
        "Rojo = no válido (obstáculo, fuera del mapa, sin ruta)",
        "A: confirmar el destino · X: cancelar",
        "X sin ventana abierta: cancela tu meta en curso",
        "Si Optix u otra computadora usa Nav2, la Deck no puede mandar metas",
    ]),
    ("Seguridad", [
        "Soltar LB o pulsar B detiene el robot de inmediato",
        "Si la conexión se cae, el robot se detiene solo",
        "Gate en FAULT: revisa el robot y pulsa Start para rearmar",
        "Con Nav2 en marcha los sticks no mueven el robot",
        "Sin tocar nada 2 min, la pantalla se apaga (OLED); toca para volver",
        "Pruebas sin robot: icono «Teleop AMR (prueba)»",
    ]),
]


class Ui:
    def __init__(self, cfg):
        self.cfg = cfg
        self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.display.set_caption("deck-teleop")
        pygame.mouse.set_visible(False)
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
        self.view = "radar"               # "radar" | "mapa" (botón Y)
        self._map_cache = (None, None)    # (id del mapa, Surface sin escalar)
        self._map_scaled_cache = {}       # (ancho, alto) -> Surface escalada
        self.deck_battery = None          # (porcentaje, cargando) de la Deck; lo actualiza la app
        self.planner = None               # GoalPlanner (ADR-0006 B); lo asigna la app
        self._map_geom = None             # (x0, y0, px_por_celda, mapa) del mapa completo dibujado

    def toggle_view(self):
        self.view = "mapa" if self.view == "radar" else "radar"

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

    def draw(self, safety_state, link, output, idle):
        ox, oy = self._shift()
        self.screen.fill(NEGRO)
        if idle and safety_state != "OK":
            t = time.monotonic() - self.t0
            x = int(self.w / 2 + (self.w / 3) * math.sin(t / 7.0))
            y = int(self.h / 2 + (self.h / 3) * math.sin(t / 11.0))
            pygame.draw.circle(self.screen, GRIS_OSC, (x, y), 3)
            pygame.display.flip()
            return

        if self.view == "mapa":
            self._draw_full_map(safety_state, link, ox, oy, flip=False)
            self._tutorial()
            pygame.display.flip()
            return

        self._barra_superior(safety_state, link, ox, oy)

        # ---- sección Conexión (izquierda, arriba)
        self._seccion(20, 90, 610, 150, "Conexión", ox, oy)
        if not link.connected:
            enlace, c_enlace = "NUC: sin conexión (reintentando...)", AMBAR
        elif not link.ready:
            enlace, c_enlace = "NUC: conectando...", AMBAR
        else:
            enlace, c_enlace = "NUC: conectado", VERDE
        self._text(self.f_mid, enlace, c_enlace, 40, 120, ox, oy)
        dom = self.cfg.ssh.ros_domain_id
        if dom != 37:   # 37 = dominio del equipo; cualquier otro es una prueba aislada
            self._text(self.f_small, f"PRUEBA (dominio {dom})", AMBAR, 440, 126, ox, oy)
        gate = link.gate_state or "sin datos"
        if gate == "FAULT":
            self._text(self.f_mid, "Gate: FAULT", ROJO, 40, 160, ox, oy)
        else:
            self._text(self.f_mid, f"Gate: {gate}", VERDE if gate == "ARMED" else AMBAR, 40, 160, ox, oy)
        sesion = "Sesión: armada" if link.armed else "Sesión: pulsa Start"
        self._text(self.f_mid, sesion, VERDE if link.armed else AMBAR, 330, 160, ox, oy)
        # tercera línea: avisos que piden hacer algo; si no hay, brazo y rutina (solo lectura)
        from .models import motion_blocked
        from .textos import aviso_paro_brazo, linea_brazo_rutina
        paro_brazo = aviso_paro_brazo(link, time.monotonic())
        resumen = linea_brazo_rutina(link)
        if paro_brazo:
            texto_p, tono_p = paro_brazo
            self._text(self.f_small, texto_p, ROJO if tono_p == "rojo" else VERDE, 40, 202, ox, oy)
        elif motion_blocked(link):
            nav_activo = link.nav is not None and link.nav.get("status") in ("ACCEPTED", "EXECUTING")
            if link.rutina and link.rutina.get("ocupado"):
                aviso = f"Rutina: {link.rutina.get('paso') or '?'} (sticks bloqueados)"[:50]
            elif nav_activo:
                aviso = "Nav2 activo: sticks deshabilitados"
            else:
                aviso = "Otro programa publica en /cmd_vel_nav"
            self._text(self.f_small, aviso, ROJO, 40, 202, ox, oy)
        elif gate == "FAULT":
            self._text(self.f_small, "Pulsa Start para rearmar", ROJO, 40, 202, ox, oy)
        elif resumen:
            self._text(self.f_small, resumen, GRIS_OSC, 40, 202, ox, oy)
        elif link.last_message and not link.last_message.startswith("puente listo"):
            self._text(self.f_small, link.last_message[:50], GRIS_OSC, 40, 202, ox, oy)

        # ---- sección Velocidad ordenada (izquierda, centro)
        self._seccion(20, 250, 610, 200, "Velocidad ordenada", ox, oy)
        c = self.cfg.control
        for k_, (etq, v, m, u) in enumerate((("Adelante", output.vx, c.max_linear, "m/s"),
                                             ("Lateral", output.vy, c.max_linear, "m/s"),
                                             ("Giro", output.wz, c.max_angular, "rad/s"))):
            y = 285 + k_ * 52
            self._text(self.f_mid, etq, GRIS, 40, y, ox, oy)
            pygame.draw.rect(self.screen, GRIS_OSC, (170 + ox, y + oy, 300, 30), 2)
            frac = max(-1.0, min(1.0, v / m if m else 0.0))
            ancho = int(frac * 148)
            pygame.draw.rect(self.screen, GRIS, (320 + min(0, ancho) + ox, y + 2 + oy, abs(ancho), 26))
            self._text(self.f_mid, f"{v:+.2f} {u}", GRIS, 485, y, ox, oy)

        # ---- sección Mapa (izquierda, abajo): minimapa + pose + meta
        self._seccion(20, 460, 610, 270, "Mapa  (Y: ampliar)", ox, oy)
        if link.map is not None:
            self._draw_map(link, 30 + ox, 490 + oy, 300, 230, detalle=False)
            self._texto_pose(link, 345, 495, ox, oy)
            self._texto_meta(link, 345, 560, ox, oy)
            nav = link.nav or {}
            if nav and not nav.get("can_send"):
                self._text(self.f_small, "Metas: deshabilitadas", AMBAR, 345, 650, ox, oy)
                self._text(self.f_small, f"({nav.get('blocked_reason') or 'Nav2 no disponible'})"[:34],
                           AMBAR, 345, 676, ox, oy)
        else:
            self._text(self.f_small, "Sin mapa", GRIS_OSC, 40, 500, ox, oy)

        # ---- sección Radar (derecha)
        self._seccion(650, 90, 610, 640, "Radar  (LiDAR y velocidad)", ox, oy)
        self._radar(link, output, ox, oy)

        self._ayuda(link, "Y: mapa", ox, oy)
        self._tutorial()
        pygame.display.flip()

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
        if self.view != "mapa" or self._map_geom is None:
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
            caja = pygame.Rect(self.w // 2 - 320, (y0 + 20) if arriba else (y0 + mh - 210), 640, 190)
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

    def _draw_full_map(self, safety_state, link, ox, oy, flip=True):
        """Y: mapa a pantalla completa, con la barra de estado arriba (se sigue manejando)."""
        self._barra_superior(safety_state, link, ox, oy)
        self._seccion(20, 90, 1240, 640, "Mapa  (Y: volver)", ox, oy)
        if link.map is not None:
            self._draw_map(link, 30 + ox, 110 + oy, 1220, 560, detalle=True)
            self._destino(link)
            self._texto_pose(link, 40, 680, ox, oy)
            self._texto_meta(link, 660, 680, ox, oy)
        else:
            self._text(self.f_mid, "Sin mapa: el puente no encontró ~/mapas/*.yaml", AMBAR, 50, 380, ox, oy)
        self._ayuda(link, "Y: volver", ox, oy)
        if flip:
            pygame.display.flip()

    def _ayuda(self, link, y_txt, ox, oy):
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

    def _texto_pose(self, link, x, y, ox, oy):
        now = time.monotonic()
        if link.pose is None or link.pose_rx is None or now - link.pose_rx >= 2.0:
            self._text(self.f_small, "Sin posición", AMBAR, x, y, ox, oy)
            return
        px_, py_, yaw, frame = link.pose
        self._text(self.f_small, f"x {px_:+.2f}  y {py_:+.2f} m  rumbo {math.degrees(yaw):+.0f}°",
                   AZUL, x, y, ox, oy)
        fuente = "posición: mapa (AMCL/SLAM)" if frame == "map" else "posición: odometría (aprox., desde INICIO)"
        self._text(self.f_small, fuente, GRIS if frame == "map" else AMBAR, x, y + 26, ox, oy)

    def _radar(self, link, output, ox, oy):
        """Vista superior: LiDAR (frente arriba), vector medido (gris) y ordenado (verde)."""
        from .telemetry import extract_walls, nearest, points_off_walls, scan_points, to_screen
        cx, cy, rad = 955 + ox, 400 + oy, 220
        rng = self.cfg.ui.radar_range_m
        s = rad / rng
        now = time.monotonic()
        for k in range(1, int(rng) + 1):
            pygame.draw.circle(self.screen, GRIS_OSC, (cx, cy), int(k * s), 1)
        self._text(self.f_small, f"{int(rng)} m", GRIS_OSC, cx + rad - 40, cy - 22, 0, 0)

        scan_ok = link.scan is not None and link.scan_rx is not None and now - link.scan_rx < 1.0
        if scan_ok:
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
                pygame.draw.circle(self.screen, AMBAR if cerca else GRIS, (px, py), 4 if cerca else 3)
