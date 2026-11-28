"""Tipos de datos compartidos (sin E/S)."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class GamepadState:
    """Estado lógico del mando. Ejes en [-1, 1] con la convención de SDL
    (arriba = negativo en los sticks); gatillos en [0, 1]."""
    connected: bool = False
    lx: float = 0.0
    ly: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    buttons: frozenset = field(default_factory=frozenset)   # nombres SDL presionados

    def pressed(self, name):
        return name in self.buttons


@dataclass(frozen=True)
class VelocityCommand:
    vx: float = 0.0   # m/s, + adelante
    vy: float = 0.0   # m/s, + izquierda
    wz: float = 0.0   # rad/s, + antihorario

    def is_zero(self):
        return self.vx == 0.0 and self.vy == 0.0 and self.wz == 0.0


ZERO = VelocityCommand()


@dataclass
class LinkStatus:
    """Lo que la Deck sabe del puente en la NUC."""
    connected: bool = False
    ready: bool = False
    armed: bool = False            # `arm_result` exitoso en esta sesión
    gate_state: str | None = None
    motion_enabled: bool | None = None
    other_publishers: int = 0
    dropped: int = 0
    watchdog: bool = False
    last_message: str = ""
    # telemetría (ICD v1.2): velocidad medida y LiDAR reducido, con la hora de llegada (monotónica)
    odom: tuple | None = None          # (vx, vy, wz)
    odom_rx: float | None = None
    scan: list | None = None           # r_cm, 180 sectores en base_link
    scan_rx: float | None = None
    scan_step_deg: int = 2
