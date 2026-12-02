"""Modo BRAZO de la Deck (ADR-0005 rev. 2, ICD v1.10 §4.18). Lógica pura, sin E/S ni pygame.

Cada `tick` recibe el mando y el enlace y devuelve los mensajes para el puente. Reglas:
- **Cambio de modo:** View sostenido 1 s sin X (View + X es la salida de la app), con LB suelto,
  sin e-stop y con la base quieta.
- **Cursor:** los sticks mueven el cursor (brazo fantasma); el cursor no mueve nada por sí solo.
- **Deadman:** con LB presionado se envía `cobot_hold` cada 100 ms; al soltarlo, `cobot_stop`.
- **Movimientos con LB:**
  - **A:** ir al cursor; si está lejos, la primera A pide confirmar y la segunda envía con `confirmed`.
  - **D-pad, LT y RT:** pasos cortos desde el TCP actual.
  - **RB sostenido 0.5 s + A / X:** abrir / cerrar la pinza.
- **Puntos:** un botón trasero sostenido 0.5 s guarda el TCP actual. Se eligen en la lista táctil
  (el 0 es la pose de trabajo); X sostenido 1 s borra el elegido.
- **Rearmar:** Start sostenido 1.5 s, sin LB ni B, abre una ventana; A confirma y X cancela.
"""
import json
import math
import os

from . import cobot, protocol

HOLD_PERIOD_S = 0.1
MODE_HOLD_S = 1.0
GRIP_HOLD_S = 0.5
SAVE_HOLD_S = 0.5
DELETE_HOLD_S = 1.0
REARM_HOLD_S = 1.5
CONFIRM_S = 5.0
DEADZONE = 0.15
V_THETA_DEG = 30.0       # °/s del cursor con el stick a fondo
V_LIN_MM = 150.0         # mm/s del cursor (alcance y altura)
JOG_DEG = 2.0
JOG_MM = 10.0
PADDLES = ("paddle1", "paddle2", "paddle3", "paddle4")
TRABAJO = "Pose de trabajo"


POINTS_PATH = os.path.expanduser("~/.config/deck-teleop/puntos.json")


def load_points(path=None):
    """Puntos enseñados guardados en la Deck; lista vacía si no hay o el archivo está mal."""
    try:
        with open(path or POINTS_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return [p for p in d.get("points", []) if isinstance(p, dict) and len(p.get("xyz", [])) == 3]
    except (OSError, ValueError, AttributeError):
        return []


def save_points(points, log=print, path=None):
    path = path or POINTS_PATH
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"frame": "marco 0 del brazo, mm", "points": points}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError as e:
        log(f"no se pudieron guardar los puntos: {e}")


def _dz(v):
    if abs(v) < DEADZONE:
        return 0.0
    return math.copysign((abs(v) - DEADZONE) / (1 - DEADZONE), v)


def girar(xyz, grados):
    """Gira un punto (mm, marco 0) alrededor del eje z del brazo (el giro de q1)."""
    a = math.radians(grados)
    x, y, z = xyz
    return (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a), z)


def radial(xyz, mm):
    """Alarga (o acorta) el alcance horizontal del punto `mm` milímetros."""
    x, y, z = xyz
    r = math.hypot(x, y)
    if r < 1e-6:
        return xyz
    k = max(0.0, r + mm) / r
    return (x * k, y * k, z)


class ArmControl:
    def __init__(self, points=None):
        self.points = list(points or [])     # [{"name", "xyz": [mm]*3, "q": [°]*4}]
        self.selected = None                  # None, 0 = pose de trabajo, i ≥ 1 = points[i - 1]
        self.cursor = None                    # (x, y, z) mm en el marco 0
        self.mode_requested = None            # True/False en espera de arm_mode_result
        self.message = None                   # (texto, tono, hora)
        self.confirm = None                   # ("move", xyz, hora) | ("rearm", None, hora)
        self.next_id = 1
        self.pending = {}                     # id -> descripción, en curso en el puente
        self.points_changed = False
        self._prev = frozenset()
        self._lb_prev = False
        self._last_hold = -1e9
        self._held_since = {}

    def reset_session(self):
        """Sesión SSH nueva: lo que estaba en curso en el puente anterior ya no existe."""
        self.pending.clear()
        self.confirm = None
        self.mode_requested = None
        self.cursor = None
        self._lb_prev = False

    # ------------------------------------------------------------------ utilidades
    def _say(self, text, tone, now):
        self.message = (text, tone, now)

    def _id(self):
        i = self.next_id
        self.next_id += 1
        return i

    def _held(self, gp, name, now):
        """Segundos que lleva sostenido `name` (0 si está suelto)."""
        if gp.pressed(name):
            t0 = self._held_since.setdefault(name, now)
            return now - t0
        self._held_since.pop(name, None)
        return 0.0

    @staticmethod
    def q_now(link):
        if link.joints is not None:
            return list(link.joints[0])
        return None

    def tcp_now(self, link):
        q = self.q_now(link)
        return cobot.tcp_mm(q) if q is not None else None

    def cursor_check(self, link):
        """(ok, motivo, q) del cursor según las mismas reglas que el puente (ROS-19)."""
        if self.cursor is None:
            return False, "sin cursor", None
        return cobot.validar_destino(self.cursor, self.q_now(link), confirmado=True)

    @staticmethod
    def in_mode(link):
        return bool(link.cobot_ctl and link.cobot_ctl.get("mode"))

    @staticmethod
    def busy(link):
        return bool(link.cobot_ctl and link.cobot_ctl.get("busy"))

    # ------------------------------------------------------------------ entrada externa
    def select(self, index, link, now):
        """Toque en la lista: 0 = pose de trabajo; i ≥ 1 = punto guardado (el cursor va ahí)."""
        if index == 0:
            self.selected = 0
        elif 1 <= index <= len(self.points):
            self.selected = index
            self.cursor = tuple(self.points[index - 1]["xyz"])
        self.confirm = None

    def on_mode_result(self, msg, now):
        self.mode_requested = None
        on, ok, reason = msg.get("on"), msg.get("ok"), msg.get("reason")
        if not ok:
            self._say(f"No se puede entrar en modo BRAZO: {reason}", "rojo", now)
        elif not on and reason:
            self._say(f"Fuera del modo BRAZO: {reason}", "ambar", now)
        else:
            self._say("Modo BRAZO" if on else "Modo BASE (Start para armar la base)", "verde", now)
        if not on:
            self.confirm = None

    def on_result(self, msg, now):
        aid, stage = msg.get("id"), msg.get("stage")
        desc = self.pending.get(aid, "orden")
        if stage == "sent":
            self._say(f"{desc}: en curso", "azul", now)
            return
        self.pending.pop(aid, None)
        reason = msg.get("reason") or ""
        if stage == "done" and msg.get("ok"):
            self._say(f"{desc}: listo", "verde", now)
        elif stage == "stopped":
            self._say(f"{desc}: detenido ({reason}). Brazo congelado: Start 1.5 s para rearmar", "rojo", now)
        else:
            self._say(f"{desc}: {reason or 'falló'}", "rojo", now)

    # ------------------------------------------------------------------ lazo
    def tick(self, gp, link, safety_state, now, dt):
        out = []
        if not link.ready:
            self._prev, self._lb_prev = gp.buttons, False
            self._held_since.clear()
            return out
        edge = gp.buttons - self._prev
        self._prev = gp.buttons
        lb = gp.pressed("leftshoulder")
        estop = safety_state == "ESTOP"
        in_mode = self.in_mode(link)
        out += self._mode_switch(gp, link, lb, estop, now)
        if not in_mode:
            self._lb_prev = lb
            self.confirm = None
            return out

        if self.cursor is None:
            self.cursor = self.tcp_now(link)

        # deadman del brazo
        if lb and now - self._last_hold >= HOLD_PERIOD_S - 1e-6:
            out.append(protocol.cobot_hold())
            self._last_hold = now
        if self._lb_prev and not lb:
            out.append(protocol.cobot_stop())
            if self.confirm and self.confirm[0] == "move":
                self.confirm = None
        self._lb_prev = lb

        if self.confirm and now - self.confirm[2] > CONFIRM_S:
            self.confirm = None
        self._move_cursor(gp, link, dt)
        if "rightstick" in edge:
            self.cursor, self.selected = self.tcp_now(link), None
        out += self._save_delete(gp, link, now)
        out += self._rearm(gp, edge, lb, estop, now)
        if lb and not estop:
            out += self._moves(gp, edge, link, now)
        return out

    def _mode_switch(self, gp, link, lb, estop, now):
        t = self._held(gp, "back", now)
        if gp.pressed("x"):
            self._held_since["back"] = now + 1e6          # View + X: salida de la app, nunca cambia de modo
        if gp.pressed("back"):
            if t >= MODE_HOLD_S:
                self._held_since["back"] = now + 1e6      # una vez por pulsación
                if lb or estop:
                    self._say("Para cambiar de modo: suelta LB y libera el paro", "ambar", now)
                    return []
                entrar = not self.in_mode(link)
                if entrar and (link.odom and max(abs(v) for v in link.odom) > 0.02):
                    self._say("Para entrar en modo BRAZO la base debe estar quieta", "ambar", now)
                    return []
                self.mode_requested = entrar
                if entrar:
                    self.cursor, self.selected = self.tcp_now(link), None
                return [protocol.cobot_mode(entrar)]
        return []

    def _move_cursor(self, gp, link, dt):
        if self.cursor is None:
            return
        th, r, z = _dz(-gp.lx) * V_THETA_DEG * dt, _dz(-gp.ly) * V_LIN_MM * dt, _dz(-gp.ry) * V_LIN_MM * dt
        if th == 0 and r == 0 and z == 0:
            return
        nuevo = radial(girar(self.cursor, th), r)
        nuevo = (nuevo[0], nuevo[1], nuevo[2] + z)
        if cobot.ik_mm(nuevo) is not None:                   # el cursor se queda en lo alcanzable
            self.cursor = nuevo
            self.selected = None
            self.confirm = None

    def _send_move(self, xyz, link, now, desc, confirmed=False):
        ok, reason, _ = cobot.validar_destino(xyz, self.q_now(link), confirmed)
        if not ok and reason == "lejos: hay que confirmar":
            self.confirm = ("move", tuple(xyz), now)
            self._say("Destino lejano: A otra vez para confirmar", "ambar", now)
            return []
        if not ok:
            self._say(f"{desc}: {reason}", "rojo", now)
            return []
        aid = self._id()
        self.pending[aid] = desc
        self.confirm = None
        return [protocol.cobot_move(aid, xyz, confirmed)]

    def _action(self, action, desc, now):
        aid = self._id()
        self.pending[aid] = desc
        return [protocol.cobot_action(aid, action)]

    def _moves(self, gp, edge, link, now):
        if self.busy(link) or self.pending:
            return []
        rb_ready = self._held(gp, "rightshoulder", now) >= GRIP_HOLD_S
        if gp.pressed("rightshoulder"):
            if rb_ready and "a" in edge:
                return self._action("pinza_abrir", "Abrir pinza", now)
            if rb_ready and "x" in edge:
                return self._action("pinza_cerrar", "Cerrar pinza", now)
            return []
        if "a" in edge:
            if self.confirm and self.confirm[0] == "move":
                return self._send_move(self.confirm[1], link, now, "Ir al cursor", confirmed=True)
            if self.selected == 0:
                return self._action("trabajo", TRABAJO, now)
            return self._send_move(self.cursor, link, now, "Ir al cursor")
        tcp = self.tcp_now(link)
        if tcp is None:
            return []
        paso = None
        if "dpad_left" in edge:
            paso = girar(tcp, JOG_DEG)
        elif "dpad_right" in edge:
            paso = girar(tcp, -JOG_DEG)
        elif "dpad_up" in edge:
            paso = (tcp[0], tcp[1], tcp[2] + JOG_MM)
        elif "dpad_down" in edge:
            paso = (tcp[0], tcp[1], tcp[2] - JOG_MM)
        elif "righttrigger" in edge:
            paso = radial(tcp, JOG_MM)
        elif "lefttrigger" in edge:
            paso = radial(tcp, -JOG_MM)
        if paso is None:
            return []
        self.cursor, self.selected = paso, None
        return self._send_move(paso, link, now, "Paso corto")

    def _save_delete(self, gp, link, now):
        guardar = any(self._held(gp, p, now) >= SAVE_HOLD_S for p in PADDLES)
        if guardar:
            for p in PADDLES:
                if gp.pressed(p):
                    self._held_since[p] = now + 1e6     # una vez por pulsación
            q = self.q_now(link)
            if q is None:
                self._say("Sin ángulos del brazo: no se guardó", "rojo", now)
            else:
                nombre = f"P{len(self.points) + 1}"
                self.points.append({"name": nombre, "xyz": [round(v, 1) for v in cobot.tcp_mm(q)],
                                    "q": [round(v, 1) for v in q]})
                self.points_changed = True
                self._say(f"Punto {nombre} guardado", "verde", now)
        lb_rb = gp.pressed("leftshoulder") or gp.pressed("rightshoulder")
        if not lb_rb and self._held(gp, "x", now) >= DELETE_HOLD_S and self.selected and self.selected >= 1:
            self._held_since["x"] = now + 1e6
            p = self.points.pop(self.selected - 1)
            self.points_changed = True
            self.selected = None
            self._say(f"Punto {p['name']} borrado", "ambar", now)
        return []

    def _rearm(self, gp, edge, lb, estop, now):
        if self.confirm and self.confirm[0] == "rearm":
            if "a" in edge and not lb:
                self.confirm = None
                return self._action("rearmar", "Rearmar brazo", now)
            if "x" in edge:
                self.confirm = None
                self._say("Rearme cancelado", "gris", now)
            return []
        if lb or estop or gp.pressed("b"):
            self._held_since.pop("start", None)
            return []
        if self._held(gp, "start", now) >= REARM_HOLD_S:
            self._held_since["start"] = now + 1e6
            self.confirm = ("rearm", None, now)
            self._say("¿Rearmar el brazo? Libera el paro de la NXP (no lo mueve). A: sí  X: no", "ambar", now)
        return []
