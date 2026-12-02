"""Un *tick* del lazo: estado del mando + estado del enlace → mensajes a enviar. Sin E/S.

- Solo se envía `cmd` mientras se puede mover (deadman, sin e-stop, gate armado, sin otro nodo
  publicando ni la rutina del equipo ocupada; ICD v1.7).
- B recién presionado ⇒ `estop` con `freeze_arm` (congela el brazo, ADR-0007).
- Rampa de aceleración al acelerar y en los cambios normales; cero inmediato al soltar el
  deadman o con e-stop (ADR-0002).
- Al dejar de poder moverse: ceros durante `stop_burst_s` y luego silencio (no bloquear a Nav2).
"""
from . import protocol
from .mapping import to_velocity
from .models import ZERO, VelocityCommand, motion_blocked
from .safety import Safety


def cobot_mode(link):
    """ICD v1.10: en modo BRAZO los sticks mueven el cursor del brazo, no la base."""
    return bool(link.cobot_ctl and link.cobot_ctl.get("mode"))

FREEZE_WINDOW_S = 3.0   # un B presionado sin enlace listo aún congela si el enlace vuelve antes de esto


class SlewRateLimiter:
    def __init__(self, max_rate):
        self.max_rate = max_rate
        self.value = 0.0

    def step(self, target, dt):
        d = max(-self.max_rate * dt, min(self.max_rate * dt, target - self.value))
        self.value += d
        return self.value

    def reset(self):
        self.value = 0.0


class Controller:
    def __init__(self, cfg):
        self.cfg = cfg
        c = cfg.control
        self.safety = Safety()
        self.rx = SlewRateLimiter(c.max_linear_accel)
        self.ry = SlewRateLimiter(c.max_linear_accel)
        self.rw = SlewRateLimiter(c.max_angular_accel)
        self.seq = 0
        self.burst_until = None
        self.output = ZERO
        self._was_allowed = False
        self.estop_sent = None
        self.freeze_at = None          # ROS-15: hora del último B presionado (congelar el brazo)

    def reset_session(self):
        """Nueva sesión SSH: `seq` desde 0 y hay que volver a enviar el estado del e-stop."""
        self.seq = 0
        self.estop_sent = None
        self.burst_until = None
        self._zero_ramps()

    def _zero_ramps(self):
        for r in (self.rx, self.ry, self.rw):
            r.reset()
        self.output = ZERO

    def _cmd(self, v, now):
        m = protocol.cmd(self.seq, v)   # stamp = hora UNIX (ICD §4)
        self.seq += 1
        return m

    def tick(self, gp, link, now, dt):
        out = []
        events = self.safety.update(gp)
        estop_active = self.safety.state == "ESTOP"
        if estop_active:
            link.armed = False        # el puente desarma el gate; hace falta Start para volver
        if "estop_on" in events:
            self.freeze_at = now

        if link.ready:
            if self.estop_sent != estop_active:      # al cambiar y al inicio de cada sesión
                # ROS-15: congelar el brazo solo por un B reciente, no al reenviar tras reconectar
                freeze = (estop_active and self.freeze_at is not None
                          and now - self.freeze_at <= FREEZE_WINDOW_S)
                out.append(protocol.estop(estop_active, freeze_arm=freeze))
                self.estop_sent = estop_active
                self.freeze_at = None
            if "reset" in events and not cobot_mode(link):
                out.append(protocol.arm())        # en modo BRAZO, Start no arma la base (ICD v1.10)

        allowed = (self.safety.motion_allowed and link.ready and link.armed
                   and not motion_blocked(link) and not cobot_mode(link))
        if allowed:
            target = to_velocity(gp, self.cfg)
            self.output = VelocityCommand(self.rx.step(target.vx, dt),
                                          self.ry.step(target.vy, dt),
                                          self.rw.step(target.wz, dt))
            out.append(self._cmd(self.output, now))
            self.burst_until = None
        else:
            if self._was_allowed:
                self._zero_ramps()                    # cero inmediato, sin rampa
                self.burst_until = now + self.cfg.control.stop_burst_s
            if link.ready and self.burst_until is not None and now < self.burst_until:
                out.append(self._cmd(ZERO, now))
            elif self.burst_until is not None and now >= self.burst_until:
                self.burst_until = None               # silencio
        self._was_allowed = allowed
        return out
