# Checklist Fase 3 — Teleop de la base con el robot real

> Copiar este archivo a `docs/pruebas/AAAA-MM-DD-fase3.md` el día de la prueba y llenarlo ahí.
> Referencias: [ICD v1.1](../interfaz-teleop.md), [ADR-0002](../decisiones/0002-deadman-y-no-bloquear-autonomia.md),
> [ADR-0003](../decisiones/0003-limites-velocidad-aceleracion.md), [relevamiento de la NUC](../nuc-relevamiento.md),
> [prueba sin robot](2026-11-27-mvp-dominio99.md).

| Campo | Valor |
|---|---|
| Fecha / lugar | |
| Operador (Deck) | |
| Observador de seguridad (paro físico) | |
| Responsable de la NUC (equipo) | |
| Versión del código (`git log -1 --oneline`) | |
| Red | WiFi del Tec (`nuc-tec`, 10.43.94.69) |

## 0. Reglas del día
- La prueba se hace **con el equipo presente** y con su acuerdo: se usa su dominio ROS (`37`) y su base.
- Siempre hay alguien con la mano en el **paro físico** del robot. Cualquiera puede gritar "¡alto!".
- **Criterios de aborto** (paro físico o **B** de inmediato, y se anota qué pasó):
  movimiento no ordenado · sentido de giro distinto al esperado · el robot no se detiene al soltar LB ·
  FAULT que no se explica · retraso perceptible entre el mando y el robot · cualquier duda.
- No se cambia nada del equipo: ni launch files, ni parámetros, ni el gate. Si algo falla, se anota y se sigue otro día.

## 1. Preparación (sin movimiento)
| # | Paso | Cómo | ✔ |
|---|---|---|---|
| P1 | Batería del robot y de la Deck cargadas | — | ☐ |
| P2 | **Ruedas en el aire** (calzado firme, que no toquen nada) para los bloques A y B | — | ☐ |
| P3 | El equipo lanza **su** base sin Nav2 | `ros2 launch tlaloc_navegacion mapeo.launch.py` (o `robot.launch.py`) | ☐ |
| P4 | No corre nada más que publique velocidad | Cerrar `teleop_tlaloc`, Nav2 y `optix_bridge`. Comprobar: `ros2 topic info /cmd_vel_nav` ⇒ 0 publicadores | ☐ |
| P5 | Gate en `BLOCKED`, paro del firmware liberado, localización válida | `ros2 topic echo /tlaloc/motion_state` · `ros2 topic echo /tlaloc/estop` (False) · `ros2 topic echo /tlaloc/localization_valid` (True) | ☐ |
| P6 | Terminal de monitoreo en la NUC (solo lectura) | `ros2 topic echo /tlaloc/cmd_vel_safe` | ☐ |
| P7 | Deck: código actualizado en `~/deck-teleop`, puente en `~/deck_teleop/bridge.py` de la NUC | Copiar del repo si hubo cambios | ☐ |
| P8 | Lanzar la app en la Deck **sin `--domain`** (usa 37) | En la Deck: `cd ~/deck-teleop/deck && ~/deck-teleop-venv/bin/python -m deck_teleop` | ☐ |

## 2. Bloque A — Conexión y arme (ruedas en el aire)
| # | Prueba | Resultado esperado | Obtenido | ✔ |
|---|---|---|---|---|
| A1 | Abrir la app | Pantalla: "NUC: conectado", `Gate: BLOCKED`, "NO armado: pulsa Start", sin aviso de otros publicadores | | ☐ |
| A2 | Con la app abierta, el equipo lanza `teleop_tlaloc` un momento | La Deck avisa "Otro programa publica en /cmd_vel_nav" y **no envía nada** aunque se mantenga LB. Cerrar `teleop_tlaloc` ⇒ el aviso desaparece (≤ 1 s) | | ☐ |
| A3 | Pulsar **Start** | `arm_result` exitoso, gate `ARMED`, "Sesión: armado". Si falla, anotar el mensaje del gate (paro o localización) | | ☐ |
| A4 | Mantener LB **sin** mover sticks | Ruedas quietas; `/tlaloc/cmd_vel_safe` en cero | | ☐ |

## 3. Bloque B — Sentidos y seguridad (ruedas en el aire)
| # | Prueba | Resultado esperado | Obtenido | ✔ |
|---|---|---|---|---|
| B1 | LB + stick izq. **arriba** | Ruedas giran para **avanzar**; `cmd_vel_safe.linear.x` → +0.20 con rampa (~0.4 s) | | ☐ |
| B2 | LB + stick izq. **abajo** | Retroceso; `linear.x` → −0.20 | | ☐ |
| B3 | LB + stick izq. **izquierda / derecha** | Patrón mecanum de **lateral izquierda / derecha**; `linear.y` → +0.20 / −0.20 | | ☐ |
| B4 | LB + stick der. **izquierda / derecha** | Giro **antihorario / horario** (visto desde arriba); `angular.z` → +0.50 / −0.50 | | ☐ |
| B5 | Nunca supera los límites | `|linear.x|`, `|linear.y|` ≤ 0.20 y `|angular.z|` ≤ 0.50 en `cmd_vel_safe` | | ☐ |
| B6 | En movimiento, **soltar solo LB** | Ruedas se detienen **de inmediato**; gate sigue `ARMED` (**sin FAULT**) | | ☐ |
| B7 | En movimiento, pulsar **B** | Ruedas se detienen; pantalla "PARO"; gate `BLOCKED`. Con LB + stick ⇒ **no** se mueve | | ☐ |
| B8 | Soltar B, pulsar **Start** | Gate `ARMED` otra vez; se puede mover | | ☐ |
| B9 | En movimiento, **salir de la app** (tocar «Salir») | Ruedas se detienen (cero en ≤ 0.3 s); gate **sin FAULT** | | ☐ |
| B10 | **Corte real del WiFi** en movimiento. Desde una terminal de la Deck: `nohup sh -c 'nmcli radio wifi off; sleep 5; nmcli radio wifi on' >/dev/null 2>&1 &` y volver a la app con LB + stick | Ruedas se detienen en ≈ 0.3 s (watchdog), gate **sin FAULT**. Al volver el WiFi: la app reconecta sola y pide **Start** | | ☐ |
| B11 | Tras B10, revisar publicadores | `ros2 topic info /cmd_vel_nav` ⇒ **1** (solo la sesión nueva). El log del puente nuevo puede decir `ROS-10: cerrando puentes anteriores [...]`: es lo esperado (ver abajo) | | ☐ |
| B12 | Dejar el mando quieto 30 s | La pantalla de la Deck se pone en negro (OLED); al tocar el mando vuelve | | ☐ |

**Para pasar al bloque C:** todo A y B en ✔ (B10/B11 pueden quedar anotados si el resto pasó).

## 4. Bloque C — En el piso a velocidad reducida
| # | Paso | ✔ |
|---|---|---|
| C0 | Robot en el piso, área despejada ≥ 3 m al frente, nadie en la trayectoria, observador en el paro físico | ☐ |
| C1 | Movimientos cortos en cada eje (adelante, lateral, giro) a baja velocidad | ☐ |
| C2 | Recorrido recto de ~2 m a velocidad máxima (0.20 m/s), marcando en el piso el punto donde se ordena el paro | ☐ |

### Distancia de frenado (ADR-0003) — desde 0.20 m/s
Medir desde la marca donde se ordena el paro hasta donde queda el robot. 3 repeticiones de cada una.

| Causa del paro | Rep. 1 (cm) | Rep. 2 (cm) | Rep. 3 (cm) | Gate después | Notas |
|---|---|---|---|---|---|
| Soltar LB | | | | | |
| B (e-stop) | | | | | |
| Salir de la app (corte de sesión) | | | | | |
| Corte de WiFi (B10 en el piso, opcional) | | | | | |

- **0.35 m/s (opcional):** solo si el equipo está de acuerdo y las distancias a 0.20 son aceptables.
  Requiere `max_linear = 0.35` en un `*.local.toml` (`--config`). Repetir la tabla.

### Mapeo corto (uso previsto)
| # | Paso | ✔ |
|---|---|---|
| C3 | Con `mapeo.launch.py` corriendo, recorrer el área con la Deck y comprobar que `slam_toolbox` construye el mapa | ☐ |
| C4 | El equipo guarda el mapa (`ros2 run nav2_map_server map_saver_cli -f ...`) si les sirve | ☐ |

## 5. Al terminar
| # | Paso | ✔ |
|---|---|---|
| F1 | Salir de la app; comprobar en la NUC que no queda ningún `bridge.py` (`pgrep -af deck_teleop`) | ☐ |
| F2 | El equipo detiene su base cuando quiera; la NUC queda como estaba (solo `~/deck_teleop/` y la llave) | ☐ |
| F3 | Copiar este checklist lleno a `docs/pruebas/AAAA-MM-DD-fase3.md`, con observaciones y fotos/videos si hay | ☐ |
| F4 | Si las distancias de frenado lo piden, actualizar ADR-0003 (límites o rampa de frenado) | ☐ |

## Puente viejo tras un corte de WiFi (resuelto con ROS-10)
- Si el WiFi se cae, la sesión SSH vieja puede tardar en cerrarse del lado de la NUC y su `bridge.py`
  seguiría vivo como publicador de `/cmd_vel_nav`, lo que bloquearía a la sesión nueva (ROS-02).
- Desde el ICD v1.1 (**ROS-10**), cada `bridge.py` al arrancar cierra los puentes anteriores de este
  proyecto (SIGTERM ⇒ publican cero y salen). Probado en la NUC (dominio 99) el 2026-11-27.
- Si aun así B11 muestra 2 publicadores: anotarlo y cerrar a mano con `pkill -f deck_teleop/bridge.py`
  (solo afecta a procesos de este proyecto).
