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

COLOR_ESTADO = {"OK": VERDE, "NO_DEADMAN": GRIS, "ESTOP": ROJO, "DISCONNECTED": AMBAR}
TEXTO_ESTADO = {"OK": "MOVIENDO (LB presionado)", "NO_DEADMAN": "Detenido: mantén LB para mover",
                "ESTOP": "PARO (B). Start para liberar", "DISCONNECTED": "Mando desconectado"}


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
        self.t0 = time.monotonic()
        self.exit_rect = pygame.Rect(self.w - 150, 15, 130, 55)
        self._walls = (None, [], [])      # (scan_rx, paredes, puntos fuera de paredes): por scan nuevo
        self.view = "radar"               # "radar" | "mapa" (botón Y)
        self._map_cache = (None, None)    # (id del mapa, Surface sin escalar)
        self._map_scaled_cache = {}       # (ancho, alto) -> Surface escalada
        self.deck_battery = None          # (porcentaje, cargando) de la Deck; lo actualiza la app

    def toggle_view(self):
        self.view = "mapa" if self.view == "radar" else "radar"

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
            self._draw_full_map(safety_state, link, ox, oy)
            return

        pygame.draw.rect(self.screen, GRIS_OSC, self.exit_rect, 2, border_radius=10)
        self._text(self.f_mid, "Salir", GRIS, self.exit_rect.x + 30, self.exit_rect.y + 13, 0, 0)

        color = COLOR_ESTADO.get(safety_state, GRIS)
        self._text(self.f_big, TEXTO_ESTADO.get(safety_state, safety_state), color, 50, 40, ox, oy)

        if not link.connected:
            enlace, c_enlace = "NUC: sin conexión (reintentando...)", AMBAR
        elif not link.ready:
            enlace, c_enlace = "NUC: conectando...", AMBAR
        else:
            enlace, c_enlace = "NUC: conectado", VERDE
        self._text(self.f_mid, enlace, c_enlace, 50, 120, ox, oy)

        dom = self.cfg.ssh.ros_domain_id
        if dom != 37:   # 37 = dominio del equipo; cualquier otro es una prueba aislada
            self._text(self.f_mid, f"PRUEBA: dominio {dom}, sin robot", AMBAR, 600, 120, ox, oy)
        gate = link.gate_state or ("sin datos (normal en prueba)" if dom != 37
                                   else "sin datos (¿corre la base?)")
        if gate == "FAULT":
            self._text(self.f_mid, "Gate: FAULT  ->  pulsa Start para rearmar", ROJO, 50, 165, ox, oy)
        else:
            armado = "armado" if link.armed else "NO armado: pulsa Start"
            self._text(self.f_mid, f"Gate: {gate}  |  Sesión: {armado}",
                       VERDE if link.armed else AMBAR, 50, 165, ox, oy)
        if link.other_publishers:
            self._text(self.f_mid, f"Otro programa publica en /cmd_vel_nav ({link.other_publishers})",
                       ROJO, 50, 210, ox, oy)
        if link.last_message:
            self._text(self.f_small, link.last_message[:60], GRIS_OSC, 50, 255, ox, oy)

        # barras de velocidad ordenada (compactas: debajo va el minimapa)
        c = self.cfg.control
        self._text(self.f_small, "Velocidad ordenada", GRIS_OSC, 50, 290, ox, oy)
        for i, (etq, v, m, u) in enumerate((("Adelante", output.vx, c.max_linear, "m/s"),
                                            ("Lateral", output.vy, c.max_linear, "m/s"),
                                            ("Giro", output.wz, c.max_angular, "rad/s"))):
            y = 320 + i * 58
            self._text(self.f_mid, etq, GRIS, 50, y, ox, oy)
            pygame.draw.rect(self.screen, GRIS_OSC, (200 + ox, y + oy, 360, 34), 2)
            frac = max(-1.0, min(1.0, v / m if m else 0.0))
            ancho = int(frac * 178)
            pygame.draw.rect(self.screen, GRIS, (380 + min(0, ancho) + ox, y + 2 + oy, abs(ancho), 30))
            self._text(self.f_mid, f"{v:+.2f} {u}", GRIS, 575, y, ox, oy)

        self._baterias(link, 700, 80, ox, oy)
        self._radar(link, output, ox, oy)

        # minimapa (Y: mapa a pantalla completa)
        if link.map is not None:
            self._text(self.f_small, "Mapa  (Y: ampliar)", GRIS_OSC, 50, 498, ox, oy)
            self._draw_map(link, 50 + ox, 525 + oy, 250, 185, detalle=False)
            self._texto_pose(link, 320, 560, ox, oy)
        else:
            self._text(self.f_small, "Mapa: sin datos", GRIS_OSC, 50, 498, ox, oy)

        self._ayuda(link, "Y: mapa", ox, oy)
        pygame.display.flip()

    def _draw_full_map(self, safety_state, link, ox, oy):
        """Y: mapa a pantalla completa, con una línea de estado arriba (se sigue manejando)."""
        pygame.draw.rect(self.screen, GRIS_OSC, self.exit_rect, 2, border_radius=10)
        self._text(self.f_mid, "Salir", GRIS, self.exit_rect.x + 30, self.exit_rect.y + 13, 0, 0)
        color = COLOR_ESTADO.get(safety_state, GRIS)
        self._text(self.f_mid, TEXTO_ESTADO.get(safety_state, safety_state), color, 50, 25, ox, oy)
        self._baterias(link, 50, 62, ox, oy)
        if link.map is not None:
            self._draw_map(link, 40 + ox, 105 + oy, 1200, 590, detalle=True)
            self._texto_pose(link, 50, 702, ox, oy)
        else:
            self._text(self.f_mid, "Sin mapa: el puente no encontró ~/mapas/*.yaml", AMBAR, 50, 380, ox, oy)
        self._ayuda(link, "Y: volver", ox, oy)
        pygame.display.flip()

    def _ayuda(self, link, y_txt, ox, oy):
        extra = f"   |   descartados: {link.dropped}" if link.dropped else ""
        wd = "   |   watchdog" if link.watchdog else ""
        self._text(self.f_small, f"Start: armar   LB: mover   B: paro   {y_txt}   "
                   "Salir: tocar o View + X 2 s" + extra + wd, GRIS_OSC, 50, self.h - 40, ox, oy)

    def _baterias(self, link, x, y, ox, oy):
        """Batería del AMR (ICD v1.4) y de la propia Deck."""
        nivel = link.battery_level
        if link.battery_v is None:
            amr, col = "AMR: sin dato", AMBAR if link.ready else GRIS_OSC
        else:
            pct = f" ({link.battery_pct} %)" if link.battery_pct is not None else ""
            amr = f"AMR: {link.battery_v:.1f} V{pct}"
            col = {"BAJA": AMBAR, "CRITICA": ROJO}.get(nivel, GRIS)
            if nivel in ("BAJA", "CRITICA"):
                amr += f" {nivel}"
        self.screen.blit(self.f_mid.render(amr, True, col), (x + ox, y + oy))
        ancho = self.f_mid.size(amr)[0]
        if self.deck_battery is not None:
            p, cargando = self.deck_battery
            deck = f"Deck: {p} %" + (" (cargando)" if cargando else "")
            dcol = ROJO if p < 10 and not cargando else AMBAR if p < 20 and not cargando else GRIS
            self._text(self.f_mid, "·", GRIS_OSC, x + ancho + 14, y, ox, oy)
            self._text(self.f_mid, deck, dcol, x + ancho + 34, y, ox, oy)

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
        self.screen.blit(self._map_scaled(m, mw, mh), (x0, y0))
        pygame.draw.rect(self.screen, GRIS_OSC, (x0 - 1, y0 - 1, mw + 2, mh + 2), 1)
        for nombre, (zx, zy, _) in m["zones"].items():
            p = world_to_map_screen(zx, zy, m, x0, y0, k)
            pygame.draw.circle(self.screen, VERDE, p, 6 if detalle else 3, 2 if detalle else 0)
            if detalle:
                self._text(self.f_small, nombre, VERDE, p[0] + 8, p[1] - 10, 0, 0)
        now = time.monotonic()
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
            self._text(self.f_small, "Sin posición (¿corre la base?)", AMBAR, x, y, ox, oy)
            return
        px_, py_, yaw, frame = link.pose
        self._text(self.f_small, f"x {px_:+.2f}  y {py_:+.2f} m  rumbo {math.degrees(yaw):+.0f}°",
                   AZUL, x, y, ox, oy)
        fuente = "posición: mapa (AMCL/SLAM)" if frame == "map" else "posición: odometría (aprox., desde INICIO)"
        self._text(self.f_small, fuente, GRIS if frame == "map" else AMBAR, x, y + 26, ox, oy)

    def _radar(self, link, output, ox, oy):
        """Vista superior: LiDAR (frente arriba), vector medido (gris) y ordenado (verde)."""
        from .telemetry import extract_walls, nearest, points_off_walls, scan_points, to_screen
        cx, cy, rad = 1010 + ox, 500 + oy, 210
        rng = self.cfg.ui.radar_range_m
        s = rad / rng
        now = time.monotonic()
        for k in range(1, int(rng) + 1):
            pygame.draw.circle(self.screen, GRIS_OSC, (cx, cy), int(k * s), 1)
        self._text(self.f_small, f"{int(rng)} m", GRIS_OSC, cx + rad - 40, cy - 22, 0, 0)

        scan_ok = link.scan is not None and link.scan_rx is not None and now - link.scan_rx < 1.0
        if scan_ok:
            d = nearest(link.scan)
            txt = f"LiDAR: más cercano {d:.2f} m" if d is not None else "LiDAR: sin obstáculos"
            self._text(self.f_small, txt, AMBAR if d is not None and d < 0.5 else GRIS_OSC,
                       cx - rad, cy + rad + 10, 0, 0)
        else:
            self._text(self.f_small, "LiDAR: sin datos", AMBAR, cx - rad, cy + rad + 10, 0, 0)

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
            self._text(self.f_small, f"Medido: vx {vx:+.2f}  vy {vy:+.2f} m/s  wz {wz:+.2f} rad/s",
                       AZUL, cx - rad, cy + rad + 40, 0, 0)
        else:
            self._text(self.f_small, "Medido: sin datos de odometría", AMBAR, cx - rad, cy + rad + 40, 0, 0)
        self._text(self.f_small, "azul = medido   verde = ordenado   arco = giro", GRIS_OSC,
                   cx - rad, cy - rad - 30, 0, 0)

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
