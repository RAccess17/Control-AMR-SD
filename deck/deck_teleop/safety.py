"""Máquina de estados de seguridad (docs/arquitectura.md, ADR-0002). Sin E/S.

Estados: NO_DEADMAN, OK, ESTOP (enclavado), DISCONNECTED (mando perdido).
Botones (nombres SDL): LB = `leftshoulder` (deadman), B = `b` (e-stop), Start = `start` (reset).
"""
DEADMAN = "leftshoulder"
ESTOP_BTN = "b"
RESET_BTN = "start"

NO_DEADMAN = "NO_DEADMAN"
OK = "OK"
ESTOP = "ESTOP"
DISCONNECTED = "DISCONNECTED"


class Safety:
    def __init__(self):
        self.state = NO_DEADMAN
        self._reset_was_down = False

    def update(self, gp):
        """Devuelve la lista de eventos de este tick: "estop_on", "reset"."""
        events = []
        reset_down = gp.pressed(RESET_BTN)
        reset_edge = reset_down and not self._reset_was_down
        self._reset_was_down = reset_down

        if not gp.connected:
            if self.state != ESTOP:
                self.state = DISCONNECTED
            return events
        if gp.pressed(ESTOP_BTN):
            if self.state != ESTOP:
                events.append("estop_on")
            self.state = ESTOP
            return events
        if self.state == ESTOP:
            # solo se libera con Start, con LB y B sueltos
            if reset_edge and not gp.pressed(DEADMAN):
                self.state = NO_DEADMAN
                events.append("reset")
            return events
        if self.state == DISCONNECTED:
            self.state = NO_DEADMAN
        # Start fuera del e-stop también pide armar el gate (p. ej. al inicio de la sesión)
        if reset_edge and not gp.pressed(DEADMAN):
            events.append("reset")
        self.state = OK if gp.pressed(DEADMAN) else NO_DEADMAN
        return events

    @property
    def motion_allowed(self):
        return self.state == OK
