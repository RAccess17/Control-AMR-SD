# Plan del proyecto — Teleoperación del AMR con Steam Deck

Cada fase tiene un **criterio de salida**. No se pasa a la siguiente sin cumplirlo.

## Fase 0 — Definición  ← *estamos aquí*
**Entregables:** [requisitos](requisitos.md), [ICD MQTT](interfaz-mqtt.md), [arquitectura](arquitectura.md), ADRs, este plan.

Tareas:
- [x] Borradores de requisitos, ICD, arquitectura y ADRs.
- [x] Esquema de control acordado (dos sticks, LB deadman, B e-stop).
- [x] ~~Consultar el broker MQTT de la NUC~~ → se cambia a transporte **SSH** para no tocar la NUC ([ADR-0004](decisiones/0004-transporte-ssh.md), ICD v0.2).
- [ ] Revisar la NUC encendida (solo lectura): ROS 2, `ROS_DOMAIN_ID`, `twist_mux`, topic y tipo de velocidad.
- [ ] Definir la red común Deck–NUC y autorizar la llave SSH de la Deck.
- [ ] Acordar con el equipo cómo se detiene Nav2 durante mapeo/entrenamiento.
- [x] Límites del AMR: nominal 1 m/s; sin aceleración máxima especificada → valores propuestos en [ADR-0003](decisiones/0003-limites-velocidad-aceleracion.md).
- [ ] Ancho de vía del AMR (para `max_angular`).
- [ ] Revisar el ICD con el equipo y subirlo a v1.0.

**Criterio de salida:** ICD v1.0 aprobado por quien trabaja en la NUC.

## Fase 1 — Prueba de concepto (riesgos técnicos)
Objetivo: comprobar lo que podría bloquear el proyecto antes de invertir en él.
- [ ] Leer el mando de la Deck con pygame-ce en modo escritorio (`--probe`): anotar índices de ejes/botones.
- [ ] Verificar que funciona con Steam Input activo o desactivado.
- [ ] Sesión SSH Deck → NUC con un `bridge.py` mínimo que solo hace eco (sin publicar en ROS): medir latencia ida y vuelta por WiFi y atrasos/ráfagas por TCP.
- [ ] Medir cuánto tarda en arrancar la sesión (handshake + `source` de ROS 2).

**Criterio de salida:** índices del mando documentados y latencia medida (< 100 ms, RNF-01), con el efecto de las pérdidas en TCP caracterizado.

## Fase 2 — Versión mínima segura (MVP)
- [ ] `deck/`: capas input, mapping, safety, controller, protocol, transport, con pruebas pytest.
- [ ] `nuc_bridge/`: `bridge.py` (stdin JSON → `/cmd_vel` con `rclpy`) con watchdog, e-stop, anti-atraso y EOF (ROS-01…08).
- [ ] Convivencia con Nav2 según lo acordado (ROS-02): entrada de `twist_mux` si ya existe, o uso con Nav2 detenido.
- [ ] Probar un mapeo completo teleoperado (uso previsto).

**Criterio de salida:** todos los requisitos **M** verificados según la columna "Verificación".

## Fase 3 — Integración en banco y piso
- [ ] AMR con ruedas en el aire: sentido de giro, deadman, e-stop, corte de WiFi.
- [ ] En el piso a velocidad reducida (`max_linear` ≤ 0.2 m/s).
- [ ] Medir la distancia de frenado (deadman suelto y corte de WiFi) a 0.2 y 0.5 m/s (ADR-0003).
- [ ] Registrar los resultados en `docs/pruebas/`.

**Criterio de salida:** checklist de pruebas de seguridad aprobado.

## Fase 4 — Mejoras opcionales
Telemetría en la Deck (RF-10), perfiles de velocidad, interfaz gráfica.

## Riesgos

| Riesgo | Impacto | Mitigación |
|---|---|---|
| El protocolo cambia entre la Deck y `bridge.py` | Alto | ICD versionado, campo `v` en cada mensaje |
| TCP entrega comandos tarde y en ráfaga tras pérdidas | Alto | Aplicar solo el último `seq`, watchdog 300 ms, `ServerAlive` (ADR-0004) |
| Afectar el trabajo de los compañeros en la NUC | Alto | Nada instalado a nivel sistema; solo `~/deck_teleop/` y la llave SSH; inspección solo lectura |
| Steam Input remapea el mando | Medio | Mapa configurable + `--probe` |
| WiFi del laboratorio con latencia/pérdidas | Alto | Watchdog en `bridge.py`, se detiene con EOF |
| La teleop interfiere con Nav2 | Medio | Usar con Nav2 detenido o `twist_mux` existente + silencio en reposo (ADR-0002) |
| La Deck y la NUC no coinciden en la misma red | Medio | Definir la red en la Fase 0; alias SSH por red |

## Forma de trabajo
- Repositorio en `github.com/RAccess17/Control-AMR-SD` (privado). Commits pequeños con mensajes descriptivos.
- Cambio de interfaz ⇒ primero el ICD, después el código.
- Decisión importante ⇒ nueva ADR en `docs/decisiones/`.
- Cambios notables ⇒ `CHANGELOG.md`.
