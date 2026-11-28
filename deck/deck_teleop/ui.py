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

        gate = link.gate_state or "sin datos (¿corre la base del robot?)"
        armado = "armado" if link.armed else "NO armado: pulsa Start"
        self._text(self.f_mid, f"Gate: {gate}   |   Sesión: {armado}",
                   VERDE if link.armed else AMBAR, 50, 165, ox, oy)
        if link.other_publishers:
            self._text(self.f_mid, f"Otro programa publica en /cmd_vel_nav ({link.other_publishers}): "
                       "no se envían comandos", ROJO, 50, 210, ox, oy)
        if link.last_message:
            self._text(self.f_small, link.last_message[:90], GRIS_OSC, 50, 255, ox, oy)

        # barras de velocidad
        c = self.cfg.control
        for i, (etq, v, m, u) in enumerate((("Adelante", output.vx, c.max_linear, "m/s"),
                                            ("Lateral", output.vy, c.max_linear, "m/s"),
                                            ("Giro", output.wz, c.max_angular, "rad/s"))):
            y = 330 + i * 80
            self._text(self.f_mid, etq, GRIS, 50, y, ox, oy)
            pygame.draw.rect(self.screen, GRIS_OSC, (230 + ox, y + oy, 600, 34), 2)
            frac = max(-1.0, min(1.0, v / m if m else 0.0))
            ancho = int(frac * 298)
            pygame.draw.rect(self.screen, GRIS, (530 + min(0, ancho) + ox, y + 2 + oy, abs(ancho), 30))
            self._text(self.f_mid, f"{v:+.2f} {u}", GRIS, 860, y, ox, oy)

        extra = f"   |   descartados: {link.dropped}" if link.dropped else ""
        wd = "   |   watchdog" if link.watchdog else ""
        self._text(self.f_small, "Start: armar   LB: mantener para mover   B: paro   "
                   "Salir: tocar o View + X 2 s" + extra + wd, GRIS_OSC, 50, self.h - 60, ox, oy)
        pygame.display.flip()
