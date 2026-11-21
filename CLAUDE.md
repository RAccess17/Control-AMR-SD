# Contexto del proyecto para Claude Code

Teleoperación **opcional** del AMR del reto (Ciberfísicos) desde una Steam Deck.
La Deck publica comandos por MQTT; un puente ROS 2 en la NUC (lo hace este
mismo equipo) los convierte en `/cmd_vel`. El proyecto está en etapa temprana
y va a pasar por varias iteraciones: se trabaja como proyecto de ingeniería
(primero planear y documentar, después programar).

## Estado actual
- **Fase 0 — Definición** (ver `docs/plan.md`). Todavía **no hay código**.
- El usuario pidió explícitamente **planear antes de programar**: no escribir
  código de `deck/` ni `nuc_bridge/` hasta que el ICD llegue a v1.0 y el usuario lo apruebe.

## Pendientes inmediatos
1. El usuario trae la info del **broker MQTT** de la NUC (qué broker, dónde corre,
   si ya hay topics/formato). Con eso se actualiza `docs/interfaz-mqtt.md`
   (adaptar el borrador a lo que ya exista, no al revés).
2. **Ancho de vía** del AMR → fijar `max_angular` (ADR-0003).
3. Revisar el ICD con el equipo → v1.0 → pasar a la Fase 1 (prueba de concepto).

## Datos y decisiones ya tomados
- AMR: velocidad nominal **1 m/s**; sin aceleración máxima especificada
  ("segura para personas y para el AMR") → límites propuestos en ADR-0003
  (teleop 0.5 m/s, pruebas 0.2 m/s, 0.5 m/s²).
- Controles: stick izq. Y = lineal, stick der. X = angular, **LB** = deadman,
  **B** = e-stop enclavado, **Start** = reset (con LB y B sueltos).
- Stack de la Deck: Python 3.11+, pygame-ce, paho-mqtt 2.x; sin ROS en la Deck (ADR-0001).
- Solo se publica mientras el deadman está presionado; ráfaga de ceros de 0.5 s y luego
  silencio para no bloquear Nav2 (ADR-0002).
- Monorepo previsto: `docs/`, `deck/`, `nuc_bridge/`, `tools/` (ver `docs/arquitectura.md`).

## Convenciones
- Documentación y comentarios en **español**; identificadores de código en inglés.
- Commits en estilo Conventional Commits (`docs:`, `feat:`, `fix:`…).
- Cambio de interfaz ⇒ primero `docs/interfaz-mqtt.md` (subir versión), luego código.
- Decisión relevante ⇒ nueva ADR en `docs/decisiones/NNNN-titulo.md`.
- Cambios notables ⇒ `CHANGELOG.md`.
- Fines de línea LF (`.gitattributes`): el repo se usa en Windows, SteamOS y Linux.
- Remoto: `github.com/RAccess17/Control-AMR-SD` (privado).
