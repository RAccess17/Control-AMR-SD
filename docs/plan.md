# Plan del proyecto — Teleoperación del AMR con Steam Deck

Cada fase tiene un **criterio de salida**. No se pasa a la siguiente sin cumplirlo.

## Fase 0 — Definición  ← *estamos aquí*
**Entregables:** [requisitos](requisitos.md), [ICD MQTT](interfaz-mqtt.md), [arquitectura](arquitectura.md), ADRs, este plan.

Tareas:
- [x] Borradores de requisitos, ICD, arquitectura y ADRs.
- [x] Esquema de control acordado (dos sticks, LB deadman, B e-stop).
- [ ] Consultar con el equipo: broker, topics y formato que ya existan en la NUC.
- [x] Límites del AMR: nominal 1 m/s; sin aceleración máxima especificada → valores propuestos en [ADR-0003](decisiones/0003-limites-velocidad-aceleracion.md).
- [ ] Ancho de vía del AMR (para `max_angular`).
- [ ] Revisar el ICD con el equipo y subirlo a v1.0.

**Criterio de salida:** ICD v1.0 aprobado por quien trabaja en la NUC.

## Fase 1 — Prueba de concepto (riesgos técnicos)
Objetivo: comprobar lo que podría bloquear el proyecto antes de invertir en él.
- [ ] Leer el mando de la Deck con pygame-ce en modo escritorio (`--probe`): anotar índices de ejes/botones.
- [ ] Verificar que funciona con Steam Input activo o desactivado.
- [ ] Broker Mosquitto de prueba en la PC; publicar desde la Deck y medir la latencia por WiFi.

**Criterio de salida:** índices del mando documentados y latencia medida (< 100 ms, RNF-01).

## Fase 2 — Versión mínima segura (MVP)
- [ ] `deck/`: capas input, mapping, safety, controller, protocol, transport, con pruebas pytest.
- [ ] `nuc_bridge/`: nodo ROS 2 MQTT → `/cmd_vel` con watchdog (ROS-01) y manejo de e-stop/LWT.
- [ ] Integración con `twist_mux` (ROS-02).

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
| El formato MQTT de la NUC cambia | Alto | ICD versionado, campo `v` en cada mensaje |
| Steam Input remapea el mando | Medio | Mapa configurable + `--probe` |
| WiFi del laboratorio con latencia/pérdidas | Alto | Watchdog en la NUC, QoS 0 sin cola |
| La teleop interfiere con Nav2 | Medio | `twist_mux` + silencio en reposo (ADR-0002) |

## Forma de trabajo
- Git local por ahora (subirlo a un remoto después). Commits pequeños con mensajes descriptivos.
- Cambio de interfaz ⇒ primero el ICD, después el código.
- Decisión importante ⇒ nueva ADR en `docs/decisiones/`.
- Cambios notables ⇒ `CHANGELOG.md`.
