"""Pruebas de la lógica de la Deck sin mando ni red (RNF-04). Ejecutar: python3 -m pytest deck/tests"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from deck_teleop import config, protocol  # noqa: E402
from deck_teleop.controller import Controller, SlewRateLimiter  # noqa: E402
from deck_teleop.mapping import shape, to_velocity  # noqa: E402
from deck_teleop.models import GamepadState, LinkStatus  # noqa: E402
from deck_teleop.safety import Safety  # noqa: E402


def gp(lx=0.0, ly=0.0, rx=0.0, buttons=(), connected=True):
    return GamepadState(connected=connected, lx=lx, ly=ly, rx=rx, buttons=frozenset(buttons))


def armed_link():
    return LinkStatus(connected=True, ready=True, armed=True, gate_state="ARMED")


def cmds(msgs):
    return [m for m in msgs if m["t"] == "cmd"]


# ---------------------------------------------------------------- config
def test_config_por_defecto_igual_al_toml():
    here = os.path.join(os.path.dirname(__file__), "..", "config", "default.toml")
    assert config.load(here) == config.load(None)


def test_config_satura_a_los_techos():
    c = config.from_dict({"control": {"max_linear": 2.0, "max_angular": 5.0}})
    assert c.control.max_linear == config.CEIL_LINEAR == 0.35
    assert c.control.max_angular == config.CEIL_ANGULAR == 0.60


@pytest.mark.parametrize("data", [
    {"control": {"max_linear": -1}}, {"control": {"deadzone": 1.0}},
    {"control": {"inventado": 1}}, {"otra": {}}, {"ssh": {"host": 3}},
])
def test_config_invalida(data):
    with pytest.raises(ValueError):
        config.from_dict(data)


# ---------------------------------------------------------------- mapping
def test_zona_muerta_y_extremos():
    assert shape(0.1, 0.12, 0.3) == 0.0
    assert shape(1.0, 0.12, 0.3) == pytest.approx(1.0)
    assert shape(-1.0, 0.12, 0.3) == pytest.approx(-1.0)
    assert shape(float("nan"), 0.12, 0.3) == 0.0


def test_signos_rep103():
    cfg = config.load(None)
    v = to_velocity(gp(ly=-1.0), cfg)          # stick izq. arriba
    assert v.vx == pytest.approx(cfg.control.max_linear) and v.vy == 0 and v.wz == 0
    assert to_velocity(gp(lx=1.0), cfg).vy == pytest.approx(-cfg.control.max_linear)   # derecha → y−
    assert to_velocity(gp(rx=1.0), cfg).wz == pytest.approx(-cfg.control.max_angular)  # horario → z−


# ---------------------------------------------------------------- safety
def test_deadman():
    s = Safety()
    s.update(gp(buttons=["leftshoulder"]))
    assert s.state == "OK"
    s.update(gp())
    assert s.state == "NO_DEADMAN"


def test_estop_enclavado_y_reset():
    s = Safety()
    assert s.update(gp(buttons=["b"])) == ["estop_on"]
    s.update(gp())
    assert s.state == "ESTOP"                                  # soltar B no libera
    s.update(gp(buttons=["start", "leftshoulder"]))
    assert s.state == "ESTOP"                                  # Start con LB no libera
    s.update(gp())
    assert s.update(gp(buttons=["start"])) == ["reset"]
    assert s.state == "NO_DEADMAN"


def test_start_mantenido_no_repite_reset():
    s = Safety()
    assert s.update(gp(buttons=["start"])) == ["reset"]
    assert s.update(gp(buttons=["start"])) == []


def test_mando_desconectado():
    s = Safety()
    s.update(gp(buttons=["leftshoulder"]))
    s.update(gp(connected=False))
    assert s.state == "DISCONNECTED" and not s.motion_allowed


# ---------------------------------------------------------------- controller
def test_no_envia_cmd_sin_armar():
    c = Controller(config.load(None))
    link = LinkStatus(connected=True, ready=True, armed=False)
    out = c.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, 0.0, 0.05)
    assert cmds(out) == []
    assert out[0]["t"] == "estop" and out[0]["active"] is False   # estado del e-stop al inicio


def test_start_envia_arm():
    c = Controller(config.load(None))
    out = c.tick(gp(buttons=["start"]), LinkStatus(connected=True, ready=True), 0.0, 0.05)
    assert [m["t"] for m in out] == ["estop", "arm"]


def test_rampa_al_acelerar():
    cfg = config.load(None)
    c = Controller(cfg)
    link = armed_link()
    out = c.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, 0.0, 0.05)
    vx = cmds(out)[0]["linear"]["x"]
    assert vx == pytest.approx(cfg.control.max_linear_accel * 0.05)     # 0.025, no 0.20


def test_soltar_deadman_cero_inmediato_rafaga_y_silencio():
    cfg = config.load(None)
    c = Controller(cfg)
    link = armed_link()
    t = 0.0
    for _ in range(40):                       # 2 s acelerando
        c.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, t, 0.05)
        t += 0.05
    out = c.tick(gp(ly=-1.0), link, t, 0.05)  # suelta LB
    assert cmds(out)[0]["linear"]["x"] == 0.0
    burst = 1
    t += 0.05
    while t < 2.0 + cfg.control.stop_burst_s + 0.5:
        n = len(cmds(c.tick(gp(), link, t, 0.05)))
        burst += n
        t += 0.05
    assert 9 <= burst <= 11                   # ≈ 0.5 s a 20 Hz
    assert cmds(c.tick(gp(), link, t + 1, 0.05)) == []


def test_estop_cero_y_mensaje():
    c = Controller(config.load(None))
    link = armed_link()
    c.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, 0.0, 0.05)
    out = c.tick(gp(ly=-1.0, buttons=["leftshoulder", "b"]), link, 0.05, 0.05)
    est = [m for m in out if m["t"] == "estop"]
    assert est and est[0]["active"] is True
    assert all(m["linear"]["x"] == 0.0 for m in cmds(out))
    assert link.armed is False


def test_otros_publicadores_bloquean():
    c = Controller(config.load(None))
    link = armed_link()
    link.other_publishers = 1                   # puente anterior a la v1.7 (sin other_active)
    assert cmds(c.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, 0.0, 0.05)) == []


def test_v17_bloqueo_por_actividad_y_rutina():
    c = Controller(config.load(None))
    link = armed_link()
    link.other_publishers, link.other_active = 2, False     # publicadores callados: no bloquean
    assert cmds(c.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, 0.0, 0.05))
    c2 = Controller(config.load(None))
    link.other_active = True
    assert cmds(c2.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, 0.0, 0.05)) == []
    c3 = Controller(config.load(None))
    link.other_active, link.rutina = False, {"ocupado": True, "paso": "AGARRANDO"}
    assert cmds(c3.tick(gp(ly=-1.0, buttons=["leftshoulder"]), link, 0.0, 0.05)) == []


def test_b_nuevo_congela_el_brazo_y_el_reenvio_no():
    c = Controller(config.load(None))
    link = armed_link()
    c.tick(gp(), link, 0.0, 0.05)                               # estop false al inicio de sesión
    out = c.tick(gp(buttons=["b"]), link, 0.05, 0.05)
    est = [m for m in out if m["t"] == "estop"]
    assert est[0]["active"] is True and est[0]["freeze_arm"] is True
    c.reset_session()                                           # reconexión con el paro enclavado
    out = c.tick(gp(), link, 10.0, 0.05)
    est = [m for m in out if m["t"] == "estop"]
    assert est[0]["active"] is True and "freeze_arm" not in est[0]


def test_b_sin_enlace_congela_solo_si_vuelve_pronto():
    c = Controller(config.load(None))
    link = LinkStatus(connected=True, ready=False)
    c.tick(gp(buttons=["b"]), link, 0.0, 0.05)
    link.ready = True
    est = [m for m in c.tick(gp(), link, 1.0, 0.05) if m["t"] == "estop"]
    assert est[0].get("freeze_arm") is True
    c2 = Controller(config.load(None))
    link.ready = False
    c2.tick(gp(buttons=["b"]), link, 0.0, 0.05)
    link.ready = True
    est = [m for m in c2.tick(gp(), link, 5.0, 0.05) if m["t"] == "estop"]
    assert "freeze_arm" not in est[0]


def test_apply_v17_state_y_stop_result():
    link = LinkStatus()
    protocol.apply({"v": 2, "t": "state", "other_publishers": 2, "other_active": False,
                    "rutina": {"ocupado": False, "paso": "LIBRE"},
                    "cobot": {"homing": True, "en_trabajo": True, "ocupado": False,
                              "paro_amr": False, "q": [0, -27, -2.1, 0]}}, link, now=0.0)
    assert link.other_active is False and link.rutina["paso"] == "LIBRE" and link.cobot["homing"]
    m = protocol.decode('{"v":2,"t":"stop_result","target":"cobot","success":true,"message":"ok"}')
    protocol.apply(m, link, now=1.0)
    assert link.stop_results["cobot"] == (True, "ok", 1.0)


def test_seq_creciente_y_reinicio_de_sesion():
    c = Controller(config.load(None))
    link = armed_link()
    seqs = [cmds(c.tick(gp(buttons=["leftshoulder"]), link, i * 0.05, 0.05))[0]["seq"] for i in range(3)]
    assert seqs == [0, 1, 2]
    c.reset_session()
    assert cmds(c.tick(gp(buttons=["leftshoulder"]), link, 1.0, 0.05))[0]["seq"] == 0


def test_slew():
    r = SlewRateLimiter(1.0)
    assert r.step(5.0, 0.1) == pytest.approx(0.1)
    assert r.step(-5.0, 0.1) == pytest.approx(0.0)


# ---------------------------------------------------------------- protocolo
def test_cmd_cumple_icd():
    from deck_teleop.models import VelocityCommand
    m = protocol.cmd(7, VelocityCommand(0.1, -0.05, 0.3), 1.0)
    assert m == {"v": 2, "t": "cmd", "stamp": 1.0, "seq": 7,
                 "linear": {"x": 0.1, "y": -0.05, "z": 0.0}, "angular": {"x": 0.0, "y": 0.0, "z": 0.3}}
    assert protocol.encode(m).endswith("\n") and json.loads(protocol.encode(m)) == m


def test_decode_y_apply():
    link = LinkStatus()
    assert protocol.decode("basura") is None
    assert protocol.decode('{"v":1,"t":"ready"}') is None
    m = protocol.decode('{"v":2,"t":"ready","gate_state":"BLOCKED","other_publishers":0}')
    protocol.apply(m, link)
    assert link.ready and not link.armed and link.gate_state == "BLOCKED"
    protocol.apply({"v": 2, "t": "arm_result", "success": True, "message": "ok"}, link)
    assert link.armed
    protocol.apply({"v": 2, "t": "state", "session_armed": False, "gate_state": "FAULT"}, link)
    assert not link.armed and link.gate_state == "FAULT"


# ---------------------------------------------------------------- contrato con el puente
def test_lo_que_envia_la_deck_lo_acepta_el_puente():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "nuc_bridge"))
    from bridge import BridgeCore
    from deck_teleop.models import VelocityCommand
    core = BridgeCore()
    lines = [protocol.encode(protocol.estop(False)), protocol.encode(protocol.arm())]
    assert any(k == "call" for k, _ in core.process_lines(lines, 0.0))
    core.on_arm_result(True, "ok")
    acts = core.process_lines([protocol.encode(protocol.cmd(0, VelocityCommand(0.1, 0.0, -0.2)))], 0.1)
    assert ("publish", (0.1, 0.0, -0.2)) in acts
    acts = core.process_lines([protocol.encode(protocol.camera(True, 3, 320))], 0.2)   # ICD v1.8
    assert ("camera", True) in acts and core.camera_fps == 3 and core.camera_max_w == 320


# ---------------------------------------------------------------- telemetría (ICD v1.2)
def test_apply_odom_y_scan():
    link = LinkStatus()
    protocol.apply(protocol.decode('{"v":2,"t":"odom","vx":0.1,"vy":-0.02,"wz":0.3}'), link, now=5.0)
    assert link.odom == (0.1, -0.02, 0.3) and link.odom_rx == 5.0
    scan = {"v": 2, "t": "scan", "step_deg": 2, "r_cm": [0] * 179 + [150]}
    protocol.apply(scan, link, now=6.0)
    assert link.scan[-1] == 150 and link.scan_rx == 6.0
    protocol.apply({"v": 2, "t": "scan", "r_cm": ["x"]}, link, now=7.0)   # inválido: se ignora
    assert link.scan_rx == 6.0


def test_scan_points_y_pantalla():
    from deck_teleop.telemetry import nearest, scan_points, to_screen
    r = [0] * 180
    r[90] = 200          # sector [0°, 2°): al frente
    r[135] = 100         # sector [90°, 92°): a la izquierda
    pts = scan_points(r, -180, 2, max_m=4.0)
    assert len(pts) == 2
    (xf, yf), (xl, yl) = pts
    assert xf == pytest.approx(2.0, abs=0.01) and abs(yf) < 0.05
    assert yl == pytest.approx(1.0, abs=0.01) and abs(xl) < 0.05
    # frente = arriba, izquierda = izquierda
    assert to_screen(2.0, 0.0, 500, 400, 100) == (500, 200)
    assert to_screen(0.0, 1.0, 500, 400, 100) == (400, 400)
    assert nearest(r) == 1.0 and nearest([0, 0]) is None
    assert scan_points(r, -180, 2, max_m=1.5) == [pts[1]]


# ---------------------------------------------------------------- paredes
def _cuarto(ancho_frente=2.5, atras=1.5, lado=1.5):
    """r_cm de un cuarto rectangular visto desde dentro, como lo manda el puente."""
    import math as m
    r = []
    for i in range(180):
        a = m.radians(-180 + (i + 0.5) * 2)
        c, s = m.cos(a), m.sin(a)
        dx = (ancho_frente if c > 0 else atras) / abs(c) if abs(c) > 1e-6 else 1e9
        dy = lado / abs(s) if abs(s) > 1e-6 else 1e9
        r.append(int(min(dx, dy) * 100))
    return r


def test_paredes_de_un_cuarto():
    from deck_teleop.telemetry import extract_walls, scan_points
    walls = extract_walls(scan_points(_cuarto(), max_m=4.0), step_deg=2)
    assert len(walls) == 4                            # una por muro (la fusión une los tramos)
    # todas las paredes son horizontales o verticales y caen sobre los muros del cuarto
    for (x1, y1), (x2, y2) in walls:
        horiz = abs(y1 - y2) < 0.06
        vert = abs(x1 - x2) < 0.06
        assert horiz or vert
        if vert:
            assert abs(abs(x1) - (2.5 if x1 > 0 else 1.5)) < 0.06
        else:
            assert abs(abs(y1) - 1.5) < 0.06


def test_puntos_sueltos_no_son_pared():
    from deck_teleop.telemetry import extract_walls
    pts = [(1.0, 0.0), (1.0, 0.8), (-0.5, 1.2), (2.0, -1.0), (0.3, -2.0)]
    assert extract_walls(pts) == []


def test_una_sola_instancia(tmp_path):
    from deck_teleop.app import single_instance
    p = str(tmp_path / "app.lock")
    a = single_instance(p)
    assert a is not None
    assert single_instance(p) is None        # la segunda no entra
    a.close()
    b = single_instance(p)                    # liberado: vuelve a poderse
    assert b is not None
    b.close()


def test_puntos_sobre_paredes_se_ocultan():
    from deck_teleop.telemetry import extract_walls, points_off_walls, scan_points
    pts = scan_points(_cuarto(), max_m=4.0)
    walls = extract_walls(pts, step_deg=2)
    sueltos = points_off_walls(pts, walls)
    assert len(sueltos) <= 4                      # casi todos caen sobre las 4 paredes
    caja = [(0.0, -0.9)]                           # un objeto suelto en medio del cuarto se conserva
    assert points_off_walls(pts + caja, walls)[-1] == caja[0]


# ---------------------------------------------------------------- mapa, pose y batería (ICD v1.4)
def test_apply_map_pose_bateria():
    import base64, zlib
    link = LinkStatus()
    cells = bytes([0, 100, 255, 0, 0, 100])
    m = {"v": 2, "t": "map", "name": "celda", "width": 3, "height": 2, "resolution": 0.05,
         "origin": [-1.0, -2.0, 0.0], "cells": base64.b64encode(zlib.compress(cells)).decode(),
         "zones": {"INICIO": [0.0, 0.12, 1.2]}}
    protocol.apply(protocol.decode(json.dumps(m)), link, now=1.0)
    assert link.map["cells"] == cells and link.map["zones"]["INICIO"] == (0.0, 0.12, 1.2)
    malo = dict(m, width=5)                                    # tamaño incoherente: se ignora
    link2 = LinkStatus()
    protocol.apply(malo, link2, now=1.0)
    assert link2.map is None
    protocol.apply({"v": 2, "t": "pose", "x": 1, "y": 2, "yaw": 0.5, "frame": "odom"}, link, now=2.0)
    assert link.pose == (1.0, 2.0, 0.5, "odom") and link.pose_rx == 2.0
    protocol.apply({"v": 2, "t": "state", "battery_v": 24.8, "battery_pct": 84, "battery_level": "OK"}, link)
    assert (link.battery_v, link.battery_pct, link.battery_level) == (24.8, 84, "OK")


def test_mapa_a_pantalla_y_pose():
    import math
    from deck_teleop.telemetry import fit_map, robot_to_map, world_to_map_screen
    m = {"width": 100, "height": 50, "resolution": 0.1, "origin": (-5.0, -2.5, 0.0)}
    k = fit_map(100, 50, 400, 400)
    assert k == 4.0
    # el origen del mundo (0, 0) cae al centro del mapa; +y hacia arriba en pantalla
    assert world_to_map_screen(0.0, 0.0, m, 0, 0, k) == (200, 100)
    assert world_to_map_screen(0.0, 1.0, m, 0, 0, k)[1] < 100
    # un punto 1 m adelante del robot girado 90° queda en +y del mapa
    x, y = robot_to_map(1.0, 0.0, (2.0, 3.0, math.pi / 2))
    assert (round(x, 6), round(y, 6)) == (2.0, 4.0)


def test_bateria_de_la_deck(tmp_path):
    from deck_teleop.sysinfo import deck_battery
    (tmp_path / "ACAD").mkdir()
    (tmp_path / "ACAD" / "type").write_text("Mains\n")
    (tmp_path / "BAT1").mkdir()
    (tmp_path / "BAT1" / "type").write_text("Battery\n")
    (tmp_path / "BAT1" / "capacity").write_text("46\n")
    (tmp_path / "BAT1" / "status").write_text("Discharging\n")
    assert deck_battery(str(tmp_path)) == (46, False)
    (tmp_path / "BAT1" / "status").write_text("Charging\n")
    assert deck_battery(str(tmp_path)) == (46, True)
    assert deck_battery(str(tmp_path / "no_existe")) is None


def test_silueta_del_amr():
    import math
    from deck_teleop.telemetry import amr_polygons
    partes = amr_polygons((0.0, 0.0, 0.0))
    chasis = [p for nombre, p in partes if nombre == "chasis"][0]
    xs = [x for x, _ in chasis]
    ys = [y for _, y in chasis]
    assert (round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3)) == (0.57, 0.335)
    # girado 90°: el largo del chasis queda sobre el eje y
    chasis90 = [p for nombre, p in amr_polygons((1.0, 2.0, math.pi / 2)) if nombre == "chasis"][0]
    assert round(max(y for _, y in chasis90) - min(y for _, y in chasis90), 3) == 0.57
    assert len([1 for nombre, _ in partes if nombre == "rueda"]) == 4


def test_apply_nav():
    link = LinkStatus()
    protocol.apply(protocol.decode('{"v":2,"t":"nav","status":"EXECUTING","goal":[2.1,-0.8,1.57],'
                                   '"path":[[0,0],[1,0.5],[2.1,-0.8]],"remaining_m":2.3,"eta_s":14}'),
                   link, now=3.0)
    assert link.nav["status"] == "EXECUTING" and link.nav["goal"] == (2.1, -0.8, 1.57)
    assert link.nav["path"][-1] == (2.1, -0.8) and link.nav_rx == 3.0
    protocol.apply({"v": 2, "t": "nav", "status": "SUCCEEDED", "goal": None, "path": []}, link, now=4.0)
    assert link.nav["goal"] is None and link.nav["status"] == "SUCCEEDED"


# ---------------------------------------------------------------- metas desde la Deck (ADR-0006 B)
def _mapa_libre(w=60, h=60, res=0.05):
    cells = bytearray([0] * (w * h))
    for c in range(w):                       # muro ocupado en la fila 30
        cells[30 * w + c] = 100
    for f in range(0, 5):                    # franja desconocida abajo
        for c in range(w):
            cells[f * w + c] = 255
    return {"width": w, "height": h, "resolution": res, "origin": (0.0, 0.0, 0.0), "cells": bytes(cells)}


def test_validar_destino():
    from deck_teleop.goals import validate_goal
    m = _mapa_libre()
    assert validate_goal(m, 1.5, 2.2) == (True, None)
    assert validate_goal(m, 9.0, 1.0)[1] == "fuera del mapa"
    assert validate_goal(m, 1.5, 1.6)[1] == "choca con un obstáculo del mapa"   # a < 0.41 m del muro
    assert validate_goal(m, 1.5, 0.5)[1] == "zona desconocida del mapa"


def test_flujo_de_meta_y_cancelaciones():
    import math
    from deck_teleop.goals import GoalPlanner
    m, g = _mapa_libre(), GoalPlanner()
    g.touch_down(1.5, 2.2, False, "Optix conectado", 0.0)                       # bloqueado
    assert g.state == "IDLE" and "Optix conectado" in g.message[0]
    g.touch_down(1.5, 2.2, True, None, 0.0)
    g.touch_move(1.5, 2.6)                                                       # arrastre hacia +y
    chk = g.touch_up(1.5, 2.6, m, (0.5, 2.2, 0.0), 0.1)
    assert chk["t"] == "goal_check" and abs(chk["yaw"] - math.pi / 2) < 1e-3 and g.state == "CHECKING"
    g.on_check_result({"id": chk["id"], "ok": True, "path_m": 1.2}, 0.5)
    assert g.state == "CONFIRM" and g.path_m == 1.2
    snd = g.confirm(1.0)
    assert snd["t"] == "goal_send" and snd["id"] == chk["id"] and g.state == "SENDING"
    g.on_goal_result({"id": chk["id"], "accepted": True}, 1.2)
    assert g.state == "IDLE" and g.message[0] == "Meta enviada a Nav2"
    assert g.cancel(own_goal_active=True, now=2.0)["t"] == "goal_cancel"        # X cancela la propia
    assert g.cancel(own_goal_active=False, now=2.0) is None                      # nunca la ajena


def test_meta_sin_confirmar_caduca_y_toque_sin_arrastre():
    import math
    from deck_teleop.goals import GoalPlanner
    m, g = _mapa_libre(), GoalPlanner()
    g.touch_down(1.5, 2.2, True, None, 0.0)
    chk = g.touch_up(1.5, 2.2, m, (0.5, 2.2, 0.0), 0.0)
    assert abs(chk["yaw"] - 0.0) < 1e-6                                          # rumbo desde el robot
    g.on_check_result({"id": chk["id"], "ok": True, "path_m": 1.0}, 0.0)
    g.tick(16.0)
    assert g.state == "IDLE" and "Sin confirmar" in g.message[0]
    g.touch_down(1.5, 1.6, True, None, 20.0)
    assert g.touch_up(1.5, 1.6, m, None, 20.0) is None and g.valid is False      # cerca del muro


def test_pantalla_mundo_ida_y_vuelta():
    from deck_teleop.telemetry import map_screen_to_world, world_to_map_screen
    m = {"width": 100, "height": 50, "resolution": 0.1, "origin": (-5.0, -2.5, 0.0)}
    p = world_to_map_screen(1.2, -0.7, m, 30, 40, 4.0)
    x, y = map_screen_to_world(*p, m, 30, 40, 4.0)
    assert abs(x - 1.2) < 0.03 and abs(y + 0.7) < 0.03


def test_texto_de_estado_con_sticks_bloqueados():
    from deck_teleop.textos import estado_barra
    link = LinkStatus(connected=True, ready=True)
    assert estado_barra("NO_DEADMAN", link)[0] == "Detenido: mantén LB para mover"
    link.other_publishers = 1
    link.nav = {"status": "EXECUTING"}
    assert estado_barra("NO_DEADMAN", link)[0] == "Navegando (Nav2)"
    assert estado_barra("OK", link)[0] == "Navegando (Nav2)"
    link.nav = None
    assert estado_barra("NO_DEADMAN", link)[0] == "Sticks bloqueados"
    assert estado_barra("ESTOP", link)[0].startswith("PARO")              # el paro siempre manda


def test_textos_v17_rutina_brazo_y_paro():
    from deck_teleop.textos import aviso_paro_brazo, estado_barra, linea_brazo_rutina
    link = LinkStatus(connected=True, ready=True)
    link.other_publishers, link.other_active = 2, False
    assert estado_barra("NO_DEADMAN", link)[0] == "Detenido: mantén LB para mover"
    link.rutina = {"ocupado": True, "paso": "AGARRANDO"}
    assert estado_barra("NO_DEADMAN", link)[0] == "Rutina del equipo en curso"
    link.cobot = {"homing": True, "en_trabajo": True, "ocupado": False, "paro_amr": False}
    assert linea_brazo_rutina(link) == "Brazo: en trabajo · Rutina: AGARRANDO"
    link.stop_results = {"cobot": (True, "ok", 0.0), "rutina": (True, "ok", 0.0)}
    assert aviso_paro_brazo(link, 1.0) == ("Paro: brazo congelado y rutina detenida", "verde")
    link.stop_results = {"cobot": (False, "servicio no disponible", 0.0)}
    assert aviso_paro_brazo(link, 1.0)[1] == "rojo"
    assert aviso_paro_brazo(link, 20.0) is None


# ---------------------------------------------------------------- cámara (ICD v1.8)
def test_protocolo_camera_e_image():
    import base64 as b64
    m = protocol.camera(True, 3, 320)
    assert m["t"] == "camera" and m["on"] is True and m["fps"] == 3 and m["max_w"] == 320
    assert "fps" not in protocol.camera(False)
    link = LinkStatus()
    img = protocol.decode(json.dumps({"v": 2, "t": "image", "seq": 4, "w": 320, "h": 180, "fmt": "jpeg",
                                      "age_ms": 90, "data": b64.b64encode(b"jpeg").decode()}))
    protocol.apply(img, link, now=5.0)
    assert link.image == (4, 320, 180, b"jpeg", 90.0) and link.image_rx == 5.0
    protocol.apply({"v": 2, "t": "state", "camera": {"available": True, "on": True}}, link, now=5.0)
    assert link.camera["available"] is True


def test_ciclo_de_vistas():
    from deck_teleop.textos import siguiente_vista
    assert [siguiente_vista(v) for v in ("general", "amr", "cobot")] == ["amr", "cobot", "general"]


def test_pedido_de_camara_por_vista():
    from deck_teleop.textos import pedido_camara
    assert pedido_camara(True, True, "general", 3, 2) == (True, 2)    # miniatura
    assert pedido_camara(True, True, "cobot", 3, 2) == (True, 3)      # en grande
    assert pedido_camara(True, True, "amr", 3, 2) == (False, None)    # navegación: WiFi libre
    assert pedido_camara(True, False, "general", 3, 2) == (False, None)
    assert pedido_camara(False, True, "general", 3, 2) == (False, None)


def test_estado_de_la_camara():
    from deck_teleop.textos import estado_camara
    link = LinkStatus(connected=True, ready=True)
    link.camera = {"available": False, "on": True}
    assert estado_camara(link, 0.0)[0].startswith("Cámara del equipo apagada")
    link.camera = {"available": True, "on": True}
    assert estado_camara(link, 0.0)[1] == "gris"                # esperando imagen
    link.image, link.image_rx = (1, 320, 180, b"x", 100.0), 10.0
    texto, tono, edad = estado_camara(link, 10.2)
    assert tono == "verde" and abs(edad - 0.3) < 1e-6
    assert estado_camara(link, 11.5)[1] == "rojo"               # > 1 s: congelada


def test_config_camara():
    cfg = config.load(None)
    assert cfg.ui.camera and cfg.ui.camera_fps == 3 and cfg.ui.camera_fps_mini == 2
    assert cfg.ui.camera_max_w == 320
    with pytest.raises(ValueError):
        config.from_dict({"ui": {"camera_fps": 9}})


# ---------------------------------------------------------------- gemelo del cobot (ICD v1.9, ADR-0009)
# Referencias calculadas el 2026-12-01 con `puntos_plano` / `fk_cobot` del equipo (tlaloc_cobot/cinematica.py)
REF_COBOT = [
    ([0, -33.2, -16.9, -11.3], [(0.0, 0.1799), (0.3922, 0.3235), (0.0197, 0.3988), (0.2397, 0.3983)],
     (0.2397, -0.0755, 0.3983)),
    ([0, -29.8, -2.1, 0], [(0.0, 0.1799), (0.4, 0.3), (0.02, 0.3002), (0.24, 0.3001)], (0.24, -0.0755, 0.3001)),
    ([45, -90, -120, 30], [(0.0, 0.1799), (0.0946, 0.5867), (-0.1083, 0.908), (-0.0996, 0.6882)],
     (-0.017, -0.1238, 0.6882)),
    ([-60, -10, -200, -90], [(0.0, 0.1799), (0.417, 0.1574), (0.7175, -0.0751), (0.5829, -0.2491)],
     (0.2261, -0.5426, -0.2491)),
]


@pytest.mark.parametrize("q,plano,tcp", REF_COBOT)
def test_cinematica_igual_a_la_del_equipo(q, plano, tcp):
    from deck_teleop import cobot
    for (r, z), (rr, zr) in zip(cobot.puntos_plano(q), plano):
        assert abs(r - rr) < 1e-3 and abs(z - zr) < 1e-3
    x, y, z = cobot.a_robot(q, cobot.puntos_plano(q)[3])        # TCP en base_link
    bx, by, bz = cobot.BASE_EN_ROBOT
    assert abs(x - bx - tcp[0]) < 1e-3 and abs(y - by - tcp[1]) < 1e-3 and abs(z - bz - tcp[2]) < 1e-3


def test_gemelo_avisa_tramos_cerca_del_cuerpo():
    from deck_teleop import cobot
    assert cobot.tramos_cerca([0, -33.2, -16.9, -11.3]) == []        # transporte: lejos de todo
    assert cobot.tramos_cerca([-60, -10, -200, -90])                  # pinza bajo el piso
    assert cobot.fuera_de_limites([0, 10, -5, 0]) == [1]


def test_apply_cobot_joints():
    link = LinkStatus()
    m = protocol.decode('{"v":2,"t":"cobot_joints","q":[0.0,-33.2,-16.9,-11.3],"pinza":"cerrada","age_ms":40}')
    protocol.apply(m, link, now=3.0)
    assert link.joints == ([0.0, -33.2, -16.9, -11.3], "cerrada", 40.0) and link.joints_rx == 3.0
    protocol.apply({"v": 2, "t": "cobot_joints", "q": [1, 2]}, link, now=4.0)      # mal formado: se ignora
    assert link.joints_rx == 3.0


def test_modo_del_amr():
    from deck_teleop.textos import modo_amr
    link = LinkStatus(connected=True, ready=True, armed=True, gate_state="ARMED")
    assert modo_amr("OK", link) == ("MANUAL · moviendo con los sticks", "verde")
    assert modo_amr("ESTOP", link)[1] == "rojo"
    link.nav = {"status": "EXECUTING", "owner": "other"}
    assert modo_amr("NO_DEADMAN", link) == ("AUTÓNOMO · Nav2 (meta del equipo)", "azul")
    link.rutina = {"ocupado": True, "paso": "AGARRANDO"}
    assert modo_amr("NO_DEADMAN", link)[0] == "AUTÓNOMO · Rutina: AGARRANDO"
    assert modo_amr("OK", LinkStatus())[0] == "Sin conexión con la NUC"
