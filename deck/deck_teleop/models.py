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
    # gatillos como botones: "lefttrigger"/"righttrigger" están en `buttons` si pasan de la mitad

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
    other_active: bool | None = None   # ICD v1.7 (ROS-02): otro nodo publicó hace < 1 s; None = puente viejo
    rutina: dict | None = None         # ICD v1.7 (ROS-16): ocupado, paso
    cobot: dict | None = None          # ICD v1.7 (ROS-16): homing, en_trabajo, ocupado, paro_amr, q
    stop_results: dict = field(default_factory=dict)   # ICD v1.7 (ROS-15): target -> (ok, msg, hora)
    camera: dict | None = None         # ICD v1.8: available, on, topic, resized
    image: tuple | None = None         # ICD v1.8: (seq, w, h, jpeg, age_ms)
    image_rx: float | None = None
    joints: tuple | None = None        # ICD v1.9: (q1..q4 en grados, pinza, age_ms)
    joints_rx: float | None = None
    cobot_ctl: dict | None = None      # ICD v1.10: mode, busy, cmd_channel, blocked_reason
    dropped: int = 0
    watchdog: bool = False
    last_message: str = ""
    # telemetría (ICD v1.2): velocidad medida y LiDAR reducido, con la hora de llegada (monotónica)
    odom: tuple | None = None          # (vx, vy, wz)
    odom_rx: float | None = None
    scan: list | None = None           # r_cm, 180 sectores en base_link
    scan_rx: float | None = None
    scan_step_deg: int = 2
    # ICD v1.4: mapa (una vez por sesión), pose en el mapa y batería
    map: dict | None = None            # width, height, resolution, origin, cells (bytes), zones, name
    pose: tuple | None = None          # (x, y, yaw, frame)
    pose_rx: float | None = None
    battery_v: float | None = None
    battery_pct: int | None = None
    battery_level: str | None = None
    # ICD v1.5: meta de Nav2 (solo lectura)
    nav: dict | None = None            # status, goal (x, y, yaw), path [(x, y)], remaining_m, eta_s
    nav_rx: float | None = None


def motion_blocked(link):
    """Los sticks no publican (ROS-02): otro nodo mueve el robot o la rutina del equipo está ocupada.
    Con un puente anterior a la v1.7 (sin `other_active`) se usa el número de publicadores."""
    if link.other_active is None:
        return link.other_publishers > 0
    return bool(link.other_active or (link.rutina and link.rutina.get("ocupado")))
