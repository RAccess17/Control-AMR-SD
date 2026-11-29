"""Textos de la barra de estado, sin pygame (se prueban sin pantalla)."""

TEXTO_ESTADO = {"OK": "MOVIENDO (LB presionado)", "NO_DEADMAN": "Detenido: mantén LB para mover",
                "ESTOP": "PARO (B). Start para liberar", "DISCONNECTED": "Mando desconectado"}
TONO_ESTADO = {"OK": "verde", "NO_DEADMAN": "gris", "ESTOP": "rojo", "DISCONNECTED": "ambar"}


def estado_barra(safety_state, link):
    """(texto, tono) de la barra superior, igual en la vista normal y en el mapa.

    El paro y el mando desconectado mandan siempre. Si otro programa mueve el robot (Nav2 u otro
    publicador de /cmd_vel_nav), no se pide «mantén LB» porque los sticks están bloqueados."""
    if safety_state in ("ESTOP", "DISCONNECTED") or not link.other_publishers:
        return TEXTO_ESTADO.get(safety_state, safety_state), TONO_ESTADO.get(safety_state, "gris")
    nav = link.nav or {}
    if nav.get("status") in ("ACCEPTED", "EXECUTING"):
        return "Navegando (Nav2)", "azul"
    return "Sticks bloqueados", "ambar"
