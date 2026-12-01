# Plan del proyecto — Teleoperación del AMR con Steam Deck

Cada fase tiene un **criterio de salida**. No se pasa a la siguiente sin cumplirlo.

## Fase 0 — Definición  ✔ (cerrada el 2026-11-27)
**Entregables:** [requisitos](requisitos.md), [ICD](interfaz-teleop.md), [arquitectura](arquitectura.md), ADRs, este plan.

Tareas:
- [x] Borradores de requisitos, ICD, arquitectura y ADRs.
- [x] Esquema de control acordado (dos sticks, LB deadman, B e-stop).
- [x] ~~Consultar el broker MQTT de la NUC~~ → se cambia a transporte **SSH** para no tocar la NUC ([ADR-0004](decisiones/0004-transporte-ssh.md), ICD v0.2).
- [x] Revisar la NUC encendida (solo lectura) → [relevamiento](nuc-relevamiento.md), ICD v0.3.
- [x] Convivencia con Nav2: sin mux; la teleop solo se bloquea mientras otro nodo publica o la rutina está ocupada (ROS-02 rev. v1.7).
- [x] El equipo confirmó el uso de `/cmd_vel_nav` y de los servicios de arme/desarme del gate.
- [x] Red de uso: WiFi del Tec. Llave SSH de la Deck generada y autorizada (ICD v0.4).
- [x] Límites del AMR: nominal 1 m/s; sin aceleración máxima especificada → valores propuestos en [ADR-0003](decisiones/0003-limites-velocidad-aceleracion.md).
- [x] ~~Ancho de vía del AMR~~ → el techo angular lo fija el gate del equipo (ADR-0003 rev.).
- [x] ICD revisado con el equipo y subido a **v1.0** (v1.1: ROS-10, compatible).

**Criterio de salida:** ICD v1.0 aprobado por quien trabaja en la NUC.

## Fase 1 — Prueba de concepto (riesgos técnicos)  ← *estamos aquí* (casi cerrada)
Objetivo: comprobar lo que podría bloquear el proyecto antes de invertir en él.
- [x] Leer el mando de la Deck con pygame-ce en modo escritorio: controles documentados con la API GameController ([prueba](pruebas/2026-11-27-mando-deck.md)).
- [x] La lectura funciona con Steam Input activo y con Steam cerrado (SDL abre el mando físico por HIDAPI).
- [x] IMU: funciona solo con Steam cerrado; ruido en reposo ≤ 0.01 rad/s; volante por inclinación con el acelerómetro (izquierda = `ax` +).
- [ ] Decidir si la dirección por inclinación entra al esquema de control (ADR nueva).
- [x] Pruebas visibles en la pantalla de la Deck por SSH ([`tools/visor_pruebas.py`](../tools/visor_pruebas.py)), con cuidado del OLED.
- [ ] Sesión SSH Deck → NUC con eco (sin publicar en ROS): medición preliminar hecha ([prueba](pruebas/2026-11-27-latencia-ssh.md)); falta repetirla con el robot en movimiento y en varios puntos.
- [x] Arranque de sesión (handshake + `source` de ROS 2): 1.0–2.3 s.

**Criterio de salida:** controles del mando documentados ✔ y latencia medida (< 100 ms, RNF-01), con el efecto de las pérdidas en TCP caracterizado.

## Fase 2 — Versión mínima segura (MVP)
- [x] `deck/`: capas input, mapping, safety, controller, protocol, transport y ui (OLED), con pruebas pytest.
- [x] Prueba integrada sin robot (dominio 99, gate falso): [informe](pruebas/2026-11-27-mvp-dominio99.md).
- [x] `nuc_bridge/`: `bridge.py` (stdin JSON → `/cmd_vel_nav` con `rclpy`) con watchdog, e-stop/arme, anti-atraso, EOF y detección de otros publicadores (ROS-01…09).
- [x] Ver en vivo: cero inmediato al soltar LB, corte de sesión simulado (watchdog, anti-atraso, cero al morir la sesión) y pantalla en negro por inactividad.
- [ ] Corte real del WiFi (en la Fase 3, con la app fuera de pantalla completa o con un temporizador).
- [ ] Probar un mapeo completo teleoperado (uso previsto).

**Criterio de salida:** todos los requisitos **M** verificados según la columna "Verificación".

## Fase 3 — Integración en banco y piso
[Checklist del día de prueba](pruebas/fase3-checklist.md).

- [ ] AMR con ruedas en el aire: sentido de giro y lateral, deadman, e-stop (gate → `BLOCKED`), corte de WiFi (debe detener **sin** FAULT).
- [ ] En el piso a velocidad reducida (`max_linear` ≤ 0.2 m/s).
- [ ] Medir la distancia de frenado (deadman suelto y corte de WiFi) a 0.20 y 0.35 m/s (ADR-0003).
- [ ] Registrar los resultados en `docs/pruebas/`.

**Criterio de salida:** checklist de pruebas de seguridad aprobado.

## Fase 4 — Mejoras opcionales
Telemetría en la Deck (RF-10), perfiles de velocidad, interfaz gráfica.
- [x] Paro B congela el brazo y detiene la rutina ocupada ([ADR-0007](decisiones/0007-paro-congela-brazo.md), ICD v1.7). Falta prueba en vivo con el equipo.
- [ ] Modo brazo / teaching (RF-12, [ADR-0005](decisiones/0005-modo-brazo-teaching.md), propuesta **reactivada** 2026-12-01): rehacerla con `brazo_nxp`; "ir a punto" requiere acuerdo con el equipo.

## Riesgos

| Riesgo | Impacto | Mitigación |
|---|---|---|
| El protocolo cambia entre la Deck y `bridge.py` | Alto | ICD versionado, campo `v` en cada mensaje |
| TCP entrega comandos tarde y en ráfaga tras pérdidas | Alto | Aplicar solo el último `seq`, watchdog 300 ms, `ServerAlive` (ADR-0004) |
| Afectar el trabajo de los compañeros en la NUC | Alto | Nada instalado a nivel sistema; solo `~/deck_teleop/` y la llave SSH; inspección solo lectura |
| Provocar FAULT en el gate del equipo | Medio | Techos bajo sus límites, saturar en `bridge.py`, watchdog de 300 ms < 500 ms del gate |
| El equipo cambia topics, límites o el gate | Medio | Relevamiento fechado; revisar el ICD antes de cada uso (`ready` muestra topic y estado del gate) |
| Steam Input remapea el mando | Medio | Mapa configurable + `--probe` |
| WiFi del laboratorio con latencia/pérdidas | Alto | Watchdog en `bridge.py`, se detiene con EOF |
| La teleop interfiere con Nav2 | Medio | `bridge.py` no publica mientras otro nodo publica en `/cmd_vel_nav` ni con la rutina ocupada (ROS-02) |
| La Deck y la NUC no coinciden en la misma red | Medio | Definir la red en la Fase 0; alias SSH por red |

## Forma de trabajo
- Repositorio en `github.com/RAccess17/Control-AMR-SD` (privado). Commits pequeños con mensajes descriptivos.
- Cambio de interfaz ⇒ primero el ICD, después el código.
- Decisión importante ⇒ nueva ADR en `docs/decisiones/`.
- Cambios notables ⇒ `CHANGELOG.md`.
