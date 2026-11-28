"""Mensajes del ICD v1.0 (docs/interfaz-teleop.md): JSON por línea, esquema v = 2. Sin E/S."""
import json
import time

INCOMING = ("ready", "arm_result", "state", "odom", "scan")

SCHEMA_V = 2


def _base(t, now=None):
    return {"v": SCHEMA_V, "t": t, "stamp": round(time.time() if now is None else now, 3)}


def cmd(seq, vel, now=None):
    m = _base("cmd", now)
    m.update(seq=seq,
             linear={"x": round(vel.vx, 4), "y": round(vel.vy, 4), "z": 0.0},
             angular={"x": 0.0, "y": 0.0, "z": round(vel.wz, 4)})
    return m


def estop(active, now=None):
    m = _base("estop", now)
    m["active"] = bool(active)
    return m


def arm(now=None):
    return _base("arm", now)


def encode(msg):
    return json.dumps(msg, separators=(",", ":")) + "\n"


def decode(line):
    """dict del puente (`ready`, `arm_result`, `state`) o None si no es válido."""
    try:
        m = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(m, dict) or m.get("v") != SCHEMA_V or m.get("t") not in INCOMING:
        return None
    return m


def apply(msg, link, now=None):
    """Actualiza el LinkStatus con un mensaje del puente."""
    t = msg["t"]
    now = time.monotonic() if now is None else now
    if t == "ready":
        link.ready = True
        link.armed = False
        link.gate_state = msg.get("gate_state")
        link.other_publishers = int(msg.get("other_publishers") or 0)
        link.last_message = f"puente listo ({msg.get('topic')}, dominio {msg.get('ros_domain_id')})"
    elif t == "arm_result":
        link.armed = bool(msg.get("success"))
        link.last_message = str(msg.get("message", ""))
    elif t == "state":
        link.gate_state = msg.get("gate_state")
        link.motion_enabled = msg.get("motion_enabled")
        link.other_publishers = int(msg.get("other_publishers") or 0)
        link.dropped = int(msg.get("dropped") or 0)
        link.watchdog = bool(msg.get("watchdog"))
        if msg.get("session_armed") is False:
            link.armed = False
    elif t == "odom":
        try:
            link.odom = (float(msg["vx"]), float(msg["vy"]), float(msg["wz"]))
            link.odom_rx = now
        except (KeyError, TypeError, ValueError):
            pass
    elif t == "scan":
        r = msg.get("r_cm")
        if isinstance(r, list) and r and all(isinstance(x, int) for x in r):
            link.scan = r
            link.scan_step_deg = int(msg.get("step_deg") or 360 // len(r))
            link.scan_rx = now
