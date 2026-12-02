"""Pruebas del núcleo del puente (sin ROS). Ejecutar: python3 -m pytest nuc_bridge/tests"""
import json
import re
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bridge  # noqa: E402
from bridge import BridgeCore, ZERO  # noqa: E402


def cmd(seq, x=0.0, y=0.0, z=0.0, **extra):
    m = {"v": 2, "t": "cmd", "seq": seq, "linear": {"x": x, "y": y, "z": 0.0},
         "angular": {"x": 0.0, "y": 0.0, "z": z}}
    m.update(extra)
    return json.dumps(m)


def estop(active):
    return json.dumps({"v": 2, "t": "estop", "active": active})


ARM = json.dumps({"v": 2, "t": "arm"})


def publishes(actions):
    return [v for k, v in actions if k == "publish"]


def calls(actions):
    return [v for k, v in actions if k == "call"]


def sends(actions, t=None):
    return [v for k, v in actions if k == "send" and (t is None or v["t"] == t)]


def armed_core():
    c = BridgeCore()
    c.process_lines([ARM], 0.0)
    c.on_arm_result(True, "ok")
    return c


# ---------------------------------------------------------------- arme
def test_no_publica_sin_arm_de_la_sesion():
    c = BridgeCore()
    assert publishes(c.process_lines([cmd(0, 0.1)], 0.0)) == []


def test_arm_publica_cero_llama_y_responde():
    c = BridgeCore()
    a = c.process_lines([ARM], 0.0)
    assert publishes(a) == [ZERO] and calls(a) == ["arm"]
    r = c.on_arm_result(True, "Rearmado")
    assert publishes(r) == [ZERO]                       # neutral tras armar
    assert sends(r, "arm_result")[0]["success"] is True
    assert c.session_armed


def test_arm_fallido_no_habilita():
    c = BridgeCore()
    c.process_lines([ARM], 0.0)
    r = c.on_arm_result(False, "paro activo")
    assert sends(r, "arm_result")[0] == {"v": 2, "t": "arm_result", "success": False,
                                         "message": "paro activo"}
    assert publishes(c.process_lines([cmd(0, 0.1)], 0.1)) == []


def test_arm_repetido_mientras_espera_se_ignora():
    c = BridgeCore()
    c.process_lines([ARM], 0.0)
    assert c.process_lines([ARM], 0.01) == []


# ---------------------------------------------------------------- cmd
def test_publica_cmd_armado():
    c = armed_core()
    assert publishes(c.process_lines([cmd(0, 0.1, -0.05, 0.3)], 0.0)) == [(0.1, -0.05, 0.3)]


def test_saturacion_ros06():
    c = armed_core()
    p = publishes(c.process_lines([cmd(0, 5.0, -5.0, 9.0)], 0.0))
    assert p == [(0.35, -0.35, 0.60)]


def test_valores_no_finitos_o_no_numericos_van_a_cero():
    c = armed_core()
    m = {"v": 2, "t": "cmd", "seq": 0, "linear": {"x": float("nan"), "y": "rapido"},
         "angular": {"z": float("inf")}}
    assert publishes(c.process_lines([json.dumps(m)], 0.0)) == [ZERO]


def test_anti_atraso_solo_aplica_el_ultimo_seq():
    c = armed_core()
    a = c.process_lines([cmd(1, 0.1), cmd(3, 0.3), cmd(2, 0.2)], 0.0)
    assert publishes(a) == [(0.3, 0.0, 0.0)]
    assert c.dropped == 2


def test_cmd_viejo_respecto_al_aplicado_se_descarta():
    c = armed_core()
    c.process_lines([cmd(5, 0.1)], 0.0)
    assert publishes(c.process_lines([cmd(4, 0.2)], 0.05)) == []
    assert c.dropped == 1


# ---------------------------------------------------------------- ROS-05
def test_descarta_json_invalido_v_y_t_desconocidos():
    c = armed_core()
    lines = ["no es json", json.dumps({"v": 1, "t": "cmd", "seq": 0}),
             json.dumps({"v": 2, "t": "baile"}), json.dumps([1, 2]),
             json.dumps({"v": 2, "t": "cmd"})]
    assert c.process_lines(lines, 0.0) == []


# ---------------------------------------------------------------- watchdog
def test_watchdog_publica_cero_una_vez():
    c = armed_core()
    c.process_lines([cmd(0, 0.2)], 0.0)
    assert ZERO not in publishes(c.tick(0.25))
    a = c.tick(0.31)
    assert publishes(a) == [ZERO]
    assert c.watchdog_fired
    assert publishes(c.tick(0.5)) == []          # no repite


def test_watchdog_no_actua_si_el_ultimo_fue_cero():
    c = armed_core()
    c.process_lines([cmd(0)], 0.0)
    assert publishes(c.tick(5.0)) == []


def test_watchdog_menor_que_el_del_gate():
    assert bridge.WATCHDOG_S < 0.5


# ---------------------------------------------------------------- e-stop
def test_estop_cero_desarma_e_ignora_cmd():
    c = armed_core()
    a = c.process_lines([estop(True)], 0.0)
    assert publishes(a) == [ZERO] and calls(a) == ["disarm"]
    assert publishes(c.process_lines([cmd(0, 0.1)], 0.1)) == []


def test_estop_repetido_no_vuelve_a_llamar_disarm():
    c = armed_core()
    c.process_lines([estop(True)], 0.0)
    assert calls(c.process_lines([estop(True)], 0.1)) == []


def test_liberar_estop_no_arma():
    c = armed_core()
    c.process_lines([estop(True)], 0.0)
    c.process_lines([estop(False)], 0.1)
    assert publishes(c.process_lines([cmd(0, 0.1)], 0.2)) == []


def test_estop_y_cmd_en_el_mismo_lote():
    c = armed_core()
    a = c.process_lines([cmd(0, 0.2), estop(True)], 0.0)
    assert (0.2, 0.0, 0.0) not in publishes(a)


# ---------------------------------------------------------------- ROS-02 (v1.7: por actividad)
def test_publicadores_callados_no_bloquean():
    c = armed_core()
    c.other_publishers = 3                      # ajuste_mesa, rutina, velocity_smoother… quietos
    c.update_activity(0.0)
    assert publishes(c.process_lines([cmd(0, 0.1)], 0.0)) == [(0.1, 0.0, 0.0)]


def test_mensaje_ajeno_bloquea_un_segundo():
    c = armed_core()
    c.on_topic_cmd((0.05, 0.0, 0.0), 0.0)       # otro nodo publicó
    assert c.other_active
    assert publishes(c.process_lines([cmd(0, 0.1)], 0.1)) == []
    c.tick(1.2)                                 # pasó más de 1 s sin mensajes ajenos
    assert not c.other_active
    assert publishes(c.process_lines([cmd(1, 0.1)], 1.2)) == [(0.1, 0.0, 0.0)]


def test_eco_propio_no_cuenta_como_ajeno():
    c = armed_core()
    for i in range(5):
        t = i * 0.05
        for v in publishes(c.process_lines([cmd(i, 0.1)], t)):
            c.note_published(v, t)
        c.on_topic_cmd((0.1, 0.0, 0.0), t + 0.01)   # eco del propio mensaje
    c.tick(0.3)
    assert not c.other_active


def test_eco_vencido_cuenta_como_ajeno():
    c = BridgeCore()
    c.note_published((0.1, 0.0, 0.0), 0.0)
    c.on_topic_cmd((0.1, 0.0, 0.0), 1.5)        # llegó demasiado tarde: no se puede saber
    assert c.other_active


def test_otro_nodo_en_movimiento_para():
    c = armed_core()
    c.process_lines([cmd(0, 0.1)], 0.0)
    c.on_topic_cmd((0.0, 0.0, 0.3), 0.02)
    assert publishes(c.tick(0.05)) == [ZERO]


def test_rutina_ocupada_bloquea_sticks():
    c = armed_core()
    c.on_rutina_estado('{"ocupado": true, "paso": "AGARRANDO"}', 0.0)
    assert publishes(c.process_lines([cmd(0, 0.1)], 0.0)) == []
    c.on_rutina_estado('{"ocupado": false, "paso": "LIBRE"}', 0.5)
    assert publishes(c.process_lines([cmd(1, 0.1)], 0.5)) == [(0.1, 0.0, 0.0)]


def test_estado_de_rutina_y_brazo_en_state():
    c = BridgeCore()
    c.on_rutina_estado('{"ocupado": false, "paso": "LIBRE", "ultimo": "x", "ok": true, "ciclos": 2}', 0.0)
    c.on_cobot_estado("homing=True homing_nxp=True en_trabajo=True ocupado=False pinza=cerrada "
                      "paro_amr=False q=[0.0 -27.0 -2.1 0.0] ultimo=Detenido con ! (ejes sostenidos)", 0.0)
    st = sends(c.tick(0.1), "state")[0]
    assert st["other_active"] is False
    assert st["rutina"] == {"ocupado": False, "paso": "LIBRE"}
    assert st["cobot"] == {"homing": True, "en_trabajo": True, "ocupado": False, "paro_amr": False,
                           "q": [0.0, -27.0, -2.1, 0.0]}
    c.last_state_tx = None
    st = sends(c.tick(5.0), "state")[0]          # sin mensajes nuevos: se vuelven desconocidos
    assert st["rutina"] is None and st["cobot"] is None


def test_parse_estados_invalidos():
    assert bridge.parse_rutina_estado("no es json") is None
    assert bridge.parse_rutina_estado('{"paso": "X"}') is None
    assert bridge.parse_cobot_estado("algo raro") is None
    c = bridge.parse_cobot_estado("homing=False homing_nxp=False en_trabajo=False ocupado=False "
                                  "pinza=? paro_amr=True q=[sin homing] ultimo=")
    assert c["homing"] is False and c["paro_amr"] is True and c["q"] is None


# ---------------------------------------------------------------- ROS-15: paro que congela el brazo
def stops(actions):
    return [v for k, v in actions if k == "stop"]


def test_estop_con_freeze_congela_el_brazo():
    c = armed_core()
    a = c.process_lines([json.dumps({"v": 2, "t": "estop", "active": True, "freeze_arm": True})], 0.0)
    assert stops(a) == ["cobot"]
    assert "disarm" in calls(a) and ZERO in publishes(a)


def test_estop_con_rutina_ocupada_la_detiene():
    c = armed_core()
    c.on_rutina_estado('{"ocupado": true, "paso": "YENDO_A_UR3"}', 0.0)
    a = c.process_lines([json.dumps({"v": 2, "t": "estop", "active": True, "freeze_arm": True})], 0.1)
    assert stops(a) == ["cobot", "rutina"]


def test_estop_sin_freeze_no_toca_el_brazo():
    c = armed_core()
    c.on_rutina_estado('{"ocupado": true, "paso": "AGARRANDO"}', 0.0)
    assert stops(c.process_lines([estop(True)], 0.1)) == []      # p. ej. reenvío al reconectar
    c2 = armed_core()
    assert stops(c2.process_lines([json.dumps({"v": 2, "t": "estop", "active": False,
                                               "freeze_arm": True})], 0.0)) == []


def test_stop_result():
    c = BridgeCore()
    m = sends(c.on_stop_result("cobot", True, "Detenido con !"), "stop_result")[0]
    assert m == {"v": 2, "t": "stop_result", "target": "cobot", "success": True,
                 "message": "Detenido con !"}


def test_nunca_otros_servicios_del_brazo():
    """ROS-15/19: nunca inicializar ni homing; a /cobot/cmd solo el formato `xyz` de la lista blanca."""
    src = open(bridge.__file__, encoding="utf-8").read()
    for prohibido in ("/cobot/inicializar", "/cobot/homing", "/rutina/ciclo", '"soltar', "'soltar",
                      '"perfil', '"gravedad', '"paralelo', "/tlaloc/estop"):
        assert prohibido not in src, prohibido
    assert bridge.ARM_ACTIONS == ("pinza_abrir", "pinza_cerrar", "trabajo", "rearmar")
    textos = re.findall(r'texto = ("[^"]*")', src)
    assert textos == ['"xyz %.1f %.1f %.1f"']             # único texto que se arma para /cobot/cmd

def test_ready_y_state():
    c = BridgeCore(ros_domain_id=37)
    r = sends(c.ready(), "ready")[0]
    assert r["topic"] == "/cmd_vel_nav" and r["msg_type"] == "geometry_msgs/msg/Twist"
    assert r["gate_state"] is None and r["ros_domain_id"] == 37
    assert len(sends(c.tick(0.0), "state")) == 1
    assert sends(c.tick(0.5), "state") == []
    assert len(sends(c.tick(1.0), "state")) == 1


def test_eof_publica_cero():
    c = armed_core()
    c.process_lines([cmd(0, 0.2)], 0.0)
    assert publishes(c.on_eof()) == [ZERO]
    assert not c.moving


# ---------------------------------------------------------------- ROS-10
def test_find_stale_bridges_solo_puentes_del_proyecto():
    from bridge import find_stale_bridges
    procs = [
        (10, 1000, ["python3", "-u", "/home/c/deck_teleop/bridge.py"]),          # puente viejo
        (11, 1000, ["/usr/bin/python3", "-u", "/home/c/deck_teleop/bridge.py"]),  # otro viejo
        (20, 1000, ["python3", "-u", "/home/c/deck_teleop/bridge.py"]),          # yo
        (21, 1000, ["bash", "-c", "exec python3 -u ~/deck_teleop/bridge.py"]),   # shell de la sesión
        (30, 1000, ["python3", "/opt/ros/jazzy/lib/x/cmd_vel_bridge"]),          # del equipo
        (31, 1000, ["python3", "/home/c/tlaloc_ws/src/bridge.py"]),              # otro bridge.py
        (40, 0, ["python3", "-u", "/root/deck_teleop/bridge.py"]),               # otro usuario
        (50, 1000, []),
    ]
    assert find_stale_bridges(procs, self_pid=20, uid=1000, ancestors={21}) == [10, 11]


# ---------------------------------------------------------------- ROS-11 telemetría
import math as _m


def test_reduce_scan_aplica_la_tf_del_lidar():
    from bridge import reduce_scan
    # un solo punto a 1 m en el eje +x del LiDAR; LiDAR girado +90° y 0.185 m adelante
    r = reduce_scan(0.0, 0.01, [1.0], 0.15, 12.0, tf=(0.185, 0.0, _m.pi / 2))
    k = [i for i, v in enumerate(r) if v]
    assert len(r) == 360 and len(k) == 1
    # en base_link el punto queda en (0.185, 1.0): a la izquierda (~79.5°), a ~1.017 m
    ang = -180 + k[0] * 1
    assert 78 <= ang <= 80 and r[k[0]] == round(_m.hypot(0.185, 1.0) * 100)


def test_reduce_scan_ignora_invalidos_y_toma_el_mas_cercano():
    from bridge import reduce_scan
    ranges = [float("inf"), float("nan"), 0.05, 20.0, 2.0, 1.0]
    r = reduce_scan(0.0, 0.001, ranges, 0.15, 12.0, tf=(0.0, 0.0, 0.0))
    assert [v for v in r if v] == [100]          # solo el más cercano del sector de 0°


def test_telemetria_limitada_y_desactivable():
    c = BridgeCore()
    assert sends(c.on_odom(0.1, 0.0, 0.2, 0.0), "odom")[0]["vx"] == 0.1
    assert c.on_odom(0.1, 0.0, 0.2, 0.05) == []                    # < 0.1 s
    assert len(sends(c.on_odom(0.1, 0.0, 0.2, 0.11), "odom")) == 1
    m = sends(c.on_scan([0] * 180, 12.0, 0.0), "scan")[0]
    assert m["step_deg"] == 2 and m["frame"] == "base_link" and len(m["r_cm"]) == 180
    assert c.on_scan([0] * 180, 12.0, 0.1) == []                   # < 0.2 s
    off = BridgeCore(telemetry=False)
    assert off.on_odom(1, 0, 0, 0.0) == [] and off.on_scan([0] * 180, 12.0, 0.0) == []


# ---------------------------------------------------------------- ROS-12 mapa, pose y batería
def _mapa_en(tmp_path, w=4, h=3):
    # PGM de arriba hacia abajo: fila superior ocupada (0), resto libre (254), una celda desconocida (205)
    px = bytes([0] * w + [254] * w + [254, 205] + [254] * (w - 2))
    (tmp_path / "m.pgm").write_bytes(b"P5\n# comentario\n%d %d\n255\n" % (w, h) + px)
    (tmp_path / "m.yaml").write_text("image: m.pgm\nmode: trinary\nresolution: 0.050\n"
                                     "origin: [-2.235, -4.650, 0]\nnegate: 0\n"
                                     "occupied_thresh: 0.65\nfree_thresh: 0.196\n")
    return tmp_path / "m.yaml"


def test_load_map_y_mensaje(tmp_path):
    import base64, zlib
    from bridge import load_map, map_message
    m = load_map(str(_mapa_en(tmp_path)))
    assert (m["width"], m["height"], m["resolution"]) == (4, 3, 0.05)
    assert m["origin"] == [-2.235, -4.65, 0.0]
    # fila 0 = abajo: la fila ocupada del PGM (arriba) queda al final
    assert m["cells"][-4:] == bytes([100] * 4)
    assert m["cells"][:4] == bytes([0, 255, 0, 0])
    msg = map_message(m, {"INICIO": [0.0, 0.12, 1.2]})
    assert zlib.decompress(base64.b64decode(msg["cells"])) == m["cells"]
    assert msg["t"] == "map" and msg["zones"]["INICIO"] == [0.0, 0.12, 1.2]


def test_find_default_map_y_zonas(tmp_path):
    from bridge import find_default_map, load_zones
    _mapa_en(tmp_path)
    (tmp_path / "otra.yaml").write_text("zonas: {}\n")            # no es mapa
    assert find_default_map(str(tmp_path)).endswith("m.yaml")
    (tmp_path / "zonas.yaml").write_text(
        "zonas:\n  INICIO: {x: 0.0, y: 0.12, yaw_deg: 1.2}\n  UR3: {x: null, y: null, yaw_deg: null}\n")
    assert load_zones(str(tmp_path / "zonas.yaml")) == {"INICIO": [0.0, 0.12, 1.2]}
    assert load_zones(str(tmp_path / "no_existe.yaml")) == {}


def test_bateria_en_state_y_pose_limitada():
    c = BridgeCore()
    c.on_battery(24.83, 0.84)
    c.battery_level = "OK"
    st = c.state_msg()
    assert (st["battery_v"], st["battery_pct"], st["battery_level"]) == (24.83, 84, "OK")
    c.on_battery(float("nan"), float("nan"))
    assert c.state_msg()["battery_v"] is None and c.state_msg()["battery_pct"] is None
    assert sends(c.on_pose(1.0, 2.0, 0.5, "odom", 0.0), "pose")[0]["frame"] == "odom"
    assert c.on_pose(1.0, 2.0, 0.5, "odom", 0.1) == []
    assert BridgeCore(telemetry=False).on_pose(0, 0, 0, "map", 0.0) == []


# ---------------------------------------------------------------- ROS-13 meta de Nav2
def test_nav_meta_ruta_y_estado():
    from bridge import decimate
    assert decimate(list(range(200)), 60)[0] == 0 and decimate(list(range(200)), 60)[-1] == 199
    assert len(decimate(list(range(200)), 60)) == 60
    c = BridgeCore()
    assert c.nav_tick(0.0) == []                                   # sin Nav2: nada
    c.on_plan([(0.0, 0.0, 0.0), (1.0, 0.5, 0.0), (2.0, -0.8, 1.57)])
    c.on_nav_status(2)
    c.on_nav_feedback(2.3, 14.2)
    m = sends(c.nav_tick(0.0), "nav")[0]
    assert m["status"] == "EXECUTING" and m["goal"] == [2.0, -0.8, 1.57]
    assert m["path"][-1] == [2.0, -0.8] and m["remaining_m"] == 2.3 and m["eta_s"] == 14
    assert c.nav_tick(0.2) == []                                   # ≤ 2 Hz
    assert len(sends(c.nav_tick(0.6), "nav")) == 1                 # activa: sigue enviando
    c.on_nav_status(4)                                             # llegó
    m = sends(c.nav_tick(1.2), "nav")[0]
    assert m["status"] == "SUCCEEDED" and m["remaining_m"] is None
    assert c.nav_tick(2.0) == []                                   # terminada y sin cambios: silencio


# ---------------------------------------------------------------- ROS-14 metas desde la Deck
def _goal(t, gid=1, **kw):
    m = {"v": 2, "t": t, "id": gid, "x": 4.6, "y": 2.2, "yaw": 1.57}
    m.update(kw)
    return json.dumps(m)


def test_can_send_prioridad_del_equipo():
    c = BridgeCore()
    assert c.can_send()[0] is False                                    # Nav2 no disponible
    c.set_nav_clients(["deck_teleop_bridge", "bt_navigator"], True)    # internos no cuentan
    assert c.can_send() == (True, None)
    c.set_nav_clients(["optix_bridge", "deck_teleop_bridge"], True)
    assert c.can_send() == (False, "Optix conectado")
    c.set_nav_clients(["rviz_navigation_dialog_action_client"], True)
    assert c.can_send() == (False, "RViz conectado")
    # ROS-14 v1.7: la rutina del equipo siempre es cliente; solo bloquea ocupada o sin estado
    c.set_nav_clients(["rutina"], True)
    assert c.can_send() == (False, "rutina sin estado")
    c.on_rutina_estado('{"ocupado": false, "paso": "LIBRE"}', 0.0)
    assert c.can_send() == (True, None)
    c.on_rutina_estado('{"ocupado": true, "paso": "FOTO_A"}', 0.1)
    assert c.can_send() == (False, "rutina ocupada (FOTO_A)")
    c.on_rutina_estado('{"ocupado": false, "paso": "LIBRE"}', 0.2)
    c.set_nav_clients(["rutina", "optix_bridge"], True)
    assert c.can_send() == (False, "Optix conectado")
    c.set_nav_clients([], True)
    c.on_nav_statuses([(b"ajena", 2, (10, 0))])                        # meta ajena en curso
    assert c.can_send() == (False, "meta de otro cliente en curso")
    c.on_nav_statuses([(b"ajena", 4, (10, 0))])                        # terminó
    assert c.can_send() == (True, None)


def test_goal_msgs_bloqueados_y_permitidos():
    c = BridgeCore()
    c.set_nav_clients(["optix_bridge"], True)
    r = sends(c.process_lines([_goal("goal_send")], 0.0), "goal_result")[0]
    assert r == {"v": 2, "t": "goal_result", "id": 1, "accepted": False, "reason": "Optix conectado"}
    r = sends(c.process_lines([_goal("goal_check", 2)], 0.0), "goal_check_result")[0]
    assert r["ok"] is False and r["id"] == 2
    c.set_nav_clients([], True)
    a = c.process_lines([_goal("goal_check", 3)], 0.0)
    assert a == [("nav_check", {"id": 3, "x": 4.6, "y": 2.2, "yaw": 1.57})]
    a = c.process_lines([_goal("goal_send", 4)], 0.0)
    assert a[0][0] == "nav_send"
    malo = sends(c.process_lines([_goal("goal_send", 5, x="nada")], 0.0), "goal_result")[0]
    assert malo["accepted"] is False and malo["reason"] == "coordenadas inválidas"


def test_solo_cancela_metas_propias():
    c = armed_core()
    c.set_nav_clients([], True)
    c.on_nav_statuses([(b"ajena", 2, (1, 0))])
    assert c.process_lines([json.dumps({"v": 2, "t": "goal_cancel", "id": 1})], 0.0) == []
    a = c.process_lines([estop(True)], 0.1)
    assert ("call", "disarm") in a and ("nav_cancel_own", None) not in a   # paro: desarma, no cancela ajena
    c2 = armed_core()
    c2.set_nav_clients([], True)
    c2.own_uuids.add(b"mia")
    c2.on_nav_statuses([(b"mia", 2, (1, 0))])
    assert c2.process_lines([json.dumps({"v": 2, "t": "goal_cancel", "id": 1})], 0.0) == [("nav_cancel_own", None)]
    assert ("nav_cancel_own", None) in c2.on_eof()
    n = sends(c2.nav_tick(0.0), "nav")[0]
    assert n["owner"] == "deck" and n["can_send"] is True


# ---------------------------------------------------------------- ROS-17: cámara bajo demanda (v1.8)
def cam(on, **kw):
    m = {"v": 2, "t": "camera", "on": on}
    m.update(kw)
    return json.dumps(m)


def test_camera_on_off_crea_y_destruye_la_suscripcion():
    c = BridgeCore()
    a = c.process_lines([cam(True, fps=3, max_w=320)], 0.0)
    assert ("camera", True) in a and c.camera_on and c.camera_fps == 3
    assert c.process_lines([cam(True)], 0.1) == []                # repetido: nada nuevo
    assert ("camera", False) in c.process_lines([cam(False)], 0.2)


def test_camera_satura_fps_y_ancho():
    c = BridgeCore()
    c.process_lines([cam(True, fps=30, max_w=5000)], 0.0)
    assert c.camera_fps == 5 and c.camera_max_w == 1280
    c.process_lines([cam(True, fps=0, max_w="x")], 0.0)
    assert c.camera_fps == 1 and c.camera_max_w == 320


def test_frame_due_respeta_fps_y_solo_con_camara():
    c = BridgeCore()
    assert not c.frame_due(0.0)                                  # sin pedir la cámara: nunca
    c.process_lines([cam(True, fps=2)], 0.0)
    assert c.frame_due(0.0)
    c.image_msg("x", 320, 180, 10, 0.0)
    assert not c.frame_due(0.3) and c.frame_due(0.5)


def test_image_msg_y_state_camera():
    c = BridgeCore()
    c.camera_available = True
    c.process_lines([cam(True)], 0.0)
    m = c.image_msg("QUJD", 320, 180, 85.4, 0.0)
    assert m == {"v": 2, "t": "image", "seq": 1, "w": 320, "h": 180, "fmt": "jpeg", "age_ms": 85,
                 "data": "QUJD"}
    st = sends(c.tick(0.1), "state")[0]
    assert st["camera"]["available"] is True and st["camera"]["on"] is True
    c.on_eof()
    assert c.camera_on is False


def test_jpeg_size():
    # JPEG mínimo: SOI, APP0 corto, SOF0 con alto 180 y ancho 320
    sof = bytes([0xFF, 0xC0, 0x00, 0x11, 0x08, 0x00, 0xB4, 0x01, 0x40]) + bytes(11)
    data = bytes([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x04, 0x00, 0x00]) + sof + bytes([0xFF, 0xD9])
    assert bridge.jpeg_size(data) == (320, 180)
    assert bridge.jpeg_size(b"no es jpeg") is None


def test_nunca_abre_la_camara():
    """ROS-17: el puente no abre /dev/video* ni lanza nodos de cámara."""
    src = open(bridge.__file__, encoding="utf-8").read()
    for prohibido in ("/dev/video", "VideoCapture", "v4l2_camera", "camera_node", "camera.launch"):
        assert prohibido not in src


# ---------------------------------------------------------------- ROS-18: ángulos del cobot (v1.9)
def test_cobot_joints_tasa_y_cambio_minimo():
    c = BridgeCore()
    c.on_cobot_estado("homing=True homing_nxp=True en_trabajo=False ocupado=False pinza=cerrada "
                      "paro_amr=False q=[0.0 -33.2 -16.9 -11.3] ultimo=x", 0.0)
    q = [0.0, -33.2, -16.9, -11.3]
    m = sends(c.on_joints(q, 40.0, 0.0), "cobot_joints")[0]
    assert m == {"v": 2, "t": "cobot_joints", "q": q, "pinza": "cerrada", "age_ms": 40}
    assert c.on_joints([0.0, -30.0, -16.9, -11.3], 0, 0.1) == []        # < 0.2 s: espera
    assert sends(c.on_joints([0.0, -30.0, -16.9, -11.3], 0, 0.25), "cobot_joints")   # cambió: ≤ 5 Hz
    assert c.on_joints([0.0, -30.05, -16.9, -11.3], 0, 0.6) == []       # cambio < 0.2°: espera al segundo
    assert sends(c.on_joints([0.0, -30.05, -16.9, -11.3], 0, 1.3), "cobot_joints")   # 1 Hz de todos modos


def test_cobot_joints_ignora_datos_malos_y_sin_telemetria():
    assert BridgeCore().on_joints([0.0, float("nan"), 0.0, 0.0], 0, 0.0) == []
    assert BridgeCore().on_joints([0.0, 0.0], 0, 0.0) == []
    assert BridgeCore(telemetry=False).on_joints([0.0] * 4, 0, 0.0) == []


# ---------------------------------------------------------------- control del cobot (ROS-19)
COBOT_OK = "homing=True homing_nxp=True en_trabajo=True ocupado=False pinza=cerrada paro_amr=False q=[0.0 -29.8 -2.1 0.0] ultimo=listo"
Q_TRABAJO = [0.0, -29.8, -2.1, 0.0]


def am(t, **kw):
    m = {"v": 2, "t": t}
    m.update(kw)
    return json.dumps(m)


def brazo_listo(now=0.0):
    c = BridgeCore()
    c.on_cobot_estado(COBOT_OK, now)
    c.on_joints(Q_TRABAJO, 0, now)
    c.cmd_channel = True
    return c


def en_modo_brazo(now=0.0):
    c = brazo_listo(now)
    a = c.process_lines([am("cobot_mode", on=True)], now)
    assert sends(a, "cobot_mode_result")[0]["ok"] is True
    return c


def arm_results(a):
    return sends(a, "cobot_result")


def test_entrar_al_modo_brazo_desarma_la_base_y_deja_de_publicar():
    c = brazo_listo()
    c.process_lines([ARM], 0.0)
    c.on_arm_result(True, "ok")
    a = c.process_lines([am("cobot_mode", on=True)], 0.1)
    assert publishes(a) == [ZERO] and calls(a) == ["disarm"] and c.arm_mode
    assert publishes(c.process_lines([cmd(5, 0.1)], 0.2)) == []        # en BRAZO no se publica en la base
    r = c.process_lines([ARM], 0.3)
    assert sends(r, "arm_result")[0]["success"] is False and calls(r) == []


def test_condiciones_para_entrar_al_modo_brazo():
    casos = [
        (lambda c: setattr(c, "cobot", None), "sin estado del brazo"),
        (lambda c: c.on_cobot_estado(COBOT_OK.replace("homing=True", "homing=False"), 0), "sin homing"),
        (lambda c: c.on_cobot_estado(COBOT_OK.replace("paro_amr=False", "paro_amr=True"), 0), "paro del AMR"),
        (lambda c: c.on_cobot_estado(COBOT_OK.replace("ocupado=False", "ocupado=True"), 0), "ocupado"),
        (lambda c: c.on_rutina_estado('{"ocupado": true, "paso": "AGARRANDO"}', 0), "rutina ocupada"),
        (lambda c: setattr(c, "foreign_active", True), "meta de Nav2"),
        (lambda c: setattr(c, "nav_clients", ["optix_bridge"]), "Optix"),
        (lambda c: setattr(c, "cmd_channel", False), "permitir_cmd_texto"),
        (lambda c: setattr(c, "moving", True), "base se está moviendo"),
    ]
    for prep, texto in casos:
        c = brazo_listo()
        prep(c)
        r = sends(c.process_lines([am("cobot_mode", on=True)], 0.0), "cobot_mode_result")[0]
        assert r["ok"] is False and texto in r["reason"] and not c.arm_mode, texto
        assert texto in c.state_msg()["cobot_ctl"]["blocked_reason"]


def test_arm_move_publica_solo_texto_de_lista_blanca():
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    a = c.process_lines([am("cobot_move", id=1, xyz=[300, -75.5, 330])], 1.05)
    assert [v for k, v in a if k == "arm_cmd"] == ["xyz 300.0 -75.5 330.0"]
    assert arm_results(a)[0]["stage"] == "sent" and c.state_msg()["cobot_ctl"]["busy"]
    # la respuesta de otro comando (p. ej. de la rutina) no cuenta
    assert c.on_cobot_respuesta(json.dumps({"cmd": "q 0 -27 -2.1", "ok": True}), 2.0) == []
    r = arm_results(c.on_cobot_respuesta(json.dumps({"cmd": "xyz 300.0 -75.5 330.0", "ok": True,
                                                      "lineas": ["[MOVE] OK"]}), 2.1))[0]
    assert r == {"v": 2, "t": "cobot_result", "id": 1, "stage": "done", "ok": True, "reason": None,
                 "lines": ["[MOVE] OK"]}
    assert c.arm_busy is None


def test_arm_move_rechazos():
    c = en_modo_brazo()
    def mover(xyz, now, hold=True, **kw):
        if hold:
            c.process_lines([am("cobot_hold")], now - 0.05)
        a = c.process_lines([am("cobot_move", id=int(now * 10), xyz=xyz, **kw)], now)
        assert not [k for k, _ in a if k == "arm_cmd"]
        return arm_results(a)[0]["reason"]
    assert "deadman" in mover([300, -75.5, 330], 1.0, hold=False)
    assert "alcance" in mover([2000 - 1, 0, 0], 2.0)
    assert "inválido" in mover(["soltar", 0, 0], 3.0)
    assert "inválido" in mover([float("nan"), 0, 0], 4.0)
    assert "cerca" in mover([450, -75.5, -150], 5.0)                 # bajo el chasis / LiDAR
    assert "confirmar" in mover([690, -100, 466], 6.0)               # lejos del TCP actual
    c.process_lines([am("cobot_hold")], 6.95)
    assert [k for k, _ in c.process_lines([am("cobot_move", id=70, xyz=[690, -100, 466], confirmed=True)], 7.0)
            if k == "arm_cmd"]


def test_fuera_del_modo_y_texto_libre_rechazados():
    c = brazo_listo()
    c.process_lines([am("cobot_hold")], 0.0)
    a = c.process_lines([am("cobot_move", id=1, xyz=[300, -75.5, 330])], 0.05)
    assert arm_results(a)[0]["reason"] == "no está en modo BRAZO"
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    for accion in ("soltar", "homing", "inicializar", "perfil 90 90", None):
        a = c.process_lines([am("cobot_action", id=2, action=accion)], 1.05)
        assert arm_results(a)[0]["reason"] == "acción no permitida" and not [k for k, _ in a if k == "arm_srv"]


def test_soltar_lb_o_perder_arm_hold_congela_el_brazo():
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    c.process_lines([am("cobot_move", id=1, xyz=[300, -75.5, 330])], 1.05)
    a = c.process_lines([am("cobot_stop")], 1.2)
    assert ("stop", "cobot") in a and arm_results(a)[0]["stage"] == "stopped"
    c.process_lines([am("cobot_hold")], 2.0)
    c.process_lines([am("cobot_move", id=2, xyz=[300, -75.5, 330])], 2.05)
    assert ("stop", "cobot") not in c.tick(2.4)                       # 0.4 s sin hold: aún bien
    a = c.tick(2.6)                                                  # 0.6 s: se perdió el deadman
    assert ("stop", "cobot") in a and arm_results(a)[0]["reason"] == "sin deadman (cobot_hold)"


def test_eof_y_paro_b_congelan_solo_si_hay_algo_propio():
    c = en_modo_brazo()
    assert ("stop", "cobot") not in c.on_eof()                       # nada en curso: no toca el brazo
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    c.process_lines([am("cobot_move", id=1, xyz=[300, -75.5, 330])], 1.05)
    assert ("stop", "cobot") in c.on_eof()
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    c.process_lines([am("cobot_move", id=1, xyz=[300, -75.5, 330])], 1.05)
    a = c.on_estop(True, freeze_arm=True)
    assert a.count(("stop", "cobot")) == 1 and arm_results(a)[0]["stage"] == "stopped"
    c.process_lines([am("cobot_hold")], 2.0)
    assert "paro B" in arm_results(c.process_lines([am("cobot_move", id=3, xyz=[300, -75.5, 330])], 2.05))[0]["reason"]


def test_sale_solo_del_modo_si_el_equipo_empieza_algo():
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    c.process_lines([am("cobot_move", id=1, xyz=[300, -75.5, 330])], 1.05)
    c.on_rutina_estado('{"ocupado": true, "paso": "AGARRANDO"}', 1.1)
    a = c.tick(1.2)
    assert ("stop", "cobot") in a and ("stop", "rutina") not in a     # nunca detiene la rutina por esto
    r = sends(a, "cobot_mode_result")[0]
    assert r["on"] is False and r["reason"] == "rutina ocupada" and not c.arm_mode


def test_acciones_y_rearmar():
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    a = c.process_lines([am("cobot_action", id=5, action="pinza_abrir")], 1.05)
    assert [v for k, v in a if k == "arm_srv"] == [(5, "pinza_abrir")]
    assert arm_results(c.on_arm_srv_result(5, True, "PINZA OK"))[0]["stage"] == "done"
    # rearmar no exige deadman, pero sí que no haya paro del AMR
    a = c.process_lines([am("cobot_action", id=6, action="rearmar")], 10.0)
    assert [v for k, v in a if k == "arm_srv"] == [(6, "rearmar")]
    assert ("stop", "cobot") not in c.tick(11.0)                      # rearmar no se "congela" por el deadman
    c.on_arm_srv_result(6, True, "Rearme enviado")
    c.on_cobot_estado(COBOT_OK.replace("paro_amr=False", "paro_amr=True"), 12.0)
    c.arm_mode = True
    a = c.process_lines([am("cobot_action", id=7, action="rearmar")], 12.0)
    assert arm_results(a)[0]["stage"] == "rejected"


def test_cobot_py_del_puente_es_copia_exacta_del_de_la_deck():
    raiz = os.path.join(os.path.dirname(__file__), "..", "..")
    with open(os.path.join(raiz, "nuc_bridge", "cobot.py"), "rb") as a, \
            open(os.path.join(raiz, "deck", "deck_teleop", "cobot.py"), "rb") as b:
        assert a.read() == b.read()


def test_ocupado_atrasado_de_la_orden_propia_no_bloquea():
    """/cobot/estado va a 2 Hz: justo después de terminar nuestra orden aún dice ocupado=True."""
    c = en_modo_brazo()
    c.process_lines([am("cobot_hold")], 1.0)
    c.process_lines([am("cobot_move", id=1, xyz=[240.0, -75.5, 320.0])], 1.05)
    c.on_cobot_respuesta(json.dumps({"cmd": "xyz 240.0 -75.5 320.0", "ok": True}), 3.0)
    c.on_cobot_estado(COBOT_OK.replace("ocupado=False", "ocupado=True"), 3.2)      # atrasado
    c.process_lines([am("cobot_hold")], 3.25)
    a = c.process_lines([am("cobot_move", id=2, xyz=[240.0, -75.5, 330.0])], 3.3)
    assert [k for k, _ in a if k == "arm_cmd"]
    c.on_cobot_respuesta(json.dumps({"cmd": "xyz 240.0 -75.5 330.0", "ok": True}), 4.0)
    c.on_cobot_estado(COBOT_OK.replace("ocupado=False", "ocupado=True"), 5.0)      # otro lo ocupa: sí cuenta
    c.process_lines([am("cobot_hold")], 5.05)
    a = c.process_lines([am("cobot_move", id=3, xyz=[240.0, -75.5, 320.0])], 5.1)
    assert sends(a, "cobot_result")[0]["reason"] == "brazo ocupado"


def test_destino_invalido_se_rechaza_por_su_motivo_aunque_este_ocupado():
    c = en_modo_brazo()
    c.on_cobot_estado(COBOT_OK.replace("ocupado=False", "ocupado=True"), 1.0)
    c.process_lines([am("cobot_hold")], 1.0)
    a = c.process_lines([am("cobot_move", id=1, xyz=[450, -75.5, -150])], 1.05)
    assert "cerca" in sends(a, "cobot_result")[0]["reason"]
