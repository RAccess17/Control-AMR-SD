# ADR-0007: El paro B de la Deck congela el brazo y detiene la rutina

- Estado: **Aceptada** (usuario, 2026-12-01). Falta avisar al equipo.
- Fecha: 2026-12-01
- Relacionadas: [ADR-0002](0002-deadman-y-no-bloquear-autonomia.md) (deadman/e-stop),
  [ADR-0005](0005-modo-brazo-teaching.md) (modo brazo), [ADR-0006](0006-metas-nav2-desde-la-deck.md)
  (prioridad del equipo), [ICD v1.7](../interfaz-teleop.md) (ROS-15, `stop_result`),
  [relevamiento](../nuc-relevamiento.md#cambios-del-equipo-al-2026-12-01)

## Contexto
- Desde el 2026-11-29 el brazo de 4 GDL está **montado sobre el AMR**. Si se **suelta**
  (sin par en los motores), cae sobre el LiDAR. Hasta ahora la regla del proyecto era no tocar
  nada de `/cobot/*`, y el paro B de la Deck solo desarmaba el gate de la base.
- El equipo cambió el puente del brazo por `brazo_nxp` (2026-11-30). Leído en solo lectura:
  - `/cobot/detener` (`Trigger`) solo escribe `!` en el puerto de la NXP: **congela y sostiene**
    los ejes. Responde al instante, sin esperar al firmware.
  - `/cobot/rearmar` libera el paro de la NXP; `/tlaloc/estop` (paro físico) ya manda `!` + `paro`.
  - Si el nodo muere, el *watchdog* de la NXP también congela el brazo.
- El nodo `rutina` (en `navegacion.launch.py`) mueve base y brazo durante el ciclo de la celda y
  manda comandos al brazo por `/cobot/cmd`. Si solo se congela el brazo, la rutina seguiría con el
  siguiente paso. `/rutina/detener` aborta la rutina, cancela su meta de Nav2, desarma la base y
  llama a `/cobot/detener`. Es lo mismo que hace el botón DETENER de Optix.
- Petición del usuario: "cuando se active el paro se **CONGELE** el brazo, no que caiga".

## Decisión
1. Al **presionar B**, la Deck envía `estop` con `freeze_arm: true`. Además de lo de siempre
   (cero y desarmar el gate), el puente:
   - llama a **`/cobot/detener`**, siempre;
   - llama a **`/rutina/detener`** solo si `/rutina/estado` dice `ocupado: true`.
   Cada llamada se reporta a la Deck con `stop_result`.
2. Del brazo, el proyecto **solo** llama a `/cobot/detener`. **Nunca** llama a `rearmar`,
   `inicializar`, `homing`, `trabajo` ni `pinza_*`, ni publica en `/cobot/cmd`. El rearme del
   brazo (y de la rutina) lo hace el equipo. Start en la Deck solo rearma la base.
3. Solo un B **nuevo** congela. El reenvío del `estop` al reconectarse va sin `freeze_arm`. Así,
   una Deck que se reconecta con el paro enclavado no detiene una rutina que el equipo volvió a
   arrancar mientras tanto. Ni el watchdog ni el cierre de la sesión tocan el brazo.
4. Si `brazo_nxp` o `rutina` no corren, el servicio no existe. El puente lo informa
   (`success: false`) y sigue: el paro de la base no depende del brazo.

> **Nota 2026-12-02 (ICD v1.10):** la regla 2 se amplía con la [ADR-0005](0005-modo-brazo-teaching.md) rev. 2.
> **Solo en modo BRAZO** y con el deadman de la Deck, el puente puede:
> - publicar `xyz` validado en `/cobot/cmd` (lista blanca);
> - llamar `pinza_*`, `trabajo` y `rearmar`.
>
> `inicializar`, `homing` y cualquier otro texto siguen prohibidos. Fuera del modo BRAZO todo sigue igual que en esta ADR.

## Excepción a la prioridad del equipo (ADR-0006)
La Deck sigue sin poder **mandar** nada si el equipo está usando el robot. El paro es la excepción,
como ya lo era con el gate: un paro debe parar todo, aunque la rutina la haya iniciado Optix.

## Alternativas descartadas
- **Llamar a `/tlaloc/estop` o publicar en él:** es del firmware; publicar ahí rompe la regla de no
  interferencia (ICD §1.3) y el rearme quedaría a cargo de otro sistema.
- **Solo `/cobot/detener`, sin la rutina:** la rutina seguiría mandando comandos al brazo.
- **Congelar también al cortarse la sesión:** un corte de WiFi detendría el ciclo del equipo sin
  que nadie lo pida. La base ya se detiene sola (ROS-01/04).

## Consecuencias
- (+) El paro de la Deck protege el LiDAR: el brazo queda sostenido, no cae.
- (+) Cambio mínimo en la NUC: solo dos clientes de servicio nuevos en el propio puente.
- (−) Un B de la Deck detiene el ciclo de la celda aunque lo haya iniciado Optix; para seguir hay que
  rearmar el brazo y volver a dar INICIAR. Hay que **avisarle al equipo**.
- (−) Se elimina la regla "nunca tocar `/cobot/*`" (CLAUDE.md, memoria). Queda: "del brazo solo
  `/cobot/detener`; nunca nada que lo suelte o lo mueva sin acuerdo".

## Pendientes
- [ ] Avisar al equipo y confirmar que `/cobot/detener` es seguro en cualquier estado (homing,
      movimiento, pinza).
- [x] Prueba en vivo con el equipo presente (2026-12-01): B congeló el brazo sin moverlo y desarmó
      el gate; Start solo rearmó la base ([registro](../pruebas/2026-12-01-v17-dominio99.md)).
- [ ] B con la rutina ocupada (`/rutina/detener`) con el robot real.
