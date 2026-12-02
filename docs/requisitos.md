# Requisitos — Teleoperación del AMR con Steam Deck

> Alcance: módulo **opcional** del reto, para **entrenamiento y mapeo**. No debe
> interferir con la operación autónoma ni ser requisito para que el AMR funcione,
> y debe dejar la configuración de la NUC prácticamente intacta.

Prioridad: **M** = obligatorio, **S** = deseable, **C** = si hay tiempo.

## Funcionales

| ID | Requisito | Prio | Verificación |
|---|---|---|---|
| RF-01 | Mover el AMR (lineal X, lineal Y — base mecanum — y angular Z) con los sticks de la Steam Deck. | M | Prueba en banco |
| RF-02 | Solo hay movimiento mientras se mantiene presionado un botón deadman. | M | `test_safety`, `test_controller` |
| RF-03 | Un botón de paro de emergencia enclavado que además desarma el gate del equipo (`/tlaloc/disarm_motion`); se libera solo con un reset explícito, que también arma el gate (`/tlaloc/arm_motion`). | M | `test_safety` + banco |
| RF-04 | Velocidades limitadas por configuración (`max_linear` en x e y, `max_angular`), nunca por encima del techo (0.35 m/s, 0.60 rad/s) que deja margen bajo el gate del equipo. Valores en [ADR-0003](decisiones/0003-limites-velocidad-aceleracion.md). | M | `test_mapping` |
| RF-05 | Aceleración limitada (rampa) para evitar golpes mecánicos. | S | `test_controller` |
| RF-06 | Zona muerta y curva expo configurables. | S | `test_mapping` |
| RF-07 | Si se desconecta el mando, se envía velocidad cero. | M | `test_controller` |
| RF-08 | Detectar la caída de la sesión SSH en ambos lados: la NUC se detiene (EOF) y la Deck lo muestra e intenta reconectar. | M | Prueba cortando el WiFi |
| RF-09 | Modo `--dry-run` sin NUC (imprime los mensajes) y modo `--probe` para mapear el mando. | S | Manual |
| RF-10 | Mostrar telemetría del robot en la Deck: estado del gate, velocidad medida, LiDAR, mapa con la pose del robot y voltaje de la batería (ICD v1.2–1.4). | S | Banco (2026-11-27: LiDAR y orientación ✔; vector medido solo con los motores, ver relevamiento) |
| RF-11 | Script `bridge.py` en la NUC, lanzado por la sesión SSH, que traduzca los mensajes a `/cmd_vel_nav` (entrada del gate del equipo) y cumpla ROS-01…ROS-09 del [ICD](interfaz-teleop.md). | M | Pruebas del script + banco |
| RF-13 | Ver la cámara del brazo en la Deck **bajo demanda**: pocas imágenes por segundo (≤ 5 fps, ~320 px) del topic comprimido que ya publica el equipo, sin abrir la cámara ni cargar la NUC, con un radar pequeño a la vista ([ADR-0008](decisiones/0008-camara-del-brazo-en-la-deck.md), aceptada). | S | Prueba en el dominio 99 y en vivo |
| RF-12 | Control seguro del cobot (modo BRAZO): cursor con brazo fantasma en el gemelo 3D, pasos cortos, ir al cursor con deadman (LB), pinza, pose de trabajo, rearmar tras el paro y puntos enseñados. Lista blanca en el puente: a `/cobot/cmd` solo `xyz` validado ([ADR-0005](decisiones/0005-modo-brazo-teaching.md) rev. 2 y [ADR-0010](decisiones/0010-gemelo-3d.md), aceptadas 2026-12-02; ICD v1.10, ROS-19). El paro B congela el brazo ([ADR-0007](decisiones/0007-paro-congela-brazo.md)). | S | Pruebas sin robot hechas; falta el dominio 99 con la NUC y el acuerdo del equipo para el dominio 37 |

## Esquema de control (acordado)

| Entrada | Función |
|---|---|
| Stick izquierdo, eje Y | Velocidad lineal X (adelante / atrás) |
| Stick izquierdo, eje X | Velocidad lineal Y (lateral; base mecanum) — agregado 2026-11-27 |
| Stick derecho, eje X | Velocidad angular Z (girar) |
| LB (mantener) | Deadman: sin él no hay movimiento |
| B | Paro de emergencia (enclavado) + desarmar el gate |
| Start (con LB y B sueltos) | Liberar el paro de emergencia + armar el gate |

> Los índices reales de ejes/botones en SteamOS se confirman en la Fase 1 con `--probe`.

## No funcionales

| ID | Requisito | Prio |
|---|---|---|
| RNF-01 | Frecuencia de comando ≥ 20 Hz y latencia extremo a extremo < 100 ms en LAN. | M |
| RNF-02 | Corre en SteamOS (modo escritorio) sin modificar el sistema de solo lectura (venv en `$HOME`). | M |
| RNF-03 | Toda la configuración en un archivo TOML; nada de secretos en el repositorio. | M |
| RNF-04 | La lógica de control se prueba sin hardware (pytest). | M |
| RNF-05 | Contrato de teleoperación versionado en [interfaz-teleop.md](interfaz-teleop.md). | M |
| RNF-06 | Desarrollable también en Windows con un mando de Xbox. | S |
| RNF-07 | Cero interferencia con el trabajo del equipo en la NUC: cambios solo dentro de `~/deck_teleop/` (y la llave SSH), reversibles borrando esa carpeta; nada sobre sus archivos, servicios, entorno ni paquetes ([ICD §1.3](interfaz-teleop.md), [ADR-0004](decisiones/0004-transporte-ssh.md)). | M |

## Fuera de alcance (por ahora)
- Video continuo de alta tasa (H.264, 30 fps). Las imágenes de baja tasa de la cámara del brazo pasan a RF-13 (2026-12-01).
- Control de actuadores aparte de la base móvil.
