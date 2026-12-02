"""Mensajes del ICD v1.10 (docs/interfaz-teleop.md): JSON por línea, esquema v = 2. Sin E/S."""
import base64
import json
import time
import zlib

INCOMING = ("ready", "arm_result", "state", "odom", "scan", "map", "pose", "nav",
            "goal_check_result", "goal_result", "stop_result", "image", "cobot_joints",
            "cobot_mode_result", "cobot_result")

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


def camera(on, fps=3, max_w=320, now=None):
    """ICD v1.8 §4.15: pedir (o soltar) la cámara del equipo; solo con la vista de cámara abierta."""
    m = _base("camera", now)
    m["on"] = bool(on)
    if on:
        m.update(fps=int(fps), max_w=int(max_w))
    return m


# ---- ICD v1.10 §4.18: control del cobot (ADR-0005 rev. 2)
def cobot_mode(on, now=None):
    m = _base("cobot_mode", now)
    m["on"] = bool(on)
    return m


def cobot_hold(now=None):
    return _base("cobot_hold", now)


def cobot_stop(now=None):
    return _base("cobot_stop", now)


def cobot_move(mid, xyz, confirmed=False, now=None):
    m = _base("cobot_move", now)
    m.update(id=int(mid), xyz=[round(float(v), 1) for v in xyz], confirmed=bool(confirmed))
    return m


def cobot_action(mid, action, now=None):
    m = _base("cobot_action", now)
    m.update(id=int(mid), action=str(action))
    return m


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
        cam = msg.get("camera")                         # v1.8
        link.camera = cam if isinstance(cam, dict) else None
        ctl = msg.get("cobot_ctl")                      # v1.10
        link.cobot_ctl = ctl if isinstance(ctl, dict) else None
    elif t == "image":
        try:
            data = base64.b64decode(msg["data"])
            link.image = (int(msg["seq"]), int(msg["w"]), int(msg["h"]), data,
                          float(msg.get("age_ms") or 0.0))
            link.image_rx = now
        except (KeyError, TypeError, ValueError):
            pass
    elif t == "cobot_joints":                            # v1.9: gemelo del cobot
        try:
            q = [float(v) for v in msg["q"]]
            if len(q) == 4:
                link.joints = (q, msg.get("pinza"), float(msg.get("age_ms") or 0.0))
                link.joints_rx = now
        except (KeyError, TypeError, ValueError):
            pass
    elif t == "cobot_mode_result":                       # v1.10
        link.cobot_ctl = dict(link.cobot_ctl or {}, mode=bool(msg.get("on")))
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
