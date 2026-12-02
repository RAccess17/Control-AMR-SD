"""deck-teleop: teleoperación de la base del AMR desde la Steam Deck (ICD v1.0).

Uso:
  python -m deck_teleop [--config archivo.toml] [--dry-run] [--no-ui] [--domain N]

  --dry-run   sin NUC: imprime los mensajes y simula un puente que responde
  --no-ui     sin ventana (por consola)
  --domain N  sobrescribe ssh.ros_domain_id (p. ej. 99 para probar aislado del equipo)
"""
import argparse
import os
import sys
import time

from . import protocol
from .armctl import ArmControl, load_points, save_points
from .config import load
from .controller import Controller
from .goals import GoalPlanner
from .models import LinkStatus
from .sysinfo import deck_battery
from .textos import pedido_camara


def log(msg):
    print(f"[deck-teleop] {msg}", file=sys.stderr, flush=True)


def single_instance(path=None):
    """Candado de una sola instancia: con dos apps abiertas, sus puentes se cerrarían uno a otro
    (ROS-10) sin fin. Devuelve el archivo abierto (mantenerlo vivo) o None si ya hay otra."""
    import fcntl
    path = path or os.path.join(os.path.expanduser("~/.local/state/deck-teleop"), "app.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    f.write(str(os.getpid()))
    f.flush()
    return f


def main(argv=None):
    ap = argparse.ArgumentParser(prog="deck_teleop", description="Teleop del AMR desde la Steam Deck")
    ap.add_argument("--config")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-ui", action="store_true")
    ap.add_argument("--domain", type=int)
    ap.add_argument("--max-time", type=float, default=0.0, help="salir tras N s (pruebas)")
    args = ap.parse_args(argv)

    lock = single_instance()
    if lock is None:
        log("ya hay otra deck-teleop abierta: no se abre una segunda")
        try:
            import subprocess
            subprocess.run(["kdialog", "--title", "deck-teleop", "--sorry",
                            "La teleop ya está abierta. Ciérrala antes de abrir otra."], timeout=30)
        except Exception:
            pass
        return 2
    cfg = load(args.config)
    if args.domain is not None:
        cfg.ssh.ros_domain_id = args.domain
    ui_on = cfg.ui.enabled and not args.no_ui
    if not ui_on:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

    import pygame
    from .input import GamepadSource
    from .transport import ConsoleTransport, SshTransport

    pygame.init()
    src = GamepadSource()
    ui = None
    if ui_on:
        from .ui import Ui
        ui = Ui(cfg)
    else:
        pygame.display.set_mode((1, 1))   # necesario para la cola de eventos con el driver dummy

    transport = ConsoleTransport(log) if args.dry_run else SshTransport(cfg.ssh, log)
    link = LinkStatus()
    ctrl = Controller(cfg)
    period = 1.0 / cfg.control.rate_hz
    t_start = time.monotonic()
    last_try = -1e9
    exit_hold = None
    prev = time.monotonic()
    log(f"inicio: host={cfg.ssh.host} dominio={cfg.ssh.ros_domain_id} dry_run={args.dry_run}")

    def connect(now):
        nonlocal last_try
        last_try = now
        link.__init__()
        ctrl.reset_session()
        arm.reset_session()
        cam_pedida[0] = (False, None)  # sesión nueva: el puente arranca sin cámara
        try:
            transport.start()
            link.connected = True
            log("sesión abierta, esperando 'ready'...")
        except OSError as e:
            log(f"no se pudo lanzar ssh: {e}")

    tel, tel_log = {}, [time.monotonic()]
    y_prev = False
    cam_pedida = [(False, None)]  # ICD v1.8: último (on, fps) de `camera` enviado en esta sesión
    a_prev = x_prev = False
    planner = GoalPlanner()
    arm = ArmControl(load_points())         # ICD v1.10: modo BRAZO y puntos enseñados
    if ui:
        ui.planner = planner
        ui.arm = arm
    toque = [False]               # dedo/mouse presionado sobre el mapa
    deck_bat_t = [-1e9]
    running = True
    try:
        while running:
            now = time.monotonic()
            dt, prev = now - prev, now
            nav = link.nav or {}
            puede, motivo = bool(nav.get("can_send")), nav.get("blocked_reason") or "Nav2 no disponible"
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT or (ui and ui.wants_exit(ev)):
                    running = False
                    continue
                src.handle_event(ev)
                if ui and ui.handle_tutorial(ev):
                    continue                  # el toque fue para el botón (i) o el tutorial
                if ui and ui.view == "cobot":
                    ui.handle_cobot_touch(ev, link, now)    # lista de puntos y cámara del gemelo 3D
                    continue
                # ADR-0006 B: elegir destino tocando el mapa completo (solo dedo o mouse real)
                if not ui or ui.view != "amr" or link.map is None:
                    continue
                if ev.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION, pygame.MOUSEBUTTONUP) \
                        and getattr(ev, "touch", False):
                    continue                  # SDL duplica los toques como mouse: usar solo FINGER*
                pos = None
                if ev.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
                    pos = (ev.x * ui.w, ev.y * ui.h)
                elif ev.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION, pygame.MOUSEBUTTONUP):
                    pos = ev.pos
                mundo = ui.screen_to_world(*pos) if pos else None
                if ev.type in (pygame.FINGERDOWN, pygame.MOUSEBUTTONDOWN) and mundo:
                    toque[0] = True
                    planner.touch_down(*mundo, puede, motivo, now)
                elif ev.type in (pygame.FINGERMOTION, pygame.MOUSEMOTION) and toque[0] and mundo:
                    planner.touch_move(*mundo)
                elif ev.type in (pygame.FINGERUP, pygame.MOUSEBUTTONUP) and toque[0]:
                    toque[0] = False
                    fin = mundo or (planner.candidate[:2] if planner.candidate else None)
                    if fin:
                        pose = link.pose[:3] if link.pose else None
                        out = planner.touch_up(*fin, link.map, pose, now)
                        if out:
                            transport.send(out)
            gp = src.read(now)

            # batería de la propia Deck (cada 10 s)
            if ui and now - deck_bat_t[0] >= 10.0:
                deck_bat_t[0] = now
                ui.deck_battery = deck_battery()

            # A confirma y X cancela (ventana de destino); X con View es la salida, no cuenta
            a_down, x_down = gp.pressed("a"), gp.pressed("x") and not gp.pressed("back")
            if ArmControl.in_mode(link):
                a_down = x_down = False       # en modo BRAZO, A y X son del brazo (armctl)
            if a_down and not a_prev:
                out = planner.confirm(now)
                if out:
                    transport.send(out)
            if x_down and not x_prev and ui and ui.tutorial_page is not None:
                ui.tutorial_page = None       # X cierra el tutorial (no cancela nada más)
            elif x_down and not x_prev:
                out = planner.cancel(bool(link.nav and link.nav.get("owner") == "deck"), now)
                if out:
                    transport.send(out)
            a_prev, x_prev = a_down, x_down
            planner.tick(now)

            # Y: alternar radar / mapa (flanco de subida)
            y_down = gp.pressed("y")
            if ui and y_down and not y_prev:
                ui.toggle_view()
            y_prev = y_down

            # ICD v1.10: modo BRAZO (cursor, deadman, pasos, pinza, puntos, rearme)
            for m in arm.tick(gp, link, ctrl.safety.state, now, dt):
                if not transport.send(m):
                    break
            if arm.points_changed:
                arm.points_changed = False
                save_points(arm.points, log)

            # ICD v1.9: la cámara se pide en las vistas General y Cobot
            pedido = pedido_camara(link.ready, bool(ui) and cfg.ui.camera,
                                   ui.view if ui else None, cfg.ui.camera_fps, cfg.ui.camera_fps_mini)
            if pedido != cam_pedida[0] and transport.alive():
                on, fps = pedido
                if transport.send(protocol.camera(on, fps or cfg.ui.camera_fps, cfg.ui.camera_max_w)):
                    cam_pedida[0] = pedido
                    if not on:
                        link.image = link.image_rx = None

            # salida con View + X sostenidos 2 s (no usa Start, que arma el gate)
            if gp.pressed("back") and gp.pressed("x"):
                exit_hold = exit_hold or now
                if now - exit_hold > 2.0:
                    running = False
            else:
                exit_hold = None

            # enlace
            if not transport.alive():
                if link.connected:
                    log("sesión SSH cerrada")
                link.connected = link.ready = link.armed = False
                if now - last_try >= cfg.ssh.reconnect_s:
                    connect(now)
            else:
                for m in transport.receive():
                    protocol.apply(m, link)
                    tel[m["t"]] = tel.get(m["t"], 0) + 1
                    if m["t"] == "goal_check_result":
                        planner.on_check_result(m, now)
                    elif m["t"] == "goal_result":
                        planner.on_goal_result(m, now)
                        log(f"goal_result: {m.get('accepted')} {m.get('reason')}")
                    if m["t"] == "arm_result":
                        log(f"arm_result: {m.get('success')} {m.get('message')}")
                    elif m["t"] == "stop_result":
                        log(f"stop_result {m.get('target')}: {m.get('success')} {m.get('message')}")
                    elif m["t"] == "cobot_mode_result":
                        arm.on_mode_result(m, now)
                        log(f"cobot_mode_result: {m.get('on')} {m.get('ok')} {m.get('reason')}")
                        if m.get("on") and ui:
                            ui.view = "cobot"
                    elif m["t"] == "cobot_result":
                        arm.on_result(m, now)
                        log(f"cobot_result {m.get('id')}: {m.get('stage')} {m.get('ok')} {m.get('reason')}")
                if now - tel_log[0] >= 30.0:         # diagnóstico de telemetría cada 30 s
                    tel_log[0] = now
                    log(f"telemetría 30 s: odom={tel.get('odom', 0)} scan={tel.get('scan', 0)} "
                        f"último odom={link.odom}")
                    tel.clear()
                if not link.ready and now - transport.started_at > cfg.ssh.ready_timeout_s:
                    log("sin 'ready' a tiempo: se cierra y se reintenta")
                    transport.close()

            for m in ctrl.tick(gp, link, now, dt):
                if not transport.send(m):
                    break

            if ui:
                ui.keep_awake(now - src.last_activity < cfg.ui.keep_awake_s)
                ui.draw(ctrl.safety.state, link, ctrl.output)
            if args.max_time and now - t_start > args.max_time:
                running = False
            time.sleep(max(0.0, period - (time.monotonic() - now)))
    except KeyboardInterrupt:
        pass
    finally:
        transport.close()
        pygame.quit()
        log("fin")


if __name__ == "__main__":
    main()
