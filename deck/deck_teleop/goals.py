"""Elegir, validar, confirmar y enviar una meta de Nav2 desde la Deck (ADR-0006 parte B). Sin E/S.

Flujo: tocar el mapa (arrastrar fija el rumbo) → validación local con el mapa → `goal_check` (ruta en
la NUC, sin mover el robot) → ventana de confirmación (A confirma, X cancela; 15 s) → `goal_send`.
La Deck nunca interrumpe a otro cliente: si el puente dice `can_send: false`, no se puede elegir punto.
"""
import math

from . import protocol

ROBOT_RADIUS = 0.41        # m: circunscribe la huella de Nav2 (0.63 × 0.51 con padding)
CONFIRM_TIMEOUT_S = 15.0
CHECK_TIMEOUT_S = 10.0
MSG_HOLD_S = 6.0
DRAG_MIN_M = 0.15          # arrastre mínimo para tomarlo como rumbo


def validate_goal(m, x, y, radius=ROBOT_RADIUS):
    """(ok, motivo): dentro del mapa y libre (ni ocupado ni desconocido) en un círculo de `radius`."""
    res, ox, oy = m["resolution"], m["origin"][0], m["origin"][1]
    w, h, cells = m["width"], m["height"], m["cells"]
    col, fila = int((x - ox) / res), int((y - oy) / res)
    if not (0 <= col < w and 0 <= fila < h):
        return False, "fuera del mapa"
    r = int(math.ceil(radius / res))
    for df in range(-r, r + 1):
        for dc in range(-r, r + 1):
            if df * df + dc * dc > r * r:
                continue
            c, f = col + dc, fila + df
            if not (0 <= c < w and 0 <= f < h):
                return False, "muy cerca del borde del mapa"
            v = cells[f * w + c]
            if v == 100:
                return False, "choca con un obstáculo del mapa"
            if v == 255:
                return False, "zona desconocida del mapa"
    return True, None


class GoalPlanner:
    IDLE, PICKING, CHECKING, CONFIRM, SENDING = "IDLE", "PICKING", "CHECKING", "CONFIRM", "SENDING"

    def __init__(self):
        self.state = self.IDLE
        self.candidate = None      # (x, y, yaw)
        self.valid = None
        self.reason = None
        self.path_m = None
        self.message = None        # (texto, es_error, hasta)
        self.deadline = None
        self._next_id = 1
        self.pending_id = None
        self._down = None

    # ------------------------------------------------------------ toque en el mapa
    def touch_down(self, x, y, can_send, reason, now):
        if self.state in (self.CHECKING, self.CONFIRM, self.SENDING):
            return
        if not can_send:
            self._msg(f"Metas deshabilitadas: {reason or 'no disponible'}", True, now)
            return
        self.state = self.PICKING
        self._down = (x, y)
        self.candidate, self.valid, self.reason = (x, y, 0.0), None, None

    def touch_move(self, x, y):
        if self.state == self.PICKING and self._down:
            dx, dy = x - self._down[0], y - self._down[1]
            if math.hypot(dx, dy) >= DRAG_MIN_M:
                self.candidate = (self._down[0], self._down[1], math.atan2(dy, dx))

    def touch_up(self, x, y, m, pose, now):
        """Termina de elegir. Devuelve el mensaje `goal_check` a enviar, o None."""
        if self.state != self.PICKING or not self._down:
            return None
        self.touch_move(x, y)
        gx, gy, yaw = self.candidate
        if math.hypot(x - gx, y - gy) < DRAG_MIN_M:        # toque sin arrastre: rumbo desde el robot
            yaw = math.atan2(gy - pose[1], gx - pose[0]) if pose else 0.0
            self.candidate = (gx, gy, yaw)
        self._down = None
        ok, motivo = validate_goal(m, gx, gy)
        self.valid, self.reason = ok, motivo
        if not ok:
            self.state = self.IDLE
            self._msg(f"Destino no válido: {motivo}", True, now)
            return None
        self.state, self.pending_id = self.CHECKING, self._new_id()
        self.deadline = now + CHECK_TIMEOUT_S
        return {"v": protocol.SCHEMA_V, "t": "goal_check", "id": self.pending_id,
                "x": round(gx, 3), "y": round(gy, 3), "yaw": round(yaw, 3)}

    # ------------------------------------------------------------ respuestas del puente
    def on_check_result(self, msg, now):
        if self.state != self.CHECKING or msg.get("id") != self.pending_id:
            return
        if msg.get("ok"):
            self.state, self.path_m = self.CONFIRM, msg.get("path_m")
            self.deadline = now + CONFIRM_TIMEOUT_S
        else:
            self.state, self.valid, self.reason = self.IDLE, False, msg.get("reason")
            self._msg(f"Destino no válido: {msg.get('reason')}", True, now)

    def on_goal_result(self, msg, now):
        if self.state != self.SENDING or msg.get("id") != self.pending_id:
            return
        self.state = self.IDLE
        if msg.get("accepted"):
            self._msg("Meta enviada a Nav2", False, now)
            self.candidate = None
        else:
            self._msg(f"Meta rechazada: {msg.get('reason')}", True, now)

    # ------------------------------------------------------------ botones
    def confirm(self, now):
        """A en la ventana de confirmación → `goal_send`."""
        if self.state != self.CONFIRM:
            return None
        gx, gy, yaw = self.candidate
        self.state, self.deadline = self.SENDING, now + CHECK_TIMEOUT_S
        return {"v": protocol.SCHEMA_V, "t": "goal_send", "id": self.pending_id,
                "x": round(gx, 3), "y": round(gy, 3), "yaw": round(yaw, 3)}

    def cancel(self, own_goal_active, now):
        """X: cierra la ventana o descarta el punto; si no hay nada abierto y la meta activa es
        de la Deck, la cancela (`goal_cancel`)."""
        if self.state in (self.PICKING, self.CHECKING, self.CONFIRM):
            self.state, self.candidate = self.IDLE, None
            self._msg("Destino descartado", False, now)
            return None
        if self.state == self.IDLE and own_goal_active:
            self._msg("Cancelando mi meta…", False, now)
            return {"v": protocol.SCHEMA_V, "t": "goal_cancel", "id": self.pending_id or 0}
        return None

    def tick(self, now):
        if self.state in (self.CHECKING, self.CONFIRM, self.SENDING) and self.deadline and now > self.deadline:
            era = self.state
            texto = "Sin confirmar: destino descartado" if era == self.CONFIRM else "Sin respuesta de la NUC"
            self.state, self.candidate = self.IDLE, None
            self._msg(texto, era != self.CONFIRM, now)
        if self.message and now > self.message[2]:
            self.message = None

    def _new_id(self):
        i, self._next_id = self._next_id, self._next_id + 1
        return i

    def _msg(self, texto, error, now):
        self.message = (texto, error, now + MSG_HOLD_S)
