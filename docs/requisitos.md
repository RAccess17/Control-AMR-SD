# Requisitos — Teleoperación del AMR con Steam Deck

> Alcance: módulo **opcional** del reto. No debe interferir con la operación
> autónoma ni ser requisito para que el AMR funcione.

Prioridad: **M** = obligatorio, **S** = deseable, **C** = si hay tiempo.

## Funcionales

| ID | Requisito | Prio | Verificación |
|---|---|---|---|
| RF-01 | Mover el AMR (lineal X y angular Z) con los sticks de la Steam Deck. | M | Prueba en banco |
| RF-02 | Solo hay movimiento mientras se mantiene presionado un botón deadman. | M | `test_safety`, `test_controller` |
| RF-03 | Un botón de paro de emergencia enclavado; se libera solo con un reset explícito. | M | `test_safety` |
| RF-04 | Velocidades limitadas por configuración (`max_linear`, `max_angular`), nunca por encima del nominal (1 m/s). Valores en [ADR-0003](decisiones/0003-limites-velocidad-aceleracion.md). | M | `test_mapping` |
| RF-05 | Aceleración limitada (rampa) para evitar golpes mecánicos. | S | `test_controller` |
| RF-06 | Zona muerta y curva expo configurables. | S | `test_mapping` |
| RF-07 | Si se desconecta el mando, se envía velocidad cero. | M | `test_controller` |
| RF-08 | Publicar presencia (`online`/`offline` con LWT). | S | Prueba con broker |
| RF-09 | Modo `--dry-run` sin broker y modo `--probe` para mapear el mando. | S | Manual |
| RF-10 | Mostrar telemetría del robot en la Deck. | C | — |
| RF-11 | Nodo puente en la NUC (ROS 2) que traduzca los mensajes MQTT a `/cmd_vel` y cumpla ROS-01…ROS-06 del [ICD](interfaz-mqtt.md). | M | Pruebas del nodo + banco |

## Esquema de control (acordado)

| Entrada | Función |
|---|---|
| Stick izquierdo, eje Y | Velocidad lineal X (adelante / atrás) |
| Stick derecho, eje X | Velocidad angular Z (girar) |
| LB (mantener) | Deadman: sin él no hay movimiento |
| B | Paro de emergencia (enclavado) |
| Start (con LB y B sueltos) | Liberar el paro de emergencia |

> Los índices reales de ejes/botones en SteamOS se confirman en la Fase 1 con `--probe`.

## No funcionales

| ID | Requisito | Prio |
|---|---|---|
| RNF-01 | Frecuencia de comando ≥ 20 Hz y latencia extremo a extremo < 100 ms en LAN. | M |
| RNF-02 | Corre en SteamOS (modo escritorio) sin modificar el sistema de solo lectura (venv en `$HOME`). | M |
| RNF-03 | Toda la configuración en un archivo TOML; nada de secretos en el repositorio. | M |
| RNF-04 | La lógica de control se prueba sin hardware (pytest). | M |
| RNF-05 | Contrato MQTT versionado en [interfaz-mqtt.md](interfaz-mqtt.md). | M |
| RNF-06 | Desarrollable también en Windows con un mando de Xbox. | S |

## Fuera de alcance (por ahora)
- Video del robot en la Deck.
- Control de actuadores aparte de la base móvil.
