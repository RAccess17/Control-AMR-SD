#!/bin/bash
# Lanzador de deck-teleop en la Steam Deck (modo escritorio).
# Lo usa el icono del escritorio (deck-teleop.desktop). Argumentos extra se pasan a la app,
# p. ej. `lanzar.sh --domain 99` para probar aislado del equipo.
set -u
APP_DIR="$HOME/deck-teleop/deck"
VENV_PY="$HOME/deck-teleop-venv/bin/python"
LOG_DIR="$HOME/.local/state/deck-teleop"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/app_$(date +%Y%m%d).log"

aviso() {   # ventana de aviso si algo falta (kdialog viene con Plasma); si no, al log
    command -v kdialog >/dev/null && kdialog --title "deck-teleop" --error "$1" || echo "$1" >>"$LOG"
}
[ -x "$VENV_PY" ] || { aviso "No encuentro $VENV_PY (falta el venv con pygame-ce)."; exit 1; }
[ -d "$APP_DIR/deck_teleop" ] || { aviso "No encuentro el código en $APP_DIR."; exit 1; }

echo "=== $(date '+%F %T') inicio $*" >>"$LOG"
cd "$APP_DIR" && exec "$VENV_PY" -m deck_teleop "$@" 2>>"$LOG"
