"""Mensajes del ICD v1.7 (docs/interfaz-teleop.md): JSON por línea, esquema v = 2. Sin E/S."""
import base64
import json
import time
import zlib

INCOMING = ("ready", "arm_result", "state", "odom", "scan", "map", "pose", "nav",
            "goal_check_result", "goal_result", "stop_result")

SCHEMA_V = 2


def _base(t, now=None):
    return {"v": SCHEMA_V, "t": t, "stamp": round(time.time() if now is None else now, 3)}


def cmd(seq, vel, now=None):
    m = _base("cmd", now)
    m.update(seq=seq,
             linear={"x": round(vel.vx, 4), "y": round(vel.vy, 4), "z": 0.0},
             angular={"x": 0.0, "y": 0.0, "z": round(vel.wz, 4)})
    return m


def estop(active, now=None, freeze_arm=False):
    """`freeze_arm` (v1.7): solo en el estop de un B recién presionado; congela el brazo (ROS-15)."""
    m = _base("estop", now)
    m["active"] = bool(active)
    if active and freeze_arm:
        m["freeze_arm"] = True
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
        link.other_active = msg.get("other_active")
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
        link.battery_v = msg.get("battery_v")
        link.battery_pct = msg.get("battery_pct")
        link.battery_level = msg.get("battery_level")
        if "other_active" in msg:                       # v1.7
            link.other_active = bool(msg.get("other_active"))
            r, c = msg.get("rutina"), msg.get("cobot")
            link.rutina = r if isinstance(r, dict) else None
            link.cobot = c if isinstance(c, dict) else None
    elif t == "stop_result":
        target = str(msg.get("target"))
        link.stop_results[target] = (bool(msg.get("success")), str(msg.get("message", "")), now)
    elif t == "odom":
        try:
            link.odom = (float(msg["vx"]), float(msg["vy"]), float(msg["wz"]))
            link.odom_rx = now
        except (KeyError, TypeError, ValueError):
            pass
    elif t == "map":
        try:
            w, h = int(msg["width"]), int(msg["height"])
            cells = zlib.decompress(base64.b64decode(msg["cells"]))
            if len(cells) != w * h:
                raise ValueError("tamaño")
            zones = {str(k): tuple(float(x) for x in v[:3])
                     for k, v in (msg.get("zones") or {}).items()}
            link.map = {"name": str(msg.get("name", "")), "width": w, "height": h,
                        "resolution": float(msg["resolution"]),
                        "origin": tuple(float(x) for x in msg["origin"][:3]),
                        "cells": cells, "zones": zones}
        except (KeyError, TypeError, ValueError, zlib.error):
            pass
    elif t == "nav":
        try:
            g = msg.get("goal")
            link.nav = {"status": msg.get("status"),
                        "goal": tuple(float(v) for v in g[:3]) if g else None,
                        "path": [(float(p[0]), float(p[1])) for p in (msg.get("path") or [])],
                        "remaining_m": msg.get("remaining_m"), "eta_s": msg.get("eta_s"),
                        "owner": msg.get("owner"), "can_send": bool(msg.get("can_send")),
                        "blocked_reason": msg.get("blocked_reason"),
                        "clients": list(msg.get("clients") or [])}
            link.nav_rx = now
        except (TypeError, ValueError, IndexError):
            pass
    elif t == "pose":
        try:
            link.pose = (float(msg["x"]), float(msg["y"]), float(msg["yaw"]), str(msg["frame"]))
            link.pose_rx = now
        except (KeyError, TypeError, ValueError):
            pass
    elif t == "scan":
        r = msg.get("r_cm")
        if isinstance(r, list) and r and all(isinstance(x, int) for x in r):
            link.scan = r
            link.scan_step_deg = int(msg.get("step_deg") or 360 // len(r))
            link.scan_rx = now
