# ADR-0003: Límites de velocidad y aceleración para la teleoperación

- Estado: Propuesta (valores iniciales; se ajustan con mediciones en la Fase 3). **Revisada el 2026-11-27** por los límites del gate del equipo (ver al final).
- Fecha: 2026-11-20

## Contexto
- La velocidad nominal del AMR es **1 m/s**.
- No hay una aceleración máxima especificada. El requisito es que sea **segura
  para las personas y para el propio AMR**.
- Quien teleopera no tiene la percepción ni la reacción de Nav2, y suele estar
  cerca del robot.

## Decisión
Valores por defecto (configurables en el TOML, sección `[control]`):

| Parámetro | Valor | Justificación |
|---|---|---|
| `max_linear` | **0.5 m/s** (50 % del nominal) | Margen para reaccionar; con 1 m/s el robot recorre 1 m por cada segundo de reacción |
| `max_linear` en Fases 3 y 4 (banco/piso) | **0.2 m/s** | Primeras pruebas con personas cerca |
| `max_linear_accel` | **0.5 m/s²** | De 0 a 0.5 m/s en 1 s: arranque suave, sin cabeceo ni pérdida de tracción |
| `max_angular` | **1.0 rad/s** (provisional) | Pendiente de recalcular con el ancho de vía (ver abajo) |
| `max_angular_accel` | **2.0 rad/s²** (provisional) | Igual |

Reglas:
1. La Deck **nunca** envía más que `max_linear` aunque la configuración lo permita: el valor se satura en el código a ≤ 1 m/s (nominal).
2. El puente en la NUC vuelve a saturar a la velocidad nominal (ROS-06). Así hay **dos barreras independientes**.
3. La rampa limita la **aceleración**. Al soltar el deadman o con e-stop se ordena cero de inmediato (ADR-0002); en ese caso la desaceleración real la determina el controlador de motores.

## Pendientes
- [ ] Ancho de vía (distancia entre ruedas) para fijar `max_angular`: la velocidad tangencial de la rueda exterior, `ω · b/2`, no debe superar la nominal.
- [ ] En la Fase 3, **medir la distancia de frenado** desde 0.2 y 0.5 m/s al soltar el deadman y al cortar el WiFi (en este caso actúa el watchdog). Si es excesiva, bajar `max_linear` o agregar una rampa de frenado controlada.

## Consecuencias
- (+) Los valores conservadores permiten probar pronto sin riesgo.
- (−) Pueden sentirse lentos; se suben solo con datos medidos y actualizando esta ADR.

## Revisión 2026-11-27 (límites del `motion_safety_gate`)
El relevamiento de la NUC ([nuc-relevamiento.md](../nuc-relevamiento.md)) mostró que todo comando
pasa por el `motion_safety_gate` del equipo, que pone el robot en **FAULT** (requiere rearme)
si recibe `|linear.x|` o `|linear.y|` > 0.40 m/s o `|angular.z|` > 0.70 rad/s.
Además la base es **mecanum**, así que hay límite también para `linear.y`.

Los valores de arriba (0.5 m/s, 1.0 rad/s) provocarían FAULT. **Sustituyen a la tabla anterior:**

| Parámetro | Valor por defecto | Techo en el código | Justificación |
|---|---|---|---|
| `max_linear` (x e y) | **0.20 m/s** | **0.35 m/s** | Igual que `teleop_tlaloc`; el techo deja margen bajo los 0.40 del gate |
| `max_angular` | **0.50 rad/s** | **0.60 rad/s** | Igual que `teleop_tlaloc`; margen bajo los 0.70 del gate |
| `max_linear_accel` | 0.5 m/s² | — | Igual que el `velocity_smoother` de Nav2 del equipo |
| `max_angular_accel` | 1.0 rad/s² | — | Igual que el `velocity_smoother` de Nav2 del equipo |

- Hay **tres barreras**: la Deck (techo en el código), `bridge.py` (ROS-06, satura) y el gate del equipo.
- El pendiente del **ancho de vía se cierra**: el techo angular lo fija el gate, no la cinemática.
- Sigue pendiente medir la distancia de frenado en la Fase 3 (ahora desde 0.20 y 0.35 m/s).
- Si el equipo cambia los límites del gate, esta ADR y el ICD se revisan antes de subir los techos.
