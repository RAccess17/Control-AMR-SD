#!/bin/bash
# Instala los iconos de deck-teleop en el escritorio de la Deck (se corre en la Deck).
set -eu
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
SRC="$(cd "$(dirname "$0")" && pwd)"
chmod +x "$SRC/lanzar.sh"
for f in deck-teleop.desktop deck-teleop-prueba.desktop; do
    install -m 755 "$SRC/$f" "$DESK/$f"
    gio set "$DESK/$f" metadata::trusted true 2>/dev/null || true   # evita el aviso de "no confiable"
done
echo "Iconos instalados en $DESK"
