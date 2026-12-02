"""Textos de la barra de estado, sin pygame (se prueban sin pantalla)."""

TEXTO_ESTADO = {"OK": "MOVIENDO (LB presionado)", "NO_DEADMAN": "Detenido: mantén LB para mover",
                "ESTOP": "PARO (B). Start para liberar", "DISCONNECTED": "Mando desconectado"}
TONO_ESTADO = {"OK": "verde", "NO_DEADMAN": "gris", "ESTOP": "rojo", "DISCONNECTED": "ambar"}


def estado_barra(safety_state, link):
    """(texto, tono) de la barra superior, igual en la vista normal y en el mapa.

    El paro y el mando desconectado mandan siempre. Si otro programa mueve el robot (Nav2 u otro
    publicador de /cmd_vel_nav) o la rutina del equipo está ocupada, no se pide «mantén LB» porque
    los sticks están bloqueados."""
    from .models import motion_blocked
    if safety_state not in ("ESTOP", "DISCONNECTED") and link.cobot_ctl and link.cobot_ctl.get("mode"):
        return "MODO BRAZO", "azul"                      # ICD v1.10: los sticks mueven el cursor
    if safety_state in ("ESTOP", "DISCONNECTED") or not motion_blocked(link):
        return TEXTO_ESTADO.get(safety_state, safety_state), TONO_ESTADO.get(safety_state, "gris")
    if link.rutina and link.rutina.get("ocupado"):
        return "Rutina del equipo en curso", "ambar"
    nav = link.nav or {}
    if nav.get("status") in ("ACCEPTED", "EXECUTING"):
        return "Navegando (Nav2)", "azul"
    return "Sticks bloqueados", "ambar"


def texto_brazo(cobot):
    """Resumen corto del brazo (ICD v1.7, /cobot/estado), o None si no hay dato."""
    if not cobot:
        return None
    if cobot.get("paro_amr"):
        return "paro"
    if cobot.get("ocupado"):
        return "moviéndose"
    if cobot.get("homing") is False:
        return "sin homing"
    return "en trabajo" if cobot.get("en_trabajo") else "quieto"


def aviso_paro_brazo(link, now, ventana_s=10.0):
    """(texto, tono) del último paro del brazo/rutina (ROS-15) si fue hace < ventana_s, o None."""
    recientes = [(t, ok, msg, at) for t, (ok, msg, at) in link.stop_results.items() if now - at < ventana_s]
    if not recientes:
        return None
    fallas = [r for r in recientes if not r[1]]
    if fallas:
        t, _, msg, _ = fallas[0]
        quien = "Brazo" if t == "cobot" else "Rutina"
        return f"{quien}: no se detuvo ({msg})"[:50], "rojo"
    partes = ["brazo congelado" if t == "cobot" else "rutina detenida" for t, *_ in sorted(recientes)]
    return "Paro: " + " y ".join(partes), "verde"


def linea_brazo_rutina(link):
    """«Brazo: … · Rutina: …» con lo que haya (solo lectura), o None."""
    partes = []
    b = texto_brazo(link.cobot)
    if b:
        partes.append(f"Brazo: {b}")
    if link.rutina:
        paso = link.rutina.get("paso") or "?"
        partes.append(f"Rutina: {paso}" if link.rutina.get("ocupado") else "Rutina: libre")
    return " · ".join(partes)[:50] if partes else None


def siguiente_vista(vista):
    """Y: General → AMR y navegación → Cobot → General (ADR-0009)."""
    return {"general": "amr", "amr": "cobot"}.get(vista, "general")


def pedido_camara(listo, activada, vista, fps, fps_mini):
    """(on, fps) que la Deck debe pedir al puente (ICD v1.8 §4.15, ADR-0009): en grande en la vista
    Cobot (`fps`), en miniatura en la General (`fps_mini`) y nada en la de navegación (WiFi libre
    para manejar)."""
    if not (listo and activada) or vista not in ("general", "cobot"):
        return False, None
    return True, fps if vista == "cobot" else fps_mini


def modo_amr(safety_state, link):
    """(texto, tono) del modo del AMR: autónomo (rutina o Nav2) o manual (sticks)."""
    if not link.ready:
        return "Sin conexión con la NUC", "ambar"
    if link.rutina and link.rutina.get("ocupado"):
        return f"AUTÓNOMO · Rutina: {link.rutina.get('paso') or '?'}"[:44], "azul"
    nav = link.nav or {}
    if nav.get("status") in ("ACCEPTED", "EXECUTING"):
        quien = {"deck": "meta de la Deck", "other": "meta del equipo"}.get(nav.get("owner"), "meta")
        return f"AUTÓNOMO · Nav2 ({quien})", "azul"
    if link.gate_state is None:
        return "MANUAL · base del robot apagada", "gris"
    if safety_state == "ESTOP":
        return "MANUAL · PARO activo", "rojo"
    if link.gate_state == "FAULT":
        return "MANUAL · gate en FAULT", "rojo"
    if not link.armed:
        return "MANUAL · pulsa Start para armar", "ambar"
    if safety_state == "OK":
        return "MANUAL · moviendo con los sticks", "verde"
    return "MANUAL · listo (mantén LB)", "gris"


def estado_camara(link, now, max_edad_s=1.0):
    """(texto, tono, edad_s) de la vista de cámara. Tono verde = imagen fresca (< max_edad_s)."""
    cam = link.camera or {}
    if not link.ready:
        return "Sin conexión con la NUC", "ambar", None
    if link.image is None or link.image_rx is None:
        if cam and not cam.get("available"):
            return "Cámara del equipo apagada (lanzar su camera.launch.py)", "ambar", None
        return "Esperando imagen…", "gris", None
    seq, w, h, _, age_ms = link.image
    edad = (now - link.image_rx) + age_ms / 1000.0
    if cam and not cam.get("available"):
        return "Cámara del equipo apagada: imagen congelada", "rojo", edad
    if edad > max_edad_s:
        return f"Imagen congelada ({edad:.1f} s)", "rojo", edad
    return f"{w}×{h}  ·  {edad * 1000:.0f} ms", "verde", edad
