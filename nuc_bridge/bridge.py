#!/usr/bin/env python3
"""Puente de teleoperación Steam Deck → ROS 2 (lado NUC), según docs/interfaz-teleop.md (ICD v1.10).

Lo lanza la propia sesión SSH de la Deck; vive solo mientras dura la sesión.
- stdin:  líneas JSON de la Deck (`cmd`, `estop`, `arm`).
- stdout: líneas JSON hacia la Deck (`ready`, `arm_result`, `state`).
- stderr: log en texto.

Entra a la cadena del equipo por `/cmd_vel_nav` (Twist), así que todo pasa por su
`motion_safety_gate`. No publica en topics de otros nodos ni toca su configuración.

Estructura: `BridgeCore` es lógica pura (sin ROS, probada con pytest); `main()` la conecta a rclpy.
Dependencias: solo Python estándar + rclpy, geometry_msgs, std_msgs, std_srvs (ROS-07).
"""
import argparse
import base64
import collections
import glob
import json
import math
import os
import queue
import signal
import sys
import threading
import time
import zlib

# ROS-19: cinemática del cobot (copia exacta de deck/deck_teleop/cobot.py, solo matemática), junto a este archivo
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import cobot
except ImportError:          # sin cobot.py no hay control del brazo (el resto funciona igual)
    cobot = None

SCHEMA_V = 2
MAX_LINEAR = 0.35     # m/s, techo bajo los 0.40 del gate (ADR-0003)
MAX_ANGULAR = 0.60    # rad/s, techo bajo los 0.70 del gate (ADR-0003)
WATCHDOG_S = 0.30     # ROS-01: menor que los 0.5 s del gate
EOF_ZERO_S = 0.30     # ROS-04
STATE_PERIOD_S = 1.0
ODOM_PERIOD_S = 0.1   # ROS-11: odom ≤ 10 Hz
SCAN_PERIOD_S = 0.2   # ROS-11: scan ≤ 5 Hz
SCAN_BINS = 360       # sectores de 1° (ICD v1.3; antes 180 de 2°)
LASER_DEFAULT = (0.185, 0.0, math.pi / 2)   # TF base_link -> laser medida el 2026-11-27
ZERO = (0.0, 0.0, 0.0)


def log(msg):
    try:
        print(f"[deck_teleop_bridge] {msg}", file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass   # stderr cerrado (se cayó la sesión SSH): el log no debe tumbar el puente


def _clamp(v, m):
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        return 0.0
    return max(-m, min(m, float(v)))


def saturate(msg):
    """ROS-06: (vx, vy, wz) saturados; el resto de los campos se descarta (queda en cero)."""
    lin = msg.get("linear") or {}
    ang = msg.get("angular") or {}
    return (_clamp(lin.get("x", 0.0), MAX_LINEAR),
            _clamp(lin.get("y", 0.0), MAX_LINEAR),
            _clamp(ang.get("z", 0.0), MAX_ANGULAR))


def is_zero(cmd):
    return all(abs(c) <= 1e-9 for c in cmd)


POSE_PERIOD_S = 0.2   # ROS-12: pose ≤ 5 Hz
SPIN_PER_CYCLE = 20      # callbacks por ciclo: odom, scan, eco de /cmd_vel_nav… no deben atrasarse
FOREIGN_WINDOW_S = 1.0   # ROS-02 (v1.7): otro nodo publicó en /cmd_vel_nav hace menos de esto ⇒ bloquear
OWN_ECHO_S = 1.0         # ROS-02: un mensaje recibido igual a uno propio de hace < esto es nuestro eco
RUTINA_STALE_S = 2.0     # ROS-16: sin /rutina/estado en este tiempo ⇒ desconocido
COBOT_STALE_S = 3.0      # ROS-16: sin /cobot/estado en este tiempo ⇒ desconocido
CAMERA_TOPIC = "/camera/image_transport/compressed"   # ROS-17: lo publica el launch de cámara del equipo (hw03_camera)
CAMERA_FPS_DEFAULT, CAMERA_FPS_MAX = 3, 5
CAMERA_MAX_W_DEFAULT = 320
IMAGE_MAX_BYTES = 80_000
JOINTS_PERIOD_S = 0.2     # ROS-18: cobot_joints ≤ 5 Hz
JOINTS_KEEPALIVE_S = 1.0  # … y al menos 1 Hz aunque no cambie
JOINTS_MIN_DELTA = 0.2    # grados: cambio mínimo para enviar antes del segundo
ARM_HOLD_FRESH_S = 0.30   # ROS-19: cobot_move / cobot_action solo con un cobot_hold más reciente que esto
ARM_HOLD_LOST_S = 0.50    # ROS-19: sin cobot_hold este tiempo con algo propio en curso ⇒ /cobot/detener
ARM_MOVE_TIMEOUT_S = 90.0  # igual que timeout_mover_s de brazo_nxp
ARM_ACTIONS = ("pinza_abrir", "pinza_cerrar", "trabajo", "rearmar")   # lista blanca de servicios
OWN_DONE_GRACE_S = 0.7    # /cobot/estado va a 2 Hz: tras terminar una orden propia, su `ocupado=True` llega atrasado
  # ROS-17: JPEG más grande (sin poder reescalar) ⇒ no se envía
NAV_PERIOD_S = 0.5    # ROS-13: nav ≤ 2 Hz
NAV_PATH_MAX = 60
GOAL_STATUS = {0: None, 1: "ACCEPTED", 2: "EXECUTING", 3: "CANCELING", 4: "SUCCEEDED",
               5: "CANCELED", 6: "ABORTED"}
NAV_ACTIVE = ("ACCEPTED", "EXECUTING", "CANCELING")
# ROS-14: clientes de navigate_to_pose que no cuentan como "otro cliente" (el propio puente e internos de Nav2)
NAV_INTERNAL = {"deck_teleop_bridge", "bt_navigator", "waypoint_follower"}


def nav_block_reason(clients):
    """Texto para mostrar cuando hay otros clientes de Nav2 conectados."""
    if any("optix" in c for c in clients):
        return "Optix conectado"
    if any("rviz" in c for c in clients):
        return "RViz conectado"
    return f"{clients[0]} conectado" if clients else None


def parse_rutina_estado(text):
    """ROS-16: {"ocupado", "paso"} de /rutina/estado (JSON del nodo `rutina`), o None si no se entiende."""
    try:
        d = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(d, dict) or "ocupado" not in d:
        return None
    return {"ocupado": bool(d.get("ocupado")), "paso": str(d.get("paso") or "")[:40]}


def _bool_txt(v):
    return {"True": True, "False": False}.get(v)


def parse_cobot_estado(text):
    """ROS-16: dict de /cobot/estado de `brazo_nxp` ('homing=True … q=[0.0 -27.0 …] ultimo=…'), o None."""
    if not isinstance(text, str) or "homing=" not in text:
        return None
    cuerpo, _, ultimo = text.partition(" ultimo=")
    q = None
    if "q=[" in cuerpo:
        antes, _, resto = cuerpo.partition("q=[")
        qtxt, _, despues = resto.partition("]")
        cuerpo = antes + despues
        try:
            q = [round(float(v), 1) for v in qtxt.split()] or None
        except ValueError:
            q = None
    kv = dict(tok.split("=", 1) for tok in cuerpo.split() if "=" in tok)
    return {"homing": _bool_txt(kv.get("homing")), "en_trabajo": _bool_txt(kv.get("en_trabajo")),
            "ocupado": _bool_txt(kv.get("ocupado")), "paro_amr": _bool_txt(kv.get("paro_amr")),
            "pinza": kv.get("pinza"), "q": q, "ultimo": ultimo.strip()[:60]}


def jpeg_size(data):
    """(ancho, alto) de un JPEG leyendo su marcador SOF, o None si no se encuentra."""
    i, n = 2, len(data)
    if n < 4 or data[0] != 0xFF or data[1] != 0xD8:
        return None
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = (data[i + 2] << 8) | data[i + 3]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h = (data[i + 5] << 8) | data[i + 6]
            w = (data[i + 7] << 8) | data[i + 8]
            return w, h
        i += 2 + seg
    return None


def decimate(points, max_n=NAV_PATH_MAX):
    """Reduce una ruta a ≤ max_n puntos conservando el primero y el último."""
    if len(points) <= max_n:
        return list(points)
    paso = (len(points) - 1) / (max_n - 1)
    return [points[round(i * paso)] for i in range(max_n)]
MAPS_DIR = "~/mapas"


# ============================================================ ROS-12: mapa (solo lectura)
def parse_simple_yaml(text):
    """YAML plano de map_saver (`clave: valor`, listas `[a, b, c]`). Sin dependencias."""
    out = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        if v.startswith("[") and v.endswith("]"):
            out[k] = [float(x) for x in v[1:-1].split(",") if x.strip()]
        else:
            try:
                out[k] = float(v) if any(c in v for c in ".e") or v.lstrip("-").isdigit() else v
            except ValueError:
                out[k] = v
    return out


def parse_pgm(data):
    """PGM binario (P5) → (ancho, alto, maxval, bytes). Admite comentarios en la cabecera."""
    if data[:2] != b"P5":
        raise ValueError("no es PGM P5")
    campos, i = [], 2
    while len(campos) < 3:
        while data[i:i + 1].isspace():
            i += 1
        if data[i:i + 1] == b"#":
            while data[i:i + 1] not in (b"\n", b""):
                i += 1
            continue
        j = i
        while not data[j:j + 1].isspace():
            j += 1
        campos.append(int(data[i:j]))
        i = j
    w, h, maxval = campos
    i += 1                               # un solo espacio en blanco tras maxval
    px = data[i:i + w * h]
    if len(px) != w * h or maxval > 255:
        raise ValueError("PGM incompleto o de 16 bits")
    return w, h, maxval, px


def classify_cells(px, maxval, negate, occ, free):
    """Píxeles → 0 libre / 100 ocupado / 255 desconocido (misma regla que map_server)."""
    out = bytearray(len(px))
    for i, v in enumerate(px):
        p = v / maxval if negate else (maxval - v) / maxval
        out[i] = 100 if p > occ else 0 if p < free else 255
    return bytes(out)


def load_map(yaml_path):
    """Lee un mapa de map_saver. Devuelve dict con las celdas con fila 0 = abajo (ROS)."""
    yaml_path = os.path.expanduser(yaml_path)
    with open(yaml_path) as f:
        meta = parse_simple_yaml(f.read())
    img = os.path.join(os.path.dirname(yaml_path), str(meta["image"]))
    with open(img, "rb") as f:
        w, h, maxval, px = parse_pgm(f.read())
    cells = classify_cells(px, maxval, int(meta.get("negate", 0)),
                           float(meta.get("occupied_thresh", 0.65)), float(meta.get("free_thresh", 0.196)))
    # el PGM va de arriba hacia abajo; ROS (y el ICD) usan fila 0 = abajo
    cells = b"".join(cells[r * w:(r + 1) * w] for r in range(h - 1, -1, -1))
    return {"name": os.path.splitext(os.path.basename(yaml_path))[0], "width": w, "height": h,
            "resolution": float(meta["resolution"]), "origin": list(meta.get("origin", [0, 0, 0]))[:3],
            "cells": cells}


def load_zones(path):
    """Zonas con coordenadas de zonas.yaml del equipo (solo lectura). {} si no hay o falla."""
    try:
        import yaml
        with open(os.path.expanduser(path)) as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return {}
    out = {}
    for name, z in (data.get("zonas") or {}).items():
        if isinstance(z, dict) and all(isinstance(z.get(k), (int, float)) for k in ("x", "y")):
            out[str(name)] = [float(z["x"]), float(z["y"]), float(z.get("yaw_deg") or 0.0)]
    return out


def find_default_map(maps_dir=MAPS_DIR):
    """El .yaml de mapa (con `image:`) modificado más recientemente, o None."""
    cands = []
    for p in glob.glob(os.path.join(os.path.expanduser(maps_dir), "*.yaml")):
        try:
            with open(p) as f:
                if "image:" in f.read():
                    cands.append((os.path.getmtime(p), p))
        except OSError:
            pass
    return max(cands)[1] if cands else None


def map_message(m, zones):
    return {"v": SCHEMA_V, "t": "map", "name": m["name"], "width": m["width"], "height": m["height"],
            "resolution": m["resolution"], "origin": m["origin"],
            "cells": base64.b64encode(zlib.compress(m["cells"], 9)).decode("ascii"), "zones": zones}


def reduce_scan(angle_min, angle_inc, ranges, range_min, range_max, tf=LASER_DEFAULT,
                bins=SCAN_BINS):
    """LaserScan → `bins` distancias (cm) en base_link: el punto más cercano de cada sector.

    `tf` = (tx, ty, yaw) de base_link → laser. Sector i cubre [-180° + i·360/bins, …).
    0 = sin lectura. Puntos fuera de [range_min, range_max] o no finitos se ignoran."""
    tx, ty, yaw = tf
    c, s_ = math.cos(yaw), math.sin(yaw)
    out = [0] * bins
    step = 2 * math.pi / bins
    for i, r in enumerate(ranges):
        if not (isinstance(r, (int, float)) and math.isfinite(r)) or r < range_min or r > range_max:
            continue
        a = angle_min + i * angle_inc
        lx, ly = r * math.cos(a), r * math.sin(a)
        x, y = tx + c * lx - s_ * ly, ty + s_ * lx + c * ly
        k = int((math.atan2(y, x) + math.pi) / step) % bins
        d = int(round(math.hypot(x, y) * 100))
        if d > 0 and (out[k] == 0 or d < out[k]):
            out[k] = d
    return out


class BridgeCore:
    """Lógica del puente, sin E/S. Cada método devuelve una lista de acciones:

    ("publish", (vx, vy, wz))   publicar en el topic de velocidad
    ("call", "arm" | "disarm")  llamar al servicio del gate
    ("stop", "cobot" | "rutina")  ROS-15: llamar a /cobot/detener o /rutina/detener
    ("camera", True | False)    ROS-17: crear / destruir la suscripción a la cámara
    ("arm_cmd", "xyz …")        ROS-19: publicar en /cobot/cmd (solo texto armado aquí, lista blanca)
    ("arm_srv", (id, acción))   ROS-19: llamar a /cobot/<acción> (solo ARM_ACTIONS)
    ("send", dict)              escribir una línea JSON hacia la Deck
    """

    def __init__(self, topic="/cmd_vel_nav", ros_distro="jazzy", ros_domain_id=None, telemetry=True):
        self.topic = topic
        self.ros_distro = ros_distro
        self.ros_domain_id = ros_domain_id
        self.session_armed = False   # la sesión nunca arma sola: hace falta `arm` (ROS-04, ICD 4.3)
        self.estop = False
        self.arm_pending = False
        self.last_seq = -1
        self.last_cmd_rx = None
        self.moving = False          # el último comando publicado no fue cero
        self.dropped = 0
        self.watchdog_fired = False
        self.gate_state = None
        self.motion_enabled = None
        self.other_publishers = 0
        self.last_state_tx = None
        self.telemetry = telemetry
        self.last_odom_tx = None
        self.last_scan_tx = None
        self.last_pose_tx = None
        self.battery_v = None
        self.battery_pct = None
        self.battery_level = None
        self.nav_status = None       # ROS-13
        self.nav_goal = None
        self.nav_path = []
        self.nav_remaining = None
        self.nav_eta = None
        self.nav_dirty = False
        self.last_nav_tx = None
        self.nav_available = False   # ROS-14
        self.nav_clients = []
        self.own_uuids = set()
        self.own_active = False
        self.foreign_active = False
        self.own_sent = collections.deque()   # ROS-02: (hora, cmd) publicados por el puente
        self.foreign_rx = None                 # última vez que otro nodo publicó en el topic
        self.other_active = False
        self.rutina = None                     # ROS-16
        self.rutina_rx = None
        self.cobot = None
        self.cobot_rx = None
        self.camera_on = False                 # ROS-17
        self.camera_fps = CAMERA_FPS_DEFAULT
        self.camera_max_w = CAMERA_MAX_W_DEFAULT
        self.camera_available = False
        self.camera_topic = CAMERA_TOPIC
        self.camera_resized = False
        self.last_image_tx = None
        self.image_seq = 0
        self.last_joints_tx = None             # ROS-18
        self.last_joints_q = None
        self.q_now = None                      # ROS-19: últimos q1..q4 (grados), aunque no se envíen
        self.arm_mode = False                  # ROS-19
        self.arm_busy = None                   # {"id", "kind": "move"|"action", "what", "t"}
        self.last_hold = None
        self.cmd_channel = False               # /cobot/cmd tiene suscriptor (permitir_cmd_texto)
        self.own_done_t = None                 # cuándo terminó la última orden propia del brazo

    # ------------------------------------------------------------ salida inicial
    def ready(self):
        return [("send", {"v": SCHEMA_V, "t": "ready", "ros_distro": self.ros_distro,
                          "ros_domain_id": self.ros_domain_id, "topic": self.topic,
                          "msg_type": "geometry_msgs/msg/Twist", "gate_state": self.gate_state,
                          "other_publishers": self.other_publishers,
                          "other_active": self.other_active})]

    # ------------------------------------------------------------ entrada
    @staticmethod
    def parse(line):
        """dict válido o None (ROS-05: JSON inválido, `v` o `t` desconocidos)."""
        try:
            msg = json.loads(line)
        except (ValueError, TypeError):
            log(f"descartado (JSON inválido): {line[:80]!r}")
            return None
        if not isinstance(msg, dict) or msg.get("v") != SCHEMA_V:
            log(f"descartado (v desconocido): {str(line)[:80]!r}")
            return None
        if msg.get("t") not in ("cmd", "estop", "arm", "goal_check", "goal_send", "goal_cancel",
                                "camera", "cobot_mode", "cobot_hold", "cobot_stop", "cobot_move",
                                "cobot_action"):
            log(f"descartado (t desconocido): {str(line)[:80]!r}")
            return None
        return msg

    def process_lines(self, lines, now):
        """Procesa todo lo que llegó en este ciclo. Anti-atraso: de los `cmd` solo se aplica
        el de mayor `seq`; `estop` y `arm` se aplican todos, en orden."""
        actions = []
        best = None
        for line in lines:
            msg = self.parse(line)
            if msg is None:
                continue
            if msg["t"] == "cmd":
                seq = msg.get("seq")
                if not isinstance(seq, int):
                    log("descartado (cmd sin seq entero)")
                    continue
                if best is not None:
                    self.dropped += 1
                    if seq <= best.get("seq", -1):
                        continue
                best = msg
            elif msg["t"] == "estop":
                actions += self.on_estop(bool(msg.get("active")), msg.get("freeze_arm") is True)
            elif msg["t"] == "arm":
                actions += self.on_arm()
            elif msg["t"].startswith("goal_"):
                actions += self.on_goal_msg(msg)
            elif msg["t"] == "camera":
                actions += self.on_camera(msg)
            elif msg["t"].startswith("cobot_"):
                actions += self.on_arm_msg(msg, now)
        if best is not None:
            actions += self.on_cmd(best, now)
        return actions

    def on_cmd(self, msg, now):
        seq = msg["seq"]
        if seq <= self.last_seq:
            self.dropped += 1          # atrasado respecto a lo ya aplicado
            return []
        self.last_seq = seq
        self.last_cmd_rx = now
        self.watchdog_fired = False
        if self.estop or not self.session_armed or self.motion_blocked or self.arm_mode:
            return []
        cmd = saturate(msg)
        self.moving = not is_zero(cmd)
        return [("publish", cmd)]

    def on_estop(self, active, freeze_arm=False):
        if active:
            was = self.estop
            self.estop = True
            self.session_armed = False
            self.moving = False
            acts = [("publish", ZERO)]
            if not was:
                acts.append(("call", "disarm"))     # seguridad: desarma aunque la meta sea ajena
            if freeze_arm:                          # ROS-15: solo con un B nuevo (no al reconectar)
                acts.append(("stop", "cobot"))      # congela y sostiene; nunca suelta el brazo
                if self.rutina_busy:
                    acts.append(("stop", "rutina"))
            if self.own_active:
                acts.append(("nav_cancel_own", None))  # solo cancela la meta propia (ROS-14)
            if self.arm_busy is not None:
                acts += self._stop_own("paro B", call=not freeze_arm)
            return acts
        self.estop = False        # liberar el e-stop no arma: hace falta `arm`
        return []

    def on_arm(self):
        if self.arm_mode:
            return [("send", {"v": SCHEMA_V, "t": "arm_result", "success": False,
                              "message": "Modo BRAZO: sal del modo antes de armar la base"})]
        if self.arm_pending:
            return []
        self.estop = False
        self.arm_pending = True
        self.moving = False
        return [("publish", ZERO), ("call", "arm")]

    def on_arm_result(self, success, message):
        self.arm_pending = False
        self.session_armed = bool(success)
        acts = []
        if success:
            acts.append(("publish", ZERO))   # el gate exige un comando neutral tras armar
        acts.append(("send", {"v": SCHEMA_V, "t": "arm_result", "success": bool(success),
                              "message": str(message)}))
        return acts

    def on_stop_result(self, target, success, message):
        """ROS-15: respuesta de /cobot/detener o /rutina/detener."""
        return [("send", {"v": SCHEMA_V, "t": "stop_result", "target": target,
                          "success": bool(success), "message": str(message)})]

    # ------------------------------------------------------------ cámara (ROS-17)
    def on_camera(self, msg):
        on = msg.get("on") is True
        try:
            fps = int(msg.get("fps", CAMERA_FPS_DEFAULT))
        except (TypeError, ValueError):
            fps = CAMERA_FPS_DEFAULT
        try:
            max_w = int(msg.get("max_w", CAMERA_MAX_W_DEFAULT))
        except (TypeError, ValueError):
            max_w = CAMERA_MAX_W_DEFAULT
        self.camera_fps = max(1, min(CAMERA_FPS_MAX, fps))
        self.camera_max_w = max(80, min(1280, max_w))
        if on == self.camera_on:
            return []
        self.camera_on = on
        self.last_image_tx = None
        return [("camera", on)]

    def frame_due(self, now):
        """¿Toca enviar un cuadro? Solo con la cámara pedida y a ≤ `camera_fps`."""
        if not self.camera_on:
            return False
        return self.last_image_tx is None or now - self.last_image_tx >= 1.0 / self.camera_fps - 1e-3

    def image_msg(self, b64, w, h, age_ms, now):
        self.last_image_tx = now
        self.image_seq += 1
        return {"v": SCHEMA_V, "t": "image", "seq": self.image_seq, "w": int(w), "h": int(h),
                "fmt": "jpeg", "age_ms": int(age_ms), "data": b64}

    # ------------------------------------------------------------ ángulos del cobot (ROS-18)
    def on_joints(self, q_deg, age_ms, now):
        """q1..q4 en grados de /cobot/joint_states → `cobot_joints` (≤ 5 Hz; 1 Hz si no cambia)."""
        if len(q_deg) != 4 or not all(math.isfinite(v) for v in q_deg):
            return []
        self.q_now = [float(v) for v in q_deg]
        if not self.telemetry:
            return []
        q = [round(float(v), 1) for v in q_deg]
        if self.last_joints_tx is not None:
            dt = now - self.last_joints_tx
            if dt < JOINTS_PERIOD_S:
                return []
            cambio = max(abs(a - b) for a, b in zip(q, self.last_joints_q))
            if cambio < JOINTS_MIN_DELTA and dt < JOINTS_KEEPALIVE_S:
                return []
        self.last_joints_tx, self.last_joints_q = now, q
        pinza = self.cobot.get("pinza") if self.cobot else None
        if pinza in ("None", "?", ""):
            pinza = None
        return [("send", {"v": SCHEMA_V, "t": "cobot_joints", "q": q, "pinza": pinza,
                          "age_ms": int(max(0.0, age_ms))})]

    # ------------------------------------------------------------ convivencia (ROS-02 v1.7)
    def note_published(self, cmd, now):
        """Registra un comando propio para no confundir su eco con otro nodo."""
        self.own_sent.append((now, tuple(round(c, 6) for c in cmd)))
        while len(self.own_sent) > 200:
            self.own_sent.popleft()

    def on_topic_cmd(self, cmd, now):
        """Mensaje recibido en /cmd_vel_nav: si no es eco de uno propio, otro nodo está publicando."""
        while self.own_sent and now - self.own_sent[0][0] > OWN_ECHO_S:
            self.own_sent.popleft()
        key = tuple(round(c, 6) for c in cmd)
        for i, (_, c) in enumerate(self.own_sent):
            if c == key:
                del self.own_sent[i]
                return
        self.foreign_rx = now
        self.other_active = True

    def update_activity(self, now):
        self.other_active = self.foreign_rx is not None and now - self.foreign_rx < FOREIGN_WINDOW_S
        if self.rutina is not None and now - self.rutina_rx > RUTINA_STALE_S:
            self.rutina = None
            self.nav_dirty = True
        if self.cobot is not None and now - self.cobot_rx > COBOT_STALE_S:
            self.cobot = None

    @property
    def rutina_busy(self):
        return bool(self.rutina and self.rutina.get("ocupado"))

    @property
    def motion_blocked(self):
        """Los sticks no publican: otro nodo mueve el robot o la rutina del equipo está ocupada."""
        return self.other_active or self.rutina_busy

    # ------------------------------------------------------------ rutina y brazo (ROS-16)
    def on_rutina_estado(self, text, now):
        r = parse_rutina_estado(text)
        if r is None:
            return
        if self.rutina is None or r["ocupado"] != self.rutina["ocupado"] or r["paso"] != self.rutina["paso"]:
            self.nav_dirty = True
        self.rutina, self.rutina_rx = r, now

    def on_cobot_estado(self, text, now):
        c = parse_cobot_estado(text)
        if c is not None:
            # ROS-19: el `ocupado` de nuestra propia orden recién terminada llega atrasado (2 Hz): no cuenta
            if (c.get("ocupado") and self.arm_busy is None and self.own_done_t is not None
                    and now - self.own_done_t < OWN_DONE_GRACE_S):
                c["ocupado"] = False
            self.cobot, self.cobot_rx = c, now

    def _own_done(self, now):
        self.own_done_t = now
        if self.cobot is not None:
            self.cobot["ocupado"] = False      # brazo_nxp libera la operación al responder

    # ------------------------------------------------------------ periódico
    def tick(self, now):
        acts = []
        self.update_activity(now)
        # ROS-01: watchdog
        if (self.moving and self.last_cmd_rx is not None
                and now - self.last_cmd_rx > WATCHDOG_S):
            self.moving = False
            self.watchdog_fired = True
            acts.append(("publish", ZERO))
            log("watchdog: sin cmd en %.0f ms -> cero" % (WATCHDOG_S * 1000))
        # ROS-02: si otro nodo empieza a publicar (o la rutina se ocupa) en pleno movimiento, parar
        if self.moving and self.motion_blocked:
            self.moving = False
            acts.append(("publish", ZERO))
            log("otro nodo publica en el topic o la rutina está ocupada -> cero y sin publicar")
        acts += self.arm_tick(now)
        if self.last_state_tx is None or now - self.last_state_tx >= STATE_PERIOD_S:
            self.last_state_tx = now
            acts.append(("send", self.state_msg()))
        return acts

    def state_msg(self):
        return {"v": SCHEMA_V, "t": "state", "last_seq": self.last_seq, "estop": self.estop,
                "watchdog": self.watchdog_fired, "dropped": self.dropped,
                "gate_state": self.gate_state, "motion_enabled": self.motion_enabled,
                "other_publishers": self.other_publishers, "session_armed": self.session_armed,
                "battery_v": self.battery_v, "battery_pct": self.battery_pct,
                "battery_level": self.battery_level, "other_active": self.other_active,
                "rutina": self.rutina,
                "cobot": None if self.cobot is None else {k: self.cobot[k] for k in
                                                          ("homing", "en_trabajo", "ocupado",
                                                           "paro_amr", "q")},
                "camera": {"available": self.camera_available, "on": self.camera_on,
                           "topic": self.camera_topic, "resized": self.camera_resized},
                "cobot_ctl": {"mode": self.arm_mode, "busy": self.arm_busy is not None,
                        "cmd_channel": self.cmd_channel,
                        "blocked_reason": self.arm_block_reason(entering=not self.arm_mode)}}

    def on_battery(self, voltage, fraction):
        ok = isinstance(voltage, (int, float)) and math.isfinite(voltage) and voltage > 0
        self.battery_v = round(float(voltage), 2) if ok else None
        okp = ok and isinstance(fraction, (int, float)) and math.isfinite(fraction)
        self.battery_pct = int(round(max(0.0, min(1.0, fraction)) * 100)) if okp else None

    # ------------------------------------------------------------ meta de Nav2 (ROS-13)
    def on_plan(self, poses):
        """poses: [(x, y, yaw), …] de /plan (marco map)."""
        self.nav_path = [[round(x, 2), round(y, 2)] for x, y, _ in decimate(poses)]
        self.nav_goal = [round(v, 3) for v in poses[-1]] if poses else None
        self.nav_dirty = True

    def on_nav_status(self, code):
        st = GOAL_STATUS.get(int(code))
        if st != self.nav_status:
            self.nav_status = st
            if st not in NAV_ACTIVE:
                self.nav_remaining = self.nav_eta = None
            self.nav_dirty = True

    def on_nav_statuses(self, entries):
        """entries: [(uuid_bytes, código, (sec, nsec)), …] de /navigate_to_pose/_action/status."""
        if not entries:
            return
        ult = max(entries, key=lambda e: e[2])
        self.on_nav_status(ult[1])
        activos = [e for e in entries if GOAL_STATUS.get(int(e[1])) in NAV_ACTIVE]
        own = any(e[0] in self.own_uuids for e in activos)
        foreign = any(e[0] not in self.own_uuids for e in activos)
        if (own, foreign) != (self.own_active, self.foreign_active):
            self.own_active, self.foreign_active = own, foreign
            self.nav_dirty = True

    def set_nav_clients(self, names, available):
        names = sorted(n for n in names if n not in NAV_INTERNAL)
        if names != self.nav_clients or bool(available) != self.nav_available:
            self.nav_clients, self.nav_available = names, bool(available)
            self.nav_dirty = True

    def can_send(self):
        """(puede, motivo): la Deck solo manda metas si nadie más está usando Nav2 (ADR-0006).
        La rutina del equipo siempre es cliente: solo bloquea ocupada o sin estado (ROS-14 v1.7)."""
        if not self.nav_available:
            return False, "Nav2 no disponible (¿corre navegacion.launch.py?)"
        if self.rutina_busy:
            paso = self.rutina.get("paso")
            return False, f"rutina ocupada ({paso})" if paso else "rutina ocupada"
        otros = [c for c in self.nav_clients if c != "rutina"]
        if otros:
            return False, nav_block_reason(otros)
        if "rutina" in self.nav_clients and self.rutina is None:
            return False, "rutina sin estado"
        if self.foreign_active:
            return False, "meta de otro cliente en curso"
        return True, None

    def on_goal_msg(self, msg):
        t, gid = msg["t"], msg.get("id")
        if t == "goal_cancel":
            return [("nav_cancel_own", None)] if self.own_active else []
        res_t = "goal_check_result" if t == "goal_check" else "goal_result"
        try:
            x, y, yaw = (float(msg[k]) for k in ("x", "y", "yaw"))
            if not all(math.isfinite(v) for v in (x, y, yaw)):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            return [("send", self._goal_reply(res_t, gid, False, "coordenadas inválidas"))]
        ok, motivo = self.can_send()
        if not ok:
            return [("send", self._goal_reply(res_t, gid, False, motivo))]
        return [("nav_check" if t == "goal_check" else "nav_send", {"id": gid, "x": x, "y": y, "yaw": yaw})]

    @staticmethod
    def _goal_reply(t, gid, ok, reason, path_m=None):
        if t == "goal_check_result":
            return {"v": SCHEMA_V, "t": t, "id": gid, "ok": ok, "reason": reason, "path_m": path_m}
        return {"v": SCHEMA_V, "t": t, "id": gid, "accepted": ok, "reason": reason}

    def on_nav_feedback(self, remaining_m, eta_s):
        self.nav_remaining = round(float(remaining_m), 2) if math.isfinite(remaining_m) else None
        self.nav_eta = int(round(eta_s)) if math.isfinite(eta_s) else None
        self.nav_dirty = True

    def nav_tick(self, now):
        if not self.telemetry or (not self.nav_available and not self.nav_clients
                                  and self.nav_status is None and self.nav_goal is None):
            return []
        activo = self.nav_status in NAV_ACTIVE
        vencido = self.last_nav_tx is None or now - self.last_nav_tx >= NAV_PERIOD_S
        if not vencido or not (self.nav_dirty or activo):
            return []
        self.last_nav_tx = now
        self.nav_dirty = False
        puede, motivo = self.can_send()
        owner = "deck" if self.own_active else "other" if self.foreign_active else None
        return [("send", {"v": SCHEMA_V, "t": "nav", "status": self.nav_status, "goal": self.nav_goal,
                          "path": self.nav_path, "remaining_m": self.nav_remaining,
                          "eta_s": self.nav_eta, "owner": owner, "can_send": puede,
                          "blocked_reason": motivo, "clients": self.nav_clients})]

    def on_pose(self, x, y, yaw, frame, now):
        if not self.telemetry or (self.last_pose_tx is not None
                                  and now - self.last_pose_tx < POSE_PERIOD_S):
            return []
        self.last_pose_tx = now
        return [("send", {"v": SCHEMA_V, "t": "pose", "x": round(x, 3), "y": round(y, 3),
                          "yaw": round(yaw, 3), "frame": frame})]

    # ------------------------------------------------------------ telemetría (ROS-11)
    def on_odom(self, vx, vy, wz, now):
        if not self.telemetry or (self.last_odom_tx is not None
                                  and now - self.last_odom_tx < ODOM_PERIOD_S):
            return []
        self.last_odom_tx = now
        return [("send", {"v": SCHEMA_V, "t": "odom", "vx": round(vx, 3), "vy": round(vy, 3),
                          "wz": round(wz, 3)})]

    def on_scan(self, r_cm, max_m, now):
        if not self.telemetry or (self.last_scan_tx is not None
                                  and now - self.last_scan_tx < SCAN_PERIOD_S):
            return []
        self.last_scan_tx = now
        return [("send", {"v": SCHEMA_V, "t": "scan", "frame": "base_link", "angle_min_deg": -180,
                          "step_deg": 360 // len(r_cm), "r_cm": r_cm, "max_m": round(max_m, 1)})]

    # ------------------------------------------------------------ control del cobot (ROS-19)
    def arm_block_reason(self, entering=True):
        """Por qué no se puede entrar (o seguir) en modo BRAZO; None si se puede."""
        if cobot is None:
            return "falta cobot.py junto al puente"
        c = self.cobot
        if c is None:
            return "sin estado del brazo (¿corre brazo_nxp?)"
        if c.get("homing") is not True:
            return "brazo sin homing"
        if c.get("paro_amr"):
            return "paro del AMR activo"
        if entering and c.get("ocupado"):
            return "brazo ocupado"
        if self.rutina_busy:
            return "rutina ocupada"
        if self.own_active or self.foreign_active:
            return "meta de Nav2 activa"
        if any("optix" in n for n in self.nav_clients):
            return "Optix conectado"
        if not self.cmd_channel:
            return "brazo_nxp sin permitir_cmd_texto"
        if entering and (self.moving or self.other_active):
            return "la base se está moviendo"
        return None

    def _arm_result(self, aid, stage, ok, reason=None, lines=()):
        return [("send", {"v": SCHEMA_V, "t": "cobot_result", "id": aid, "stage": stage, "ok": bool(ok),
                          "reason": reason, "lines": [str(x)[:120] for x in list(lines)[-6:]]})]

    def _mode_result(self, ok, reason=None):
        return [("send", {"v": SCHEMA_V, "t": "cobot_mode_result", "on": self.arm_mode, "ok": bool(ok),
                          "reason": reason})]

    def _stop_own(self, reason, call=True):
        """Congela el brazo si hay un movimiento o acción de la Deck en curso."""
        if self.arm_busy is None:
            return []
        b, self.arm_busy = self.arm_busy, None
        if b["what"] == "rearmar":       # rearmar no mueve nada: no hay que congelar
            return self._arm_result(b["id"], "stopped", False, reason)
        log(f"brazo: {reason} con {b['what']} en curso -> /cobot/detener")
        return ([("stop", "cobot")] if call else []) + self._arm_result(b["id"], "stopped", False, reason)

    def on_arm_msg(self, msg, now):
        t = msg["t"]
        if t == "cobot_hold":
            self.last_hold = now
            return []
        if t == "cobot_stop":
            self.last_hold = None
            return self._stop_own("deadman suelto")
        if t == "cobot_mode":
            return self.on_arm_mode(msg.get("on") is True)
        aid = msg.get("id")
        if not isinstance(aid, int):
            log(f"descartado ({t} sin id entero)")
            return []
        if not self.arm_mode:
            return self._arm_result(aid, "rejected", False, "no está en modo BRAZO")
        if self.arm_busy is not None:
            return self._arm_result(aid, "rejected", False, "otra orden del brazo en curso")
        if self.estop:
            return self._arm_result(aid, "rejected", False, "paro B enclavado (Start lo libera)")
        if t == "cobot_action":
            return self.on_arm_action(aid, msg.get("action"), now)
        return self.on_arm_move(aid, msg, now)

    def _hold_fresh(self, now):
        return self.last_hold is not None and now - self.last_hold <= ARM_HOLD_FRESH_S

    def on_arm_mode(self, on):
        if not on:
            acts = self._stop_own("salida del modo BRAZO")
            self.arm_mode = False
            return acts + self._mode_result(True)
        if self.arm_mode:
            return self._mode_result(True)
        reason = self.arm_block_reason(entering=True)
        if reason:
            return self._mode_result(False, reason)
        self.arm_mode = True
        self.moving = False
        self.session_armed = False          # la base queda desarmada; volver a ella pide Start
        log("modo BRAZO: base en cero y desarmada")
        return [("publish", ZERO), ("call", "disarm")] + self._mode_result(True)

    def on_arm_move(self, aid, msg, now):
        if not self._hold_fresh(now):
            return self._arm_result(aid, "rejected", False, "deadman (LB) suelto")
        if self.q_now is None:
            return self._arm_result(aid, "rejected", False, "sin ángulos del brazo")
        ok, reason, _ = cobot.validar_destino(msg.get("xyz"), self.q_now, msg.get("confirmed") is True)
        if not ok:
            return self._arm_result(aid, "rejected", False, reason)
        if self.cobot and self.cobot.get("ocupado"):
            return self._arm_result(aid, "rejected", False, "brazo ocupado")
        x, y, z = (float(v) for v in msg["xyz"])
        texto = "xyz %.1f %.1f %.1f" % (x, y, z)        # lista blanca: único texto que se publica
        self.arm_busy = {"id": aid, "kind": "move", "what": texto, "t": now}
        log(f"brazo: {texto}")
        return [("arm_cmd", texto)] + self._arm_result(aid, "sent", True)

    def on_arm_action(self, aid, action, now):
        if action not in ARM_ACTIONS:
            return self._arm_result(aid, "rejected", False, "acción no permitida")
        if action == "rearmar":
            c = self.cobot or {}
            if c.get("paro_amr"):
                return self._arm_result(aid, "rejected", False, "paro del AMR activo")
            if self.rutina_busy:
                return self._arm_result(aid, "rejected", False, "rutina ocupada")
        else:
            if not self._hold_fresh(now):
                return self._arm_result(aid, "rejected", False, "deadman (LB) suelto")
            if self.cobot and self.cobot.get("ocupado"):
                return self._arm_result(aid, "rejected", False, "brazo ocupado")
        self.arm_busy = {"id": aid, "kind": "action", "what": action, "t": now}
        log(f"brazo: servicio {action}")
        return [("arm_srv", (aid, action))] + self._arm_result(aid, "sent", True)

    def on_arm_srv_result(self, aid, ok, message, now=None):
        b = self.arm_busy
        if b is None or b["id"] != aid:
            return []                    # ya se había detenido: se ignora
        self.arm_busy = None
        if now is not None:
            self._own_done(now)
        return self._arm_result(aid, "done", ok, None if ok else str(message)[:120], [message])

    def on_cobot_respuesta(self, text, now):
        """JSON de /cobot/respuesta; solo cuenta el de nuestro propio comando (mismo texto, posterior)."""
        b = self.arm_busy
        if b is None or b["kind"] != "move":
            return []
        try:
            d = json.loads(text)
        except (ValueError, TypeError):
            return []
        if not isinstance(d, dict) or d.get("cmd") != b["what"] or now < b["t"]:
            return []
        self.arm_busy = None
        self._own_done(now)
        lineas = d.get("lineas") if isinstance(d.get("lineas"), list) else []
        ok = d.get("ok") is True
        return self._arm_result(b["id"], "done", ok, None if ok else "la NXP no lo completó", lineas)

    def arm_tick(self, now):
        acts = []
        if self.arm_mode:
            reason = self.arm_block_reason(entering=False)
            if reason:
                acts += self._stop_own(reason)
                self.arm_mode = False
                log(f"modo BRAZO terminado: {reason}")
                acts += self._mode_result(True, reason)
        b = self.arm_busy
        if b is not None and b["what"] != "rearmar":
            if self.last_hold is None or now - self.last_hold > ARM_HOLD_LOST_S:
                acts += self._stop_own("sin deadman (cobot_hold)")
            elif now - b["t"] > ARM_MOVE_TIMEOUT_S:
                self.arm_busy = None
                acts += [("stop", "cobot")] + self._arm_result(b["id"], "timeout", False, "sin respuesta en 90 s")
        return acts

    def on_eof(self):
        """ROS-04: el que llama publica cero durante EOF_ZERO_S y termina."""
        self.moving = False
        self.camera_on = False
        acts = [("publish", ZERO)]
        if self.arm_busy is not None:              # ROS-19: algo propio en curso ⇒ congelar
            acts += self._stop_own("sesión cerrada")
        self.arm_mode = False
        if self.own_active:
            acts.append(("nav_cancel_own", None))
        return acts


# ============================================================ ROS-10: una sola sesión
MARKER = "deck_teleop/bridge.py"


def find_stale_bridges(procs, self_pid, uid, ancestors=()):
    """PIDs de otros puentes de este proyecto del mismo usuario.

    `procs`: iterable de (pid, uid, argv). Solo cuenta procesos Python cuyo argumento es
    exactamente este script (…/deck_teleop/bridge.py); nunca el propio ni sus ancestros
    (el shell de la sesión actual también menciona la ruta)."""
    out = []
    for pid, puid, argv in procs:
        if pid == self_pid or pid in ancestors or puid != uid or not argv:
            continue
        if not os.path.basename(argv[0]).startswith("python"):
            continue
        if any(a.endswith(MARKER) for a in argv[1:]):
            out.append(pid)
    return out


def _read_procs():
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/cmdline", "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
            uid = os.stat(f"/proc/{d}").st_uid
        except OSError:
            continue
        yield int(d), uid, argv


def _ancestors(pid):
    out = set()
    while pid > 1:
        try:
            with open(f"/proc/{pid}/stat") as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        out.add(pid)
    return out


def close_stale_bridges(timeout_s=2.0):
    """ROS-10: SIGTERM a los puentes viejos (publican cero y salen); SIGKILL si no salen."""
    import signal as _signal
    me = os.getpid()
    stale = find_stale_bridges(_read_procs(), me, os.getuid(), _ancestors(me))
    if not stale:
        return []
    log(f"ROS-10: cerrando puentes anteriores {stale}")
    for pid in stale:
        try:
            os.kill(pid, _signal.SIGTERM)
        except OSError:
            pass
    t_end = time.monotonic() + timeout_s
    vivos = list(stale)
    while vivos and time.monotonic() < t_end:
        time.sleep(0.1)
        vivos = [p for p in vivos if os.path.exists(f"/proc/{p}")]
    for pid in vivos:
        log(f"ROS-10: {pid} no salió, SIGKILL")
        try:
            os.kill(pid, _signal.SIGKILL)
        except OSError:
            pass
    return stale


# ============================================================ ROS 2
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--topic", default="/cmd_vel_nav")
    ap.add_argument("--arm-service", default="/tlaloc/arm_motion")
    ap.add_argument("--disarm-service", default="/tlaloc/disarm_motion")
    ap.add_argument("--state-topic", default="/tlaloc/motion_state")
    ap.add_argument("--enabled-topic", default="/tlaloc/motion_enabled")
    ap.add_argument("--rate-hz", type=float, default=50.0)
    ap.add_argument("--no-telemetry", action="store_true", help="no enviar odom/scan (ROS-11)")
    ap.add_argument("--odom-topic", default="/odom")
    ap.add_argument("--scan-topic", default="/scan")
    ap.add_argument("--map", default=None, help="yaml del mapa (por defecto el más reciente de ~/mapas)")
    ap.add_argument("--zones", default=MAPS_DIR + "/zonas.yaml")
    ap.add_argument("--cobot-stop-service", default="/cobot/detener")     # ROS-15
    ap.add_argument("--rutina-stop-service", default="/rutina/detener")   # ROS-15
    ap.add_argument("--rutina-topic", default="/rutina/estado")           # ROS-16
    ap.add_argument("--cobot-topic", default="/cobot/estado")             # ROS-16
    ap.add_argument("--camera-topic", default=CAMERA_TOPIC)               # ROS-17
    ap.add_argument("--cobot-cmd-topic", default="/cobot/cmd")            # ROS-19
    ap.add_argument("--cobot-resp-topic", default="/cobot/respuesta")     # ROS-19
    ap.add_argument("--camera-raw", action="store_true",
                    help="solo pruebas: usar /camera/image_raw si no hay topic comprimido (carga la NUC)")
    args = ap.parse_args(argv)

    close_stale_bridges()      # ROS-10, antes de crear el publicador

    import rclpy
    from geometry_msgs.msg import Twist
    from std_msgs.msg import Bool, String
    from std_srvs.srv import Trigger

    rclpy.init()
    try:
        node = rclpy.create_node("deck_teleop_bridge")   # ROS-09: nombre propio
    except Exception as e:      # p. ej. SIGTERM de otro puente (ROS-10) durante el arranque
        log(f"no se pudo crear el nodo ({e.__class__.__name__}); salir")
        rclpy.try_shutdown()
        return
    pub = node.create_publisher(Twist, args.topic, 10)
    clients = {"arm": node.create_client(Trigger, args.arm_service),
               "disarm": node.create_client(Trigger, args.disarm_service)}
    # ROS-15: del brazo y la rutina SOLO estos dos servicios de paro (congelan; nunca sueltan)
    stop_clients = {"cobot": node.create_client(Trigger, args.cobot_stop_service),
                    "rutina": node.create_client(Trigger, args.rutina_stop_service)}
    domain = os.environ.get("ROS_DOMAIN_ID")
    core = BridgeCore(args.topic, os.environ.get("ROS_DISTRO", "?"),
                      int(domain) if domain and domain.isdigit() else None,
                      telemetry=not args.no_telemetry)
    lock = threading.RLock()

    def on_state(msg):
        core.gate_state = msg.data

    def on_enabled(msg):
        core.motion_enabled = bool(msg.data)

    node.create_subscription(String, args.state_topic, on_state, 10)

    # ROS-02 (v1.7): leer /cmd_vel_nav para saber si otro nodo está moviendo el robot
    def on_topic(m):
        with lock:
            core.on_topic_cmd((m.linear.x, m.linear.y, m.angular.z), time.monotonic())

    node.create_subscription(Twist, args.topic, on_topic, 20)

    # ROS-16: rutina y brazo, solo lectura (siempre: la rutina ocupada bloquea por seguridad)
    def on_rutina(m):
        with lock:
            core.on_rutina_estado(m.data, time.monotonic())

    def on_cobot(m):
        with lock:
            core.on_cobot_estado(m.data, time.monotonic())

    node.create_subscription(String, args.rutina_topic, on_rutina, 10)
    node.create_subscription(String, args.cobot_topic, on_cobot, 10)

    # ---- telemetría de solo lectura (ROS-11)
    laser_tf = [LASER_DEFAULT]
    nav_ok, nav_cli, path_cli = False, None, None     # ROS-14 (se llenan si hay nav2_msgs)
    own_handle = [None]
    if core.telemetry:
        from nav_msgs.msg import Odometry
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan

        def on_odom(m):
            t = m.twist.twist
            with lock:
                run(core.on_odom(t.linear.x, t.linear.y, t.angular.z, time.monotonic()))

        def on_scan(m):
            now = time.monotonic()
            if core.last_scan_tx is not None and now - core.last_scan_tx < SCAN_PERIOD_S:
                return                      # no reducir scans que no se van a enviar
            r = reduce_scan(m.angle_min, m.angle_increment, m.ranges, m.range_min, m.range_max,
                            laser_tf[0])
            with lock:
                run(core.on_scan(r, m.range_max, now))

        node.create_subscription(Odometry, args.odom_topic, on_odom, 10)
        node.create_subscription(LaserScan, args.scan_topic, on_scan, qos_profile_sensor_data)

        # ROS-12: batería (solo lectura)
        from sensor_msgs.msg import BatteryState

        def on_bat(m):
            core.on_battery(m.voltage, m.percentage)

        def on_bat_level(m):
            core.battery_level = m.data

        node.create_subscription(BatteryState, "/tlaloc/battery", on_bat, 10)

        # ROS-13: meta de Nav2 (solo lectura; paquetes opcionales)
        from nav_msgs.msg import Path

        def yaw_q(q):
            return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))

        def on_plan(m):
            with lock:
                core.on_plan([(p.pose.position.x, p.pose.position.y, yaw_q(p.pose.orientation))
                              for p in m.poses])

        node.create_subscription(Path, "/plan", on_plan, 10)
        try:
            from action_msgs.msg import GoalStatusArray
            from nav2_msgs.action import NavigateToPose

            def on_status(m):
                with lock:
                    core.on_nav_statuses([(bytes(s_.goal_info.goal_id.uuid), s_.status,
                                           (s_.goal_info.stamp.sec, s_.goal_info.stamp.nanosec))
                                          for s_ in m.status_list])

            def on_feedback(m):
                fb = m.feedback
                eta = fb.estimated_time_remaining
                with lock:
                    core.on_nav_feedback(fb.distance_remaining, eta.sec + eta.nanosec * 1e-9)

            node.create_subscription(GoalStatusArray, "/navigate_to_pose/_action/status", on_status, 10)
            node.create_subscription(NavigateToPose.Impl.FeedbackMessage,
                                     "/navigate_to_pose/_action/feedback", on_feedback, 10)
            # ROS-14: clientes de acción para verificar ruta y mandar metas propias
            from geometry_msgs.msg import PoseStamped
            from nav2_msgs.action import ComputePathToPose
            from rclpy.action import ActionClient
            nav_cli = ActionClient(node, NavigateToPose, "navigate_to_pose")
            path_cli = ActionClient(node, ComputePathToPose, "compute_path_to_pose")
            nav_ok = True
        except ImportError:
            log("nav2_msgs/action_msgs no disponibles: sin estado de la meta (ROS-13/14)")
        node.create_subscription(String, "/tlaloc/battery_level", on_bat_level, 10)

    node.create_subscription(Bool, args.enabled_topic, on_enabled, 10)

    # ROS-18/19: ángulos del cobot (solo lectura): para el gemelo y para validar los destinos
    from sensor_msgs.msg import JointState

    def on_joint_states(m):
        q = dict(zip(m.name, m.position))
        nombres = ("cobot_q1", "cobot_q2", "cobot_q3", "cobot_q4")
        if not all(n in q for n in nombres):
            return
        st = m.header.stamp
        age = 0.0
        if st.sec or st.nanosec:
            age = (node.get_clock().now().nanoseconds - (st.sec * 10**9 + st.nanosec)) / 1e6
        with lock:
            run(core.on_joints([math.degrees(q[n]) for n in nombres], age, time.monotonic()))

    node.create_subscription(JointState, "/cobot/joint_states", on_joint_states, 10)

    # ROS-19: respuestas del brazo; el publicador de /cobot/cmd y los clientes se crean al usarlos
    def on_respuesta(m):
        with lock:
            run(core.on_cobot_respuesta(m.data, time.monotonic()))

    node.create_subscription(String, args.cobot_resp_topic, on_respuesta, 10)
    arm_io = {"pub": None, "srv": {}}

    def arm_cmd(texto):
        if arm_io["pub"] is None:
            arm_io["pub"] = node.create_publisher(String, args.cobot_cmd_topic, 10)
        arm_io["pub"].publish(String(data=texto))

    def arm_srv(val):
        aid, action = val
        cli = arm_io["srv"].get(action)
        if cli is None:
            cli = arm_io["srv"][action] = node.create_client(Trigger, "/cobot/" + action)
        if not cli.service_is_ready():
            run(core.on_arm_srv_result(aid, False, f"/cobot/{action} no disponible"))
            return
        fut = cli.call_async(Trigger.Request())

        def done(f):
            res = f.result()
            with lock:
                run(core.on_arm_srv_result(aid, res is not None and res.success,
                                           res.message if res is not None else "sin respuesta", time.monotonic()))
        fut.add_done_callback(done)

    # Se cerró la sesión (stdout roto, SIGHUP/SIGTERM): hay que publicar cero y salir.
    # Sin esto, el primer `state` tras caerse la SSH lanzaba BrokenPipeError y el proceso
    # moría sin publicar cero (encontrado en la prueba del 2026-11-27).
    closed = threading.Event()

    # ROS-17: toda la salida pasa por un hilo escritor; el lazo principal nunca se bloquea en stdout.
    # Los cuadros de cámara ocupan un solo lugar (se reemplaza por el más nuevo); lo demás nunca se descarta
    # (el tope solo evita crecer sin límite si la sesión quedó colgada: ahí SSH la cierra de todos modos).
    out_q = collections.deque(maxlen=5000)
    img_slot = [None]
    out_cv = threading.Condition()
    writer_stop = threading.Event()

    def send(obj):
        if closed.is_set():
            return
        line = json.dumps(obj, separators=(",", ":")) + "\n"
        with out_cv:
            out_q.append(line)
            out_cv.notify()

    def send_image(obj):
        if closed.is_set():
            return
        line = json.dumps(obj, separators=(",", ":")) + "\n"
        with out_cv:
            img_slot[0] = line          # descarta el cuadro anterior si aún no salió
            out_cv.notify()

    def writer():
        while True:
            with out_cv:
                while not out_q and img_slot[0] is None and not writer_stop.is_set():
                    out_cv.wait(0.5)
                if out_q:
                    line = out_q.popleft()
                elif img_slot[0] is not None:
                    line, img_slot[0] = img_slot[0], None
                else:
                    return                  # writer_stop y nada pendiente
            try:
                sys.stdout.write(line)
                sys.stdout.flush()
            except (OSError, ValueError):
                closed.set()
                return

    writer_thread = threading.Thread(target=writer, daemon=True)
    writer_thread.start()

    def on_signal(signum, _frame):
        closed.set()

    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, on_signal)

    def publish(cmd):
        t = Twist()
        t.linear.x, t.linear.y, t.angular.z = cmd
        with lock:
            core.note_published((t.linear.x, t.linear.y, t.angular.z), time.monotonic())
        pub.publish(t)

    def stop_call(target):
        """ROS-15: /cobot/detener o /rutina/detener; el resultado va a la Deck con stop_result."""
        cli = stop_clients[target]
        if not cli.service_is_ready():
            nombre = "brazo_nxp" if target == "cobot" else "rutina"
            log(f"paro {target}: servicio no disponible")
            run(core.on_stop_result(target, False, f"servicio no disponible (¿corre {nombre}?)"))
            return
        log(f"paro {target}: llamando al servicio")
        fut = cli.call_async(Trigger.Request())

        def done(f):
            res = f.result()
            ok = res is not None and res.success
            msg = res.message if res is not None else "sin respuesta"
            log(f"paro {target}: {ok} {msg}")
            with lock:
                run(core.on_stop_result(target, ok, msg))
        fut.add_done_callback(done)

    def call(name):
        cli = clients[name]
        if not cli.service_is_ready():
            log(f"servicio {name} no disponible")
            if name == "arm":
                run(core.on_arm_result(False, "servicio de arme no disponible (¿corre la base del robot?)"))
            return
        fut = cli.call_async(Trigger.Request())

        def done(f):
            res = f.result()
            if name == "arm":
                with lock:
                    run(core.on_arm_result(res is not None and res.success,
                                           res.message if res is not None else "sin respuesta"))
            elif res is not None:
                log(f"disarm: {res.message}")
        fut.add_done_callback(done)

    # ---- ROS-17: cámara del equipo bajo demanda (nunca abre el dispositivo de video)
    try:
        import cv2
        import numpy as np
    except ImportError:
        cv2 = np = None
    cam = {"sub": None, "raw": False, "warned": False}

    def frame_out(jpeg, w, h, stamp):
        """Reescala si hace falta y pone el cuadro en la cola (lugar único)."""
        now = time.monotonic()
        resized = False
        if cv2 is not None and w > core.camera_max_w:
            img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return
            nh = max(1, int(round(h * core.camera_max_w / w)))
            img = cv2.resize(img, (core.camera_max_w, nh), interpolation=cv2.INTER_AREA)
            ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 60])
            if not ok:
                return
            jpeg, w, h, resized = enc.tobytes(), core.camera_max_w, nh, True
        if len(jpeg) > IMAGE_MAX_BYTES:
            if not cam["warned"]:
                log(f"cámara: cuadro de {len(jpeg)} B > {IMAGE_MAX_BYTES} B y sin cv2 para reducirlo: no se envía")
                cam["warned"] = True
            return
        age_ms = 0.0
        if stamp is not None and (stamp.sec or stamp.nanosec):
            ahora = node.get_clock().now().nanoseconds
            age_ms = max(0.0, (ahora - (stamp.sec * 10**9 + stamp.nanosec)) / 1e6)
        with lock:
            core.camera_resized = resized
            send_image(core.image_msg(base64.b64encode(jpeg).decode("ascii"), w, h, age_ms, now))

    def on_compressed(m):
        with lock:
            if not core.frame_due(time.monotonic()):
                return
            core.last_image_tx = time.monotonic()     # reservar el turno antes de procesar
        if "jpeg" not in m.format.lower() and "jpg" not in m.format.lower():
            return
        data = bytes(m.data)
        size = jpeg_size(data)
        if size:
            frame_out(data, size[0], size[1], m.header.stamp)

    def on_raw(m):
        with lock:
            if not core.frame_due(time.monotonic()):
                return
            core.last_image_tx = time.monotonic()
        if cv2 is None or m.encoding not in ("bgr8", "rgb8"):
            return
        img = np.frombuffer(bytes(m.data), np.uint8).reshape(m.height, m.step // 3, 3)[:, :m.width]
        if m.encoding == "rgb8":
            img = img[:, :, ::-1]
        ok, enc = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if ok:
            frame_out(enc.tobytes(), m.width, m.height, m.header.stamp)

    def camera_sub(on):
        from rclpy.qos import qos_profile_sensor_data
        if on and cam["sub"] is None:
            if args.camera_raw and node.count_publishers(args.camera_topic) == 0:
                from sensor_msgs.msg import Image
                cam["sub"] = node.create_subscription(Image, "/camera/image_raw", on_raw,
                                                      qos_profile_sensor_data)
                cam["raw"] = True
                core.camera_topic = "/camera/image_raw"
            else:
                from sensor_msgs.msg import CompressedImage
                cam["sub"] = node.create_subscription(CompressedImage, args.camera_topic, on_compressed,
                                                      qos_profile_sensor_data)
                cam["raw"] = False
                core.camera_topic = args.camera_topic
            log(f"cámara: suscrito a {core.camera_topic}")
        elif not on and cam["sub"] is not None:
            node.destroy_subscription(cam["sub"])
            cam["sub"] = None
            log("cámara: suscripción cerrada")

    def camera_available():
        n = node.count_publishers(args.camera_topic)
        if args.camera_raw:
            n += node.count_publishers("/camera/image_raw")
        return n > 0

    # ---- ROS-14: metas propias en Nav2
    def pose_stamped(x, y, yaw):
        ps = PoseStamped()
        ps.header.frame_id = "map"
        ps.header.stamp = node.get_clock().now().to_msg()
        ps.pose.position.x, ps.pose.position.y = x, y
        ps.pose.orientation.z, ps.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        return ps

    def reply(t, gid, ok, reason, path_m=None):
        send(BridgeCore._goal_reply(t, gid, ok, reason, path_m))

    def nav_check(g):
        if not nav_ok or not path_cli.server_is_ready():
            return reply("goal_check_result", g["id"], False, "planificador de Nav2 no disponible")
        goal = ComputePathToPose.Goal()
        goal.goal = pose_stamped(g["x"], g["y"], g["yaw"])
        goal.use_start = False                       # desde donde está el robot; no lo mueve

        def aceptada(fut):
            h = fut.result()
            if h is None or not h.accepted:
                return reply("goal_check_result", g["id"], False, "el planificador rechazó la consulta")

            def resultado(fr):
                r = fr.result()
                path = r.result.path.poses if r is not None else []
                if not path:
                    msg = getattr(r.result, "error_msg", "") if r is not None else ""
                    return reply("goal_check_result", g["id"], False, f"sin ruta posible {msg}".strip())
                largo = sum(math.hypot(b.pose.position.x - a.pose.position.x,
                                       b.pose.position.y - a.pose.position.y) for a, b in zip(path, path[1:]))
                reply("goal_check_result", g["id"], True, None, round(largo, 2))
            h.get_result_async().add_done_callback(resultado)
        path_cli.send_goal_async(goal).add_done_callback(aceptada)

    def nav_send(g):
        ok, motivo = core.can_send()                 # se vuelve a comprobar justo antes de enviar
        if not ok or not nav_ok or not nav_cli.server_is_ready():
            return reply("goal_result", g["id"], False, motivo or "Nav2 no disponible")
        goal = NavigateToPose.Goal()
        goal.pose = pose_stamped(g["x"], g["y"], g["yaw"])

        def aceptada(fut):
            h = fut.result()
            if h is None or not h.accepted:
                return reply("goal_result", g["id"], False, "Nav2 rechazó la meta")
            own_handle[0] = h
            with lock:
                core.own_uuids.add(bytes(h.goal_id.uuid))
            log(f"meta propia enviada: x={g['x']:.2f} y={g['y']:.2f}")
            reply("goal_result", g["id"], True, None)
        nav_cli.send_goal_async(goal).add_done_callback(aceptada)

    def nav_cancel_own():
        if own_handle[0] is not None:
            own_handle[0].cancel_goal_async()
            log("meta propia cancelada")
            own_handle[0] = None

    def scan_nav_clients():
        if not nav_ok:
            return
        try:
            infos = node.get_subscriptions_info_by_topic("/navigate_to_pose/_action/status")
            nombres = [i.node_name for i in infos]
        except Exception:
            nombres = []
        core.set_nav_clients(nombres, nav_cli.server_is_ready())

    def run(actions):
        for kind, val in actions:
            if kind == "publish":
                publish(val)
            elif kind == "call":
                call(val)
            elif kind == "stop":
                stop_call(val)
            elif kind == "camera":
                camera_sub(val)
            elif kind == "send":
                send(val)
            elif kind == "nav_check":
                nav_check(val)
            elif kind == "nav_send":
                nav_send(val)
            elif kind == "nav_cancel_own":
                nav_cancel_own()
            elif kind == "arm_cmd":
                arm_cmd(val)
            elif kind == "arm_srv":
                arm_srv(val)

    # stdin en un hilo: el lazo principal nunca se bloquea
    lines = queue.Queue()
    eof = threading.Event()

    def reader():
        for line in sys.stdin:
            lines.put(line)
        eof.set()

    threading.Thread(target=reader, daemon=True).start()

    def count_others():
        return max(0, node.count_publishers(args.topic) - 1)

    # esperar un momento a que el descubrimiento DDS vea a los demás (y leer la TF del LiDAR)
    tf_buf = None
    if core.telemetry:
        try:
            import tf2_ros
            from rclpy.time import Time as RosTime
            tf_buf = tf2_ros.Buffer()
            tf2_ros.TransformListener(tf_buf, node)
        except ImportError:
            log("tf2_ros no disponible: TF del LiDAR por defecto")
    t_start = time.monotonic()
    while True:
        rclpy.spin_once(node, timeout_sec=0.05)
        elapsed = time.monotonic() - t_start
        if tf_buf and laser_tf[0] is LASER_DEFAULT:
            try:
                tr = tf_buf.lookup_transform("base_link", "laser", RosTime()).transform
                q = tr.rotation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
                laser_tf[0] = (tr.translation.x, tr.translation.y, yaw)
            except Exception:
                pass
        tf_listo = not tf_buf or laser_tf[0] is not LASER_DEFAULT
        if (elapsed >= 0.5 and tf_listo) or elapsed >= 2.0:
            break
    if core.telemetry:
        fuente = "por defecto" if laser_tf[0] is LASER_DEFAULT else "TF"
        log("TF base_link->laser (%s): x=%.3f y=%.3f yaw=%.1f°"
            % (fuente, laser_tf[0][0], laser_tf[0][1], math.degrees(laser_tf[0][2])))
    core.other_publishers = count_others()
    core.camera_topic = args.camera_topic
    core.camera_available = camera_available()
    core.cmd_channel = node.count_subscribers(args.cobot_cmd_topic) > 0
    core.update_activity(time.monotonic())
    scan_nav_clients()                     # ROS-14: saber desde el inicio si se pueden mandar metas
    run(core.ready())

    # ROS-12: mapa del equipo (solo lectura), una vez por sesión
    if core.telemetry:
        ruta = args.map or find_default_map()
        if ruta:
            try:
                mapa = load_map(ruta)
                run([("send", map_message(mapa, load_zones(args.zones)))])
                log(f"mapa enviado: {mapa['name']} {mapa['width']}x{mapa['height']} @ {mapa['resolution']} m")
            except Exception as e:
                log(f"no se pudo leer el mapa {ruta}: {e!r}")
        else:
            log("sin mapa en ~/mapas")

    def pose_actual():
        """(x, y, yaw, frame) desde la TF map→base_link o, si no hay, odom→base_link."""
        if not tf_buf:
            return None
        for frame in ("map", "odom"):
            try:
                tr = tf_buf.lookup_transform(frame, "base_link", RosTime()).transform
            except Exception:
                continue
            q = tr.rotation
            yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
            return tr.translation.x, tr.translation.y, yaw, frame
        return None
    log(f"listo: topic={args.topic} dominio={domain} otros_publicadores={core.other_publishers} "
        f"otro_activo={core.other_active} rutina={core.rutina}")

    period = 1.0 / args.rate_hz
    last_count = time.monotonic()
    try:
        while rclpy.ok():
            for _ in range(SPIN_PER_CYCLE):    # spin_once atiende un solo callback por llamada
                rclpy.spin_once(node, timeout_sec=0.0)
            now = time.monotonic()
            if now - last_count >= 1.0:
                core.other_publishers = count_others()
                core.camera_available = camera_available()
                with lock:
                    scan_nav_clients()
                    core.cmd_channel = node.count_subscribers(args.cobot_cmd_topic) > 0
                last_count = now
            batch = []
            while True:
                try:
                    batch.append(lines.get_nowait())
                except queue.Empty:
                    break
            with lock:
                if batch:
                    run(core.process_lines(batch, now))
                run(core.tick(now))
                run(core.nav_tick(now))
                if core.telemetry and (core.last_pose_tx is None
                                       or now - core.last_pose_tx >= POSE_PERIOD_S):
                    pa = pose_actual()
                    if pa:
                        run(core.on_pose(*pa, now))
            if closed.is_set() or (eof.is_set() and lines.empty()):
                log("sesión cerrada (EOF, stdout roto o señal): cero y salir")
                break
            time.sleep(period)
    except KeyboardInterrupt:
        pass
    except Exception as e:      # cualquier fallo inesperado termina igual: en cero
        log(f"error: {e!r}")
    finally:
        # ROS-04: siempre terminar publicando cero durante EOF_ZERO_S (y cancelar la meta propia)
        if core.own_active:
            try:
                nav_cancel_own()
                for _ in range(5):
                    rclpy.spin_once(node, timeout_sec=0.02)
            except Exception:
                pass
        for kind, val in core.on_eof():        # ROS-19: congelar el brazo si la Deck lo movía
            if kind == "stop":
                try:
                    stop_call(val)
                    for _ in range(10):
                        rclpy.spin_once(node, timeout_sec=0.02)
                except Exception:
                    pass
        t_end = time.monotonic() + EOF_ZERO_S
        while time.monotonic() < t_end:
            try:
                publish(ZERO)
            except Exception:
                break
            time.sleep(0.05)
        writer_stop.set()
        with out_cv:
            out_cv.notify()
        writer_thread.join(timeout=0.5)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
