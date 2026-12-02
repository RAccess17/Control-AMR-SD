"""Pruebas del modo BRAZO de la Deck (ADR-0005 rev. 2, ICD v1.10). Sin pygame."""
from deck_teleop import cobot
from deck_teleop.armctl import ArmControl
from deck_teleop.models import GamepadState, LinkStatus

Q_TRABAJO = [0.0, -29.8, -2.1, 0.0]


def gp(*botones, **ejes):
    return GamepadState(connected=True, buttons=frozenset(botones), **ejes)


def link_brazo(mode=True, busy=False):
    lk = LinkStatus(connected=True, ready=True)
    lk.joints = (list(Q_TRABAJO), "cerrada", 0.0)
    lk.cobot_ctl = {"mode": mode, "busy": busy, "cmd_channel": True, "blocked_reason": None}
    return lk


def tipos(out):
    return [m["t"] for m in out]


def correr(ac, lk, pasos, t0=0.0, dt=0.05, safety="NO_DEADMAN"):
    """pasos: lista de GamepadState; devuelve todos los mensajes."""
    out, t = [], t0
    for g in pasos:
        out += ac.tick(g, lk, safety, t, dt)
        t += dt
    return out


def test_view_sostenido_1s_pide_entrar_y_salir():
    ac, lk = ArmControl(), link_brazo(mode=False)
    out = correr(ac, lk, [gp("back")] * 25)
    assert tipos(out) == ["cobot_mode"] and out[0]["on"] is True
    assert ac.cursor is not None and abs(ac.cursor[2] - cobot.tcp_mm(Q_TRABAJO)[2]) < 1e-6
    lk.cobot_ctl["mode"] = True
    out = correr(ac, lk, [gp()] + [gp("back")] * 25, t0=10)
    assert [m["on"] for m in out if m["t"] == "cobot_mode"] == [False]


def test_view_con_x_es_la_salida_y_nunca_cambia_de_modo():
    ac, lk = ArmControl(), link_brazo(mode=False)
    assert tipos(correr(ac, lk, [gp("back", "x")] * 50)) == []
    assert tipos(correr(ac, lk, [gp("back", "leftshoulder")] * 30, t0=5)) == []        # con LB, no


def test_deadman_hold_y_stop():
    ac, lk = ArmControl(), link_brazo()
    out = correr(ac, lk, [gp("leftshoulder")] * 10 + [gp()])
    assert tipos(out).count("cobot_hold") == 5 and tipos(out)[-1] == "cobot_stop"


def test_cursor_con_sticks_y_ir_con_lb_a():
    ac, lk = ArmControl(), link_brazo()
    correr(ac, lk, [gp()])
    z0 = ac.cursor[2]
    correr(ac, lk, [gp(ry=-1.0)] * 10, t0=1)            # stick der. arriba: sube 0.5 s a 150 mm/s
    assert 60 < ac.cursor[2] - z0 < 80
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "a")], t0=2)
    mv = [m for m in out if m["t"] == "cobot_move"]
    assert len(mv) == 1 and mv[0]["xyz"] == [round(v, 1) for v in ac.cursor] and mv[0]["confirmed"] is False


def test_sin_lb_a_no_mueve_y_destino_lejano_pide_confirmar():
    ac, lk = ArmControl(), link_brazo()
    correr(ac, lk, [gp()])
    assert "cobot_move" not in tipos(correr(ac, lk, [gp("a")], t0=1))
    ac.cursor = (690.0, -100.0, 466.0)
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "a")], t0=2)
    assert "cobot_move" not in tipos(out) and ac.confirm[0] == "move"
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "a")], t0=3)
    mv = [m for m in out if m["t"] == "cobot_move"]
    assert len(mv) == 1 and mv[0]["confirmed"] is True


def test_destino_invalido_no_se_envia():
    ac, lk = ArmControl(), link_brazo()
    correr(ac, lk, [gp()])
    ac.cursor = (450.0, -75.5, -150.0)                   # bajo el LiDAR / chasis
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "a")], t0=1)
    assert "cobot_move" not in tipos(out) and "cerca" in ac.message[0]


def test_pasos_cortos_desde_el_tcp():
    ac, lk = ArmControl(), link_brazo()
    tcp = cobot.tcp_mm(Q_TRABAJO)
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "dpad_up")])
    mv = [m for m in out if m["t"] == "cobot_move"][0]
    assert abs(mv["xyz"][2] - (tcp[2] + 10)) < 0.11 and abs(mv["xyz"][0] - tcp[0]) < 0.11
    ac.pending.clear()
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "dpad_left")], t0=1)
    mv = [m for m in out if m["t"] == "cobot_move"][0]
    assert abs(cobot.ik_mm(mv["xyz"])[0] - 2.0) < 0.1                # q1 + 2°


def test_una_orden_a_la_vez():
    ac, lk = ArmControl(), link_brazo(busy=True)
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "dpad_up")])
    assert "cobot_move" not in tipos(out)


def test_pinza_con_rb_sostenido():
    ac, lk = ArmControl(), link_brazo()
    out = correr(ac, lk, [gp("leftshoulder", "rightshoulder")] * 5 + [gp("leftshoulder", "rightshoulder", "a")])
    assert "cobot_action" not in tipos(out)                           # RB aún no 0.5 s
    out = correr(ac, lk, [gp("leftshoulder", "rightshoulder")] * 12 + [gp("leftshoulder", "rightshoulder", "a")], t0=5)
    acc = [m for m in out if m["t"] == "cobot_action"]
    assert [m["action"] for m in acc] == ["pinza_abrir"] and "cobot_move" not in tipos(out)


def test_pose_de_trabajo_desde_la_lista():
    ac, lk = ArmControl(), link_brazo()
    ac.select(0, lk, 0.0)
    out = correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "a")])
    assert [m["action"] for m in out if m["t"] == "cobot_action"] == ["trabajo"]


def test_guardar_y_borrar_puntos():
    ac, lk = ArmControl(), link_brazo()
    correr(ac, lk, [gp("paddle1")] * 5)
    assert ac.points == []                                            # toque corto: nada
    correr(ac, lk, [gp("paddle1")] * 15, t0=1)
    assert len(ac.points) == 1 and ac.points[0]["name"] == "P1" and ac.points_changed
    correr(ac, lk, [gp("paddle1")] * 30, t0=3)
    assert len(ac.points) == 1                                        # una vez por pulsación
    ac.select(1, lk, 5.0)
    assert ac.cursor == tuple(ac.points[0]["xyz"])
    correr(ac, lk, [gp("x")] * 25, t0=6)
    assert ac.points == []


def test_rearmar_con_start_sostenido_y_confirmacion():
    ac, lk = ArmControl(), link_brazo()
    out = correr(ac, lk, [gp("start")] * 35)
    assert "cobot_action" not in tipos(out) and ac.confirm[0] == "rearm"
    out = correr(ac, lk, [gp(), gp("a")], t0=5)
    assert [m["action"] for m in out if m["t"] == "cobot_action"] == ["rearmar"]
    ac.pending.clear()
    correr(ac, lk, [gp()] + [gp("start")] * 35, t0=10)
    out = correr(ac, lk, [gp(), gp("x")], t0=15)                      # X cancela
    assert "cobot_action" not in tipos(out) and ac.confirm is None


def test_fuera_del_modo_no_envia_nada_del_brazo():
    ac, lk = ArmControl(), link_brazo(mode=False)
    out = correr(ac, lk, [gp("leftshoulder", "a"), gp("leftshoulder", "dpad_up"), gp("paddle1")] * 10)
    assert tipos(out) == []


def test_resultados():
    ac, lk = ArmControl(), link_brazo()
    correr(ac, lk, [gp("leftshoulder"), gp("leftshoulder", "dpad_up")])
    (aid,) = ac.pending
    ac.on_result({"id": aid, "stage": "stopped", "ok": False, "reason": "deadman suelto"}, 1.0)
    assert ac.pending == {} and "rearmar" in ac.message[0]
    ac.on_mode_result({"on": False, "ok": True, "reason": "rutina ocupada"}, 2.0)
    assert "rutina ocupada" in ac.message[0]


# ---------------------------------------------------------------- gemelo 3D (ADR-0010)
def test_camara_3d_centro_y_orientacion():
    from deck_teleop import gemelo3d as g
    cam = g.Camara("Lado")
    p = cam.proyector(300, 200, 100)
    cx, cy, _ = p(*g.CENTRO)
    assert abs(cx - 300) < 1e-6 and abs(cy - 200) < 1e-6
    assert p(0.5, 0, 0.45)[0] > p(-0.5, 0, 0.45)[0]                 # Lado: el frente a la derecha
    assert p(0.05, 0, 1.0)[1] < p(0.05, 0, 0.0)[1]                   # arriba es arriba
    cam = g.Camara("Arriba")
    p = cam.proyector(300, 200, 100)
    assert p(0.5, 0, 0)[0] > p(-0.5, 0, 0)[0]


def test_escena_3d_como_el_amr_real_y_zoom():
    import math
    from deck_teleop import cobot, gemelo3d as g
    piezas = g.escena(Q_TRABAJO)
    tonos = {c[2] for pz in piezas for c in pz["caras"]}
    assert {"aluminio", "mdf", "lidar", "estop", "amarillo", "rueda", "rodillo",
            "aluminio_brazo", "blanco", "negro_brazo", "pinza"} <= tonos
    # carcasas de motor sobre el eje de su junta (hombro, codo y muñeca), corridas a lo largo de ese eje
    blancas = [pz for pz in piezas if {c[2] for c in pz["caras"]} == {"blanco", "negro_brazo"}
               and len(pz["caras"]) == 14]
    assert len(blancas) == 3
    pts = cobot.puntos_3d(Q_TRABAJO)
    eje = g._eje_junta(Q_TRABAJO)
    for pz, junta in zip(blancas, pts[1:4]):
        mn, mx = g._caja_de(pz)
        c = [(mn[k] + mx[k]) / 2 for k in range(3)]
        lam = sum((c[k] - junta[k]) * eje[k] for k in range(3))
        assert math.dist(c, [junta[k] + lam * eje[k] for k in range(3)]) < 1e-6
    cam = g.Camara("ISO")
    p = cam.proyector(0, 0, 100)
    items = g.proyectar(piezas, p, cam)
    n_caras = sum(len(pz["caras"]) for pz in piezas)
    assert 0 < len(items) < n_caras                                  # se omiten las caras de espaldas
    assert len(g.escena(None)) < len(piezas)                         # sin datos del brazo: solo el AMR
    # zoom: acercar agranda de verdad (antes `self.dist / zc` lo anulaba)
    a = cam.proyector(0, 0, 100)(0.6, 0, 0.45)[0]
    cam.zoom(2.0)
    b = cam.proyector(0, 0, 100)(0.6, 0, 0.45)[0]
    assert abs(b) > 1.5 * abs(a)
    cam.zoom(100)
    assert cam.dist == 1.4
    # la cámara nunca baja del piso: no se ven las caras inferiores
    cam.orbitar(0, -200)
    assert cam.pitch == 2.0 and cam.ojo()[2] > 0
    cam.orbitar(0, 200)
    assert cam.pitch == 89.0


def test_protocolo_v110():
    from deck_teleop import protocol
    lk = LinkStatus()
    protocol.apply({"v": 2, "t": "state", "cobot_ctl": {"mode": True, "busy": False}}, lk, now=1.0)
    assert lk.cobot_ctl["mode"] is True
    protocol.apply({"v": 2, "t": "cobot_mode_result", "on": False, "ok": True}, lk, now=2.0)
    assert lk.cobot_ctl["mode"] is False
    m = protocol.cobot_move(3, (300.04, -75.55, 330), True)
    assert m["t"] == "cobot_move" and m["xyz"] == [300.0, -75.5, 330.0] and m["confirmed"] is True
    assert protocol.decode('{"v":2,"t":"cobot_result","id":1}') is not None


def test_barra_superior_en_modo_brazo():
    from deck_teleop.textos import estado_barra
    lk = link_brazo()
    assert estado_barra("NO_DEADMAN", lk) == ("MODO BRAZO", "azul")
    assert estado_barra("ESTOP", lk)[1] == "rojo"                     # el paro manda


def test_puntos_se_guardan_y_cargan(tmp_path):
    from deck_teleop.armctl import load_points, save_points
    ruta = str(tmp_path / "puntos.json")
    pts = [{"name": "P1", "xyz": [300.0, -75.5, 330.0], "q": Q_TRABAJO}]
    save_points(pts, path=ruta)
    assert load_points(ruta) == pts
    assert load_points(str(tmp_path / "no.json")) == []


def test_controller_no_mueve_la_base_ni_arma_en_modo_brazo():
    from deck_teleop.config import from_dict
    from deck_teleop.controller import Controller
    lk = link_brazo()
    lk.armed = True
    c = Controller(from_dict({}))
    out = c.tick(gp("leftshoulder", ly=-1.0), lk, 0.0, 0.05)
    assert "cmd" not in tipos(out)
    out = c.tick(gp("start"), lk, 0.1, 0.05)
    assert "arm" not in tipos(out)


def test_ruedas_por_delante_del_chasis_desde_cualquier_angulo():
    """Captura real del 2026-12-02: la rueda delantera derecha quedaba tapada por el chasis."""
    from deck_teleop import cobot, gemelo3d as g
    piezas = g.escena([-1.0, -79.2, -253.4, -202.0])
    chasis = next(i for i, pz in enumerate(piezas) if pz["caras"][0][2] == "aluminio")
    ruedas = [i for i, pz in enumerate(piezas) if any(c[2] in ("rodillo", "rodillo_negro") for c in pz["caras"])]
    for yaw in range(-180, 180, 15):
        for pitch in (2, 25, 60):
            cam = g.Camara("ISO")
            cam.yaw, cam.pitch = yaw, pitch
            ojo = cam.ojo()
            p = cam.proyector(0, 0, 100)
            orden = g.orden_piezas(piezas, ojo, p)
            for r in ruedas:
                if not g._se_tocan(g._silueta(piezas[r], p), g._silueta(piezas[chasis], p)):
                    continue                     # no se tapan en pantalla: el orden no importa
                (x, y), lado = cobot.RUEDAS[ruedas.index(r)], None
                lado = 1 if y > 0 else -1
                # rueda del lado del ojo ⇒ se pinta después del chasis; del otro lado ⇒ antes
                if ojo[1] * lado > 0.1675:
                    assert orden.index(r) > orden.index(chasis), (yaw, pitch, r)
                elif ojo[1] * lado < -0.245:
                    assert orden.index(r) < orden.index(chasis), (yaw, pitch, r)


def test_orden_del_pintor_sin_ciclos():
    """Ninguna vista ni pose obliga a romper un ciclo (sería un error de orden visible)."""
    from deck_teleop import gemelo3d as g
    for q in ([-1.0, -79.2, -253.4, -202.0], Q_TRABAJO, [30, -70, -120, 40], [45, -90, -150, 0]):
        piezas = g.escena(q, True)
        cajas = [g._caja_de(x) for x in piezas]
        for yaw in range(-180, 180, 40):
            for pitch in (2, 40, 89):
                cam = g.Camara("ISO")
                cam.yaw, cam.pitch = yaw, pitch
                ojo, p = cam.ojo(), cam.proyector(0, 0, 100)
                sil = [g._silueta(x, p) for x in piezas]
                pos = {k: i for i, k in enumerate(g.orden_piezas(piezas, ojo, p))}
                for i in range(len(piezas)):
                    for j in range(len(piezas)):
                        if i != j and g._se_tocan(sil[i], sil[j]) and g.delante(cajas[i], cajas[j], ojo) is True:
                            assert pos[i] > pos[j], (q, yaw, pitch, i, j)


def test_rodillos_y_pedestal_como_el_amr_real():
    """Pedido del usuario (2026-12-02): rodillos blancos en delantera izquierda y trasera derecha, negros en
    las otras dos; chasis sólido; el pedestal no debe quedar detrás de la caja de MDF."""
    from deck_teleop import cobot, gemelo3d as g
    piezas = g.escena(Q_TRABAJO)
    ruedas = [pz for pz in piezas if any(c[2] in ("rodillo", "rodillo_negro") for c in pz["caras"])]
    colores = []
    for (x, y), pz in zip(cobot.RUEDAS, ruedas):
        blanca = any(c[2] == "rodillo" for c in pz["caras"])
        colores.append(("delantera" if x > 0 else "trasera", "izquierda" if y > 0 else "derecha", blanca))
    assert colores == [("delantera", "izquierda", True), ("delantera", "derecha", False),
                       ("trasera", "izquierda", False), ("trasera", "derecha", True)]
    chasis = [pz for pz in piezas if pz["caras"][0][2] == "aluminio"]
    assert len(chasis) == 1 and len(chasis[0]["caras"]) == 6            # una caja sólida
    mdf = next(pz for pz in piezas if pz["caras"][0][2] == "mdf")
    negras = [pz for pz in piezas if pz["caras"][0][2] == "negro"]
    ped = max(negras, key=lambda pz: g._caja_de(pz)[1][0] - g._caja_de(pz)[0][0])   # el más ancho (no las perillas)
    for yaw in range(-180, 180, 15):
        cam = g.Camara("ISO")
        cam.yaw = yaw
        ojo = cam.ojo()
        d = g.delante(g._caja_de(ped), g._caja_de(mdf), ojo)
        assert d is not None                                          # se separan: el orden es exacto
        assert d == (ojo[0] < -0.025)                                 # el pedestal va delante si el ojo está atrás


def test_soporte_q1_q2_vertical_y_piezas_unidas():
    """Fotos del 2026-12-02: el soporte del hombro sube vertical sobre el eje de q1; los tubos van a un lado de
    las carcasas (no las atraviesan) y ninguna pieza del brazo queda flotando."""
    import math
    from deck_teleop import cobot, gemelo3d as g
    for q in (Q_TRABAJO, [40.0, -60.0, -100.0, 20.0], [-1.0, -79.2, -253.4, -202.0]):
        piezas = g.escena(q, trozos=False)
        cajas = [g._caja_de(pz) for pz in piezas]
        bx, by, _ = cobot.BASE_EN_ROBOT
        soporte = next(c for pz, c in zip(piezas, cajas) if pz["caras"][0][2] == "blanco" and len(pz["caras"]) == 6
                       and c[0][2] > cobot.BASE_EN_ROBOT[2] + 0.05)
        cx, cy = (soporte[0][0] + soporte[1][0]) / 2, (soporte[0][1] + soporte[1][1]) / 2
        assert math.hypot(cx - bx, cy - by) < 0.01                    # sobre el eje de q1
        tubos = [pz for pz in piezas if pz["caras"][0][2] in ("aluminio_brazo", "cerca")]
        motores = [pz for pz in piezas if len(pz["caras"]) == 14 and pz["caras"][0][2] in ("blanco", "negro_brazo")]
        assert len(tubos) == 3 and len(motores) == 4
        for t_ in tubos:
            for m in motores:
                sep = g._plano_separador(t_, m, (9, 9, 9))
                if sep is None:
                    sep = g._plano_separador(m, t_, (9, 9, 9))
                assert sep is not None, q                          # el tubo no entra en la carcasa
        del_brazo = [k for k, pz in enumerate(piezas) if pz["caras"][0][2] in g.TONOS_BRAZO]
        for k in del_brazo:
            (a0, a1) = cajas[k]
            toca = any(all(a0[m] <= cajas[j][1][m] + 1e-6 and cajas[j][0][m] <= a1[m] + 1e-6 for m in range(3))
                       for j in range(len(piezas)) if j != k)
            assert toca, (q, k, piezas[k]["caras"][0][2])


def test_zbuffer_la_pieza_cercana_gana_aunque_se_crucen():
    """Z-buffer (ADR-0010 rev.): el resultado no depende del orden de las piezas, aun si se cruzan."""
    import pytest
    np = pytest.importorskip("numpy")
    from deck_teleop import gemelo3d as g
    cam = g.Camara("Lado")                        # mira hacia +y: lo de y menor está más cerca
    p = cam.proyector(100, 100, 200)
    cerca = {"caras": [(v, n, "rojo") for v, n in g.caja(-0.2, 0.2, -0.10, 0.05, 0.3, 0.6)]}
    lejos = {"caras": [(v, n, "azul") for v, n in g.caja(-0.1, 0.3, 0.0, 0.20, 0.4, 0.7)]}   # se cruzan en y
    col = {"rojo": (200, 10, 10), "azul": (10, 10, 200)}
    def f(t, b):
        return col[t]
    a = g.rasterizar([cerca, lejos], p, cam, 0, 0, 200, 200, f)
    b = g.rasterizar([lejos, cerca], p, cam, 0, 0, 200, 200, f)
    assert np.array_equal(a, b)
    sx, sy, _ = p(0.0, -0.10, 0.5)                # centro de la cara de adelante de la pieza cercana
    assert tuple(a[int(sy), int(sx)]) == (200, 10, 10)
    sx, sy, _ = p(0.25, 0.0, 0.65)                # donde solo está la lejana
    assert tuple(a[int(sy), int(sx)]) == (10, 10, 200)
    assert tuple(a[2, 2]) == (0, 0, 0)            # fondo


def test_zbuffer_del_gemelo_es_igual_en_cualquier_orden():
    import random
    import pytest
    np = pytest.importorskip("numpy")
    from deck_teleop import gemelo3d as g
    piezas = g.escena([-1.0, -79.2, -253.4, -202.0], True, trozos=False)
    cam = g.Camara("ISO")
    cam.yaw, cam.pitch = -60, 35
    p = cam.proyector(150, 100, 200)
    def f(t, b):
        return (1 + hash(t) % 200, 1 + int(b * 100), 50)
    a = g.rasterizar(piezas, p, cam, 0, 0, 300, 200, f, res=0.5)
    random.Random(7).shuffle(piezas)
    b = g.rasterizar(piezas, p, cam, 0, 0, 300, 200, f, res=0.5)
    assert a.shape == (100, 150, 3) and np.array_equal(a, b)


def test_caja_mdf_como_en_las_fotos():
    """LiDAR negro; paro atrás a la izquierda (junto al brazo) y fusibles en fila hacia el frente."""
    from deck_teleop import cobot, gemelo3d as g
    piezas = g.escena(None)
    tono = lambda pz: pz["caras"][0][2]
    centro = lambda pz: [(a + b) / 2 for a, b in zip(*g._caja_de(pz))]
    lidar = next(pz for pz in piezas if tono(pz) == "lidar")
    assert abs(centro(lidar)[0] - cobot.LIDAR[0]) < 1e-6 and abs(centro(lidar)[1]) < 1e-6
    estop = centro(next(pz for pz in piezas if tono(pz) == "estop"))
    _, x0, x1, y0, y1, _, _ = cobot.CUERPO[1]
    assert estop[1] > 0 and estop[0] < x0 + 0.06                     # izquierda, al fondo (junto al brazo)
    fusibles = sorted(centro(pz)[0] for pz in piezas if tono(pz) == "negro" and g._caja_de(pz)[1][0]
                      - g._caja_de(pz)[0][0] < 0.03)
    assert len(fusibles) == 3 and fusibles[0] > estop[0]              # en fila, delante del paro
    assert any(tono(pz) == "boton_azul" for pz in piezas)
