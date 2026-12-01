"""Carga y validación de la configuración TOML (RNF-03)."""
from dataclasses import dataclass, field, fields
import tomllib

# Techos de ADR-0003: el código nunca permite más, diga lo que diga el TOML.
CEIL_LINEAR = 0.35
CEIL_ANGULAR = 0.60


@dataclass
class SshConfig:
    host: str = "nuc-tec"
    ros_distro: str = "jazzy"
    ros_domain_id: int = 37
    bridge_path: str = "~/deck_teleop/bridge.py"
    connect_timeout_s: int = 5
    ready_timeout_s: float = 10.0
    reconnect_s: float = 3.0


@dataclass
class ControlConfig:
    rate_hz: float = 20.0
    max_linear: float = 0.20       # m/s (x e y)
    max_angular: float = 0.50      # rad/s
    max_linear_accel: float = 0.5  # m/s²
    max_angular_accel: float = 1.0  # rad/s²
    deadzone: float = 0.12
    expo: float = 0.3
    stop_burst_s: float = 0.5


@dataclass
class UiConfig:
    enabled: bool = True
    keep_awake_s: float = 60.0     # la pantalla no se duerme si el mando se usó hace menos de esto;
                                   # después decide el ahorro de energía del sistema
    radar_range_m: float = 4.0     # alcance mostrado del LiDAR en la pantalla
    walls: bool = True             # dibujar como paredes los tramos rectos del LiDAR
    camera: bool = True            # ICD v1.8: mostrar la cámara del equipo (false con WiFi débil)
    camera_fps: int = 3            # cuadros por segundo con la cámara en grande (1–5)
    camera_fps_mini: int = 2       # cuadros por segundo con la cámara en miniatura (1–5)
    camera_max_w: int = 320        # ancho máximo del cuadro (px) que reduce el puente


@dataclass
class Config:
    ssh: SshConfig = field(default_factory=SshConfig)
    control: ControlConfig = field(default_factory=ControlConfig)
    ui: UiConfig = field(default_factory=UiConfig)


def _fill(cls, data, section):
    known = {f.name: f.type for f in fields(cls)}
    obj = cls()
    for k, v in (data or {}).items():
        if k not in known:
            raise ValueError(f"[{section}] clave desconocida: {k}")
        default = getattr(obj, k)
        if isinstance(default, bool):
            if not isinstance(v, bool):
                raise ValueError(f"[{section}] {k} debe ser booleano")
        elif isinstance(default, (int, float)) and not isinstance(v, (int, float)):
            raise ValueError(f"[{section}] {k} debe ser numérico")
        elif isinstance(default, str) and not isinstance(v, str):
            raise ValueError(f"[{section}] {k} debe ser texto")
        setattr(obj, k, type(default)(v) if not isinstance(default, bool) else v)
    return obj


def validate(cfg):
    c = cfg.control
    for name in ("rate_hz", "max_linear", "max_angular", "max_linear_accel",
                 "max_angular_accel", "stop_burst_s"):
        if getattr(c, name) <= 0:
            raise ValueError(f"[control] {name} debe ser > 0")
    if not 0 <= c.deadzone < 1:
        raise ValueError("[control] deadzone debe estar en [0, 1)")
    if not 0 <= c.expo <= 1:
        raise ValueError("[control] expo debe estar en [0, 1]")
    if cfg.ui.keep_awake_s < 0:
        raise ValueError("[ui] keep_awake_s debe ser >= 0")
    if cfg.ui.radar_range_m <= 0:
        raise ValueError("[ui] radar_range_m debe ser > 0")
    if not 1 <= cfg.ui.camera_fps <= 5 or not 1 <= cfg.ui.camera_fps_mini <= 5:
        raise ValueError("[ui] camera_fps y camera_fps_mini deben estar entre 1 y 5")
    if not 80 <= cfg.ui.camera_max_w <= 1280:
        raise ValueError("[ui] camera_max_w debe estar entre 80 y 1280")
    # saturar a los techos (ADR-0003, regla 1)
    c.max_linear = min(c.max_linear, CEIL_LINEAR)
    c.max_angular = min(c.max_angular, CEIL_ANGULAR)
    return cfg


def from_dict(data):
    data = data or {}
    unknown = set(data) - {"ssh", "control", "ui"}
    if unknown:
        raise ValueError(f"secciones desconocidas: {sorted(unknown)}")
    return validate(Config(ssh=_fill(SshConfig, data.get("ssh"), "ssh"),
                           control=_fill(ControlConfig, data.get("control"), "control"),
                           ui=_fill(UiConfig, data.get("ui"), "ui")))


def load(path):
    if path is None:
        return from_dict({})
    with open(path, "rb") as f:
        return from_dict(tomllib.load(f))
