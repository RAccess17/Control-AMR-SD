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
from .config import load
from .controller import Controller
from .models import LinkStatus
from .sysinfo import deck_battery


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
        try:
            transport.start()
            link.connected = True
            log("sesión abierta, esperando 'ready'...")
        except OSError as e:
            log(f"no se pudo lanzar ssh: {e}")

    tel, tel_log = {}, [time.monotonic()]
    y_prev = False
    deck_bat_t = [-1e9]
    running = True
    try:
        while running:
            now = time.monotonic()
            dt, prev = now - prev, now
            for ev in pygame.event.get():
                if ev.type == pygame.QUIT or (ui and ui.wants_exit(ev)):
                    running = False
                src.handle_event(ev)
            gp = src.read(now)

            # batería de la propia Deck (cada 10 s)
            if ui and now - deck_bat_t[0] >= 10.0:
                deck_bat_t[0] = now
                ui.deck_battery = deck_battery()

            # Y: alternar radar / mapa (flanco de subida)
            y_down = gp.pressed("y")
            if ui and y_down and not y_prev:
                ui.toggle_view()
            y_prev = y_down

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
                    if m["t"] == "arm_result":
                        log(f"arm_result: {m.get('success')} {m.get('message')}")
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
                idle = now - src.last_activity > cfg.ui.idle_blank_s
                ui.draw(ctrl.safety.state, link, ctrl.output, idle)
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
