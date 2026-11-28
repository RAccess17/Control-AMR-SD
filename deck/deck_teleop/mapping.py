"""Ejes del mando → velocidades (sin E/S).

Signos medidos en docs/pruebas/2026-11-27-mando-deck.md (arriba y derecha de SDL → REP-103):
  vx = −ly (stick izq. arriba = adelante)
  vy = −lx (stick izq. derecha = lateral derecha = y negativo)
  wz = −rx (stick der. derecha = giro horario = z negativo)
"""
import math

from .models import VelocityCommand


def shape(v, deadzone, expo):
    """Zona muerta reescalada + curva expo. Entrada y salida en [-1, 1]."""
    if not math.isfinite(v):
        return 0.0
    v = max(-1.0, min(1.0, v))
    a = abs(v)
    if a <= deadzone:
        return 0.0
    a = (a - deadzone) / (1.0 - deadzone)
    a = (1.0 - expo) * a + expo * a ** 3
    return math.copysign(a, v)


def to_velocity(state, cfg):
    c = cfg.control
    return VelocityCommand(
        vx=-shape(state.ly, c.deadzone, c.expo) * c.max_linear,
        vy=-shape(state.lx, c.deadzone, c.expo) * c.max_linear,
        wz=-shape(state.rx, c.deadzone, c.expo) * c.max_angular,
    )
