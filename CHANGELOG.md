# Changelog

## [No publicado]
### Cambiado
- ICD v0.2: el transporte pasa de MQTT a **SSH** (stdin/stdout de `bridge.py` en la NUC). Esquema `v` = 2 con campo `t` y mensajes `ready`/`state`; hosts de la NUC, comando de sesión y anti-atraso por TCP.
- ADR-0001: la parte de transporte queda sustituida por ADR-0004. ADR-0002: sin `twist_mux` propio; si no existe, la teleop se usa con Nav2 detenido.
- Uso previsto aclarado: entrenamiento y mapeo. Regla de no interferencia: se permiten cambios en la NUC solo si están aislados en `~/deck_teleop/` y no afectan en nada al equipo.
- Requisitos, arquitectura, plan y README actualizados al transporte SSH.

### Añadido
- ADR-0004: transporte por SSH en lugar de MQTT.
- Documentación de la Fase 0: plan, requisitos, ICD MQTT v0.1, arquitectura y ADR-0001/0002.
- ADR-0003: límites de velocidad y aceleración de la teleoperación (nominal del AMR: 1 m/s).
