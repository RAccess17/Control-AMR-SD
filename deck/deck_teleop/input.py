"""Lectura del mando con la API GameController de SDL (pygame-ce). Borde con hardware.

Nombres estándar de SDL, independientes de Steam Input (docs/pruebas/2026-11-27-mando-deck.md).
Los botones traseros (paddle1-4) se presionan sin querer al sujetar la Deck: solo sirven para guardar
puntos del brazo sostenidos 0.5 s (ADR-0005), nunca para mover nada.
"""
import pygame
from pygame._sdl2 import controller

from .models import GamepadState

PADDLES = ("paddle1", "paddle2", "paddle3", "paddle4")

BUTTONS = {
    "a": pygame.CONTROLLER_BUTTON_A, "b": pygame.CONTROLLER_BUTTON_B,
    "x": pygame.CONTROLLER_BUTTON_X, "y": pygame.CONTROLLER_BUTTON_Y,
    "back": pygame.CONTROLLER_BUTTON_BACK, "start": pygame.CONTROLLER_BUTTON_START,
    "leftshoulder": pygame.CONTROLLER_BUTTON_LEFTSHOULDER,
    "rightshoulder": pygame.CONTROLLER_BUTTON_RIGHTSHOULDER,
    "rightstick": pygame.CONTROLLER_BUTTON_RIGHTSTICK,
    "dpad_up": pygame.CONTROLLER_BUTTON_DPAD_UP, "dpad_down": pygame.CONTROLLER_BUTTON_DPAD_DOWN,
    "dpad_left": pygame.CONTROLLER_BUTTON_DPAD_LEFT, "dpad_right": pygame.CONTROLLER_BUTTON_DPAD_RIGHT,
    # SDL_CONTROLLER_BUTTON_PADDLE1..4 = 16..19 (pygame no siempre trae las constantes)
    "paddle1": 16, "paddle2": 17, "paddle3": 18, "paddle4": 19,
}
TRIGGERS = {"lefttrigger": pygame.CONTROLLER_AXIS_TRIGGERLEFT,
            "righttrigger": pygame.CONTROLLER_AXIS_TRIGGERRIGHT}


class GamepadSource:
    def __init__(self):
        controller.init()
        self.pad = None
        self.last_activity = 0.0

    def _open(self):
        if self.pad is not None and self.pad.attached():
            return True
        self.pad = None
        for i in range(pygame.joystick.get_count()):
            if controller.is_controller(i):
                self.pad = controller.Controller(i)
                return True
        return False

    def handle_event(self, ev):
        if ev.type in (pygame.CONTROLLERDEVICEREMOVED, pygame.CONTROLLERDEVICEADDED):
            self.pad = None

    def read(self, now):
        if not self._open():
            return GamepadState(connected=False)
        p = self.pad

        def ax(a):
            return p.get_axis(a) / 32767.0

        st = GamepadState(
            connected=True,
            lx=ax(pygame.CONTROLLER_AXIS_LEFTX), ly=ax(pygame.CONTROLLER_AXIS_LEFTY),
            rx=ax(pygame.CONTROLLER_AXIS_RIGHTX), ry=ax(pygame.CONTROLLER_AXIS_RIGHTY),
            buttons=frozenset([n for n, b in BUTTONS.items() if p.get_button(b)]
                              + [n for n, a in TRIGGERS.items() if ax(a) > 0.5]),
        )
        if st.buttons - set(PADDLES) or max(abs(st.lx), abs(st.ly), abs(st.rx), abs(st.ry)) > 0.2:
            self.last_activity = now
        return st
