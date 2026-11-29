"""Datos del propio equipo donde corre la app (la Steam Deck). Sin dependencias."""
import glob
import os


def deck_battery(root="/sys/class/power_supply"):
    """(porcentaje, cargando) de la primera batería del sistema, o None si no hay.
    En la Deck es BAT1; `cargando` = True si el estado es Charging o Full con cargador conectado."""
    for d in sorted(glob.glob(os.path.join(root, "*"))):
        try:
            with open(os.path.join(d, "type")) as f:
                if f.read().strip() != "Battery":
                    continue
            with open(os.path.join(d, "capacity")) as f:
                pct = int(f.read().strip())
            estado = ""
            try:
                with open(os.path.join(d, "status")) as f:
                    estado = f.read().strip()
            except OSError:
                pass
            return max(0, min(100, pct)), estado in ("Charging", "Full")
        except (OSError, ValueError):
            continue
    return None
