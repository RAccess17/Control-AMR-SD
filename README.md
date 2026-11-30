# Control del AMR con Steam Deck

Teleoperación opcional del AMR del reto desde una Steam Deck, para entrenamiento y mapeo. La Deck abre una sesión SSH a la NUC y un script ROS 2 (`bridge.py`) convierte sus comandos en `/cmd_vel`, sin instalar nada a nivel de sistema en la NUC.

**Estado:** Fase 0 cerrada (ICD v1.0 aprobado). Siguiente: MVP del control de la base (Fase 2).

## Documentación
- [Plan del proyecto](docs/plan.md)
- [Requisitos](docs/requisitos.md)
- [Interfaz de teleoperación (ICD, SSH)](docs/interfaz-teleop.md)
- [Arquitectura](docs/arquitectura.md)
- [Decisiones (ADR)](docs/decisiones/)
- [Hallazgos para el equipo](docs/hallazgos-para-el-equipo.md)

## Uso rápido
En la Deck (modo escritorio) hay dos iconos en el escritorio:
- **Teleop AMR**: la teleop real (dominio 37 del equipo; con su base corriendo).
- **Teleop AMR (prueba, dominio 99)**: aislada del equipo, no mueve el robot real.

Se instalan con `deck/launcher/instalar.sh` (en la Deck). El registro queda en
`~/.local/state/deck-teleop/app_AAAAMMDD.log`. Solo se puede abrir una a la vez.

A mano, con `~/deck-teleop-venv` (pygame-ce) y el código en `~/deck-teleop`:
```bash
cd ~/deck-teleop/deck && ~/deck-teleop-venv/bin/python -m deck_teleop --domain 99   # prueba aislada
```
- Sin `--domain`, usa el dominio del equipo (37): solo con el equipo de acuerdo y la base corriendo.
- `--dry-run` no se conecta a la NUC; `--no-ui` corre sin ventana.
- Controles: **Start** arma · **LB** (mantener) mueve · stick izq. = adelante/lateral · stick der. = giro · **B** paro · **Y** mapa a pantalla completa / volver · en el mapa completo, **tocar** elige un destino para Nav2 (**A** confirma, **X** cancela o cancela mi meta) · salir: tocar «Salir» o View + X 2 s.

En la NUC, el puente va en `~/deck_teleop/bridge.py` (lo lanza la sesión SSH). Pruebas: `python3 -m pytest deck/tests nuc_bridge/tests`.
