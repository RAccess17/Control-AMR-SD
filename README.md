# Control del AMR con Steam Deck

Teleoperación opcional del AMR del reto desde una Steam Deck, para entrenamiento y mapeo. La Deck abre una sesión SSH a la NUC y un script ROS 2 (`bridge.py`) convierte sus comandos en `/cmd_vel`, sin instalar nada a nivel de sistema en la NUC.

**Estado:** Fase 0 cerrada (ICD v1.0 aprobado). Siguiente: MVP del control de la base (Fase 2).

## Documentación
- [Plan del proyecto](docs/plan.md)
- [Requisitos](docs/requisitos.md)
- [Interfaz de teleoperación (ICD, SSH)](docs/interfaz-teleop.md)
- [Arquitectura](docs/arquitectura.md)
- [Decisiones (ADR)](docs/decisiones/)
