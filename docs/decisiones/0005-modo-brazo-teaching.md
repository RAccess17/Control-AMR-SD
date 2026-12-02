# ADR-0005: Control seguro del cobot desde la Deck (modo brazo y teaching)

- Estado: **Aceptada, rev. 2** (2026-12-02): aprobada por el usuario y con el **acuerdo del equipo** (lo confirmó el
  usuario el mismo día). Ya está instalada en la NUC, pero **el brazo no se mueve desde la Deck hasta que el usuario lo
  indique**, porque el equipo sigue con sus pruebas de recoger piezas.
- Fecha: 2026-11-27 (rev. 1); rev. 2 el 2026-12-02, rehecha con `brazo_nxp`.
- Relacionadas: [ADR-0002](0002-deadman-y-no-bloquear-autonomia.md) (deadman), [ADR-0006](0006-metas-nav2-desde-la-deck.md)
  (prioridad del equipo), [ADR-0007](0007-paro-congela-brazo.md) (paro que congela),
  [ADR-0009](0009-vistas-tematicas-y-gemelo-del-cobot.md) (vista Cobot), [ADR-0010](0010-gemelo-3d.md) (gemelo 3D),
  [relevamiento](../nuc-relevamiento.md)

## Contexto
- **Código leído:** `brazo_nxp.py` (versión del 2-dic) y `rutina.py` del equipo, en solo lectura, el 2026-12-02.
- **Quién hace qué:**
  - **La NXP (firmware):** hace la cinemática, la revisión de choques (`[CHOQUE]`, «fuera de alcance»), el homing y la pinza.
  - **`brazo_nxp`:** solo traduce texto ⇄ UART y alimenta el watchdog de la NXP (si el nodo muere, el brazo se congela).
- **Movimientos:** solo **punto a punto**, con el perfil que tenga la NXP (hoy 20 °/s y 40 °/s²). No hay *jog* continuo.
  - Comandos de la consola: `q <q1> <q2> <q3>` (grados) y `xyz <x> <y> <z>` (mm). Terminan con `[MOVE] OK` o con un texto de falla.
  - `rutina` los manda por **`/cobot/cmd`** y espera el resultado en `/cobot/respuesta`.
- **Servicios (`Trigger`):** `pinza_abrir`, `pinza_cerrar`, `trabajo`, `detener` (`!`: congela y sostiene) y
  `rearmar` (libera el paro de la NXP; se niega si el paro del AMR está activo).
- **El peligro de `/cobot/cmd`:**
  - Acepta **texto libre** de la consola. Solo filtra caracteres, no comandos.
  - Ahí también caben `soltar` (libera los ejes: el brazo **caería sobre el LiDAR**), `homing`, `perfil`,
    `gravedad`, `paralelo`, `wd`, `tele`… Todos ellos cambian estado compartido con el equipo.
  - Solo existe si el equipo lanza `brazo_nxp` con `permitir_cmd_texto:=true`.
- **Respuestas y concurrencia:**
  - `/cobot/respuesta` no identifica quién mandó el comando: `rutina` lo empareja por el texto y la hora.
  - `brazo_nxp` hace **una operación a la vez**: si hay otra en curso, responde «ocupado».
- **Decisiones del usuario** (2026-12-02):
  - **Estilo:** cursor + ir **y** pasos cortos.
  - **Canal:** `/cobot/cmd` **con lista blanca en el puente**.
  - **Además de mover:** pinza, ir a la pose de trabajo, rearmar tras el paro y puntos enseñados.
  - **Gemelo:** en 3D (ADR-0010).

## Decisión propuesta

### 1. Modos BASE y BRAZO
- Hay **un solo modo activo**, que se muestra en grande en la barra superior.
- **Cambio de modo:** mantener **View 1 s** con LB suelto y la base quieta (sin `cmd` distinto de cero en el último segundo).
- **Al entrar en BRAZO:**
  - el puente deja de publicar en `/cmd_vel_nav` y **desarma el gate** (como hace `rutina`);
  - los sticks pasan a mover el cursor;
  - la vista salta a Cobot.
- **Al volver a BASE:** se puede solo con el brazo quieto. La base sigue desarmada hasta presionar Start (ADR-0002).
- **Para entrar en BRAZO hace falta todo esto** (si algo falla, la Deck dice qué falta):
  - `homing=True`, `paro_amr=False` y `ocupado=False`;
  - la rutina no está ocupada;
  - no hay meta de Nav2 activa, ni de la Deck ni del equipo;
  - Optix no está conectado;
  - `/cobot/cmd` tiene suscriptor, es decir, el equipo lanzó con `permitir_cmd_texto:=true`.
- **Si algo de lo anterior cambia estando en BRAZO** (la rutina se ocupa, aparece una meta, Optix se conecta):
  - si hay un movimiento propio en curso, el puente lo detiene con `/cobot/detener`;
  - la Deck vuelve a BASE.
  - **Nunca** se llama a `/rutina/detener` ni se cancela nada del equipo en este caso (ADR-0006: el equipo tiene prioridad).

### 2. Mover el brazo (con LB sostenido)
| Acción | Entrada (modo BRAZO) | Qué manda el puente |
|---|---|---|
| Mover el **cursor** (brazo fantasma en el gemelo) | Stick izq. X = giro (q1), stick izq. Y = alcance r, stick der. Y = altura z. No hace falta LB: el cursor no mueve nada | nada |
| **Ir al cursor** | **LB + A** (A con flanco de subida) | `xyz` con el destino validado |
| **Paso corto** (*jog*) | **LB + D-pad**: ←/→ = q1 ±2°, ↑/↓ = z ±1 cm; LB + LT/RT = r ∓1 cm | `xyz` al TCP actual + paso (el giro de q1 se convierte a xyz); un paso a la vez, sin cola |
| Volver el cursor al brazo real | Stick der. presionado (R3) | nada |

- **Deadman:** soltar LB mientras se mueve un comando de la Deck ⇒ el puente llama a **`/cobot/detener`**,
  que congela y sostiene el brazo. Lo mismo pasa si llega B, si se cierra la sesión o si no llega
  `cobot_hold` en 0.5 s (ver el borrador del ICD).
- **Validación antes de enviar**, en dos capas además de la del firmware:
  1. **En la Deck:** el cursor se satura a los límites `q` y al alcance. Se dibuja **verde** si es válido y
     **rojo** si está fuera de límites o si algún tramo queda a menos de 5 cm del cuerpo o del LiDAR
     (`tramos_cerca`, ahora como bloqueo y no solo como aviso). En rojo, A no hace nada.
  2. **En el puente** (lista blanca):
     - solo arma `xyz %.1f %.1f %.1f` a partir de números (nunca reenvía texto de la Deck);
     - revisa los límites y la misma regla de cercanía con una copia de `cobot.py`, solo matemática, sin `numpy`.

     Si algo no cuadra, responde `cobot_result` con `ok: false` y no manda nada.
  3. **En la NXP:** su revisión de choques y alcance, que es la última palabra.
- **Paso máximo por comando:**
  - **Paso corto:** 5° o 3 cm.
  - **Ir al cursor:** sin tope de distancia, pero la Deck pide confirmar (A de nuevo) si el destino está a más de 30° o 15 cm.

### 3. Otras acciones (con LB sostenido y el brazo quieto)
| Acción | Entrada | Servicio |
|---|---|---|
| Abrir pinza | LB + mantener **RB** 0.5 s y A | `/cobot/pinza_abrir` |
| Cerrar pinza | LB + mantener **RB** 0.5 s y X | `/cobot/pinza_cerrar` |
| Ir a la pose de trabajo | Elegir «Pose de trabajo» en la lista de puntos y LB + A | `/cobot/trabajo` |
| **Rearmar** tras un paro | En BRAZO, con LB y B sueltos: **mantener Start 1.5 s** y confirmar con A en una ventana | `/cobot/rearmar` |

- **Rearmar** queda permitido solo si:
  - `paro_amr=False`;
  - el brazo tiene homing;
  - la rutina no está ocupada.

  La ventana advierte que se libera el paro de la NXP. Rearmar **no mueve** el brazo: se queda sostenido donde estaba.
- **La pinza no se acciona con el brazo en movimiento.**

### 4. Puntos enseñados (teaching)
- **Guardar:** **mantener un botón trasero 0.5 s** guarda el TCP actual del brazo real (`xyz` en mm) y, como dato, q1..q4.
  Los traseros **nunca** mueven nada (ADR-0005 rev. 1).
- **Elegir:** en la lista táctil de la vista Cobot. El primer elemento siempre es «Pose de trabajo» (servicio del equipo).
- **Ir:** LB + A, por la misma validación de la sección 2, con `xyz` del TCP guardado.
- **Dónde se guardan:** en `~/.config/deck-teleop/puntos.json` de la Deck, con nombre automático
  (P1, P2…) y fecha. Se borran manteniendo X 1 s sobre el punto elegido.

### 5. Lo que la Deck NUNCA hace con el brazo
- Mandar `soltar`, `homing`, `inicializar`, `perfil`, `gravedad`, `paralelo`, `velmin`, `wd`, `tele` ni ningún
  texto que no salga de la lista blanca.
- Llamar `/cobot/homing` o `/cobot/inicializar`, o publicar en `/tlaloc/estop`.
- Lanzar o detener `brazo_nxp` o `rutina`.
- Mover el brazo y la base a la vez.

### 6. Gemelo
- **Vista Cobot en modo BRAZO:** el gemelo 3D (ADR-0010) muestra el brazo real y, encima, el **fantasma** del
  cursor (verde o rojo).
- **Lista y estado:** debajo van la lista de puntos y el estado de la NXP (ocupado, paro, último resultado).

## Mensajes
Pasaron al [ICD v1.10](../interfaz-teleop.md) (§4.18 y ROS-19): `cobot_mode`, `cobot_hold`, `cobot_stop`, `cobot_move`
(solo `xyz` en mm), `cobot_action`, `cobot_mode_result`, `cobot_result` y `state.cobot_ctl`. En modo BRAZO el puente no publica
en `/cmd_vel_nav`.

## Alternativas descartadas
- **Reenviar texto de la Deck a `/cobot/cmd`:** una sola cadena equivocada (`soltar`) tira el brazo sobre el LiDAR.
- **Pedir al equipo un servicio dedicado:** es más limpio, pero depende de su tiempo. Si lo agregan, se cambia
  el puente sin tocar la Deck, porque el mensaje `cobot_move` es el mismo.
- ***Jog* continuo:** el firmware no tiene modo continuo. Los pasos cortos son lo más parecido sin tocarlo.

## Consecuencias
- (+) **Tres capas de validación** (Deck, puente y NXP), con deadman y paro que congela.
- (+) **Lo que no está en la lista blanca no se puede mandar**, ni por error ni por un mensaje mal formado.
- (−) **Depende de que el equipo lance `brazo_nxp` con `permitir_cmd_texto:=true`** y de que acepte que usemos su canal.
- (−) **Si la Deck y la rutina comparten `/cobot/respuesta`**, el puente tiene que emparejar por texto y hora, igual que `rutina`.
- (−) **Rearmar desde la Deck** es una acción sensible: va con una ventana de confirmación y solo si se cumplen las condiciones de la sección 3.

## Experimental: posición física de la Deck (sin cambios desde la rev. 1)
- **Variante elegida:** C, solo la IMU con desplazamientos cortos y ZUPT.
- **Validación:** el punto medido pasa por la misma validación que el cursor.
- **Cuándo:** se deja para después del modo con cursor.

## Pendientes
- [x] Aprobación del usuario (esta revisión y ADR-0010), 2026-12-02.
- [x] Respuestas del usuario (2026-12-02): `xyz` va en **mm**; q4 no se ordena aparte (la NXP lo resuelve en
      `xyz`), así que **todos los movimientos de la Deck usan `xyz`** (los puntos enseñados guardan el TCP);
      `!` deja la NXP en paro hasta `rearmar`.
- [ ] Confirmar con el equipo qué orientación de la pinza elige la NXP en `xyz` (la Deck dibuja el fantasma
      con la pinza horizontal).
- [x] **Acuerdo del equipo** (2026-12-02, según el usuario):
  - usar `/cobot/cmd` con lista blanca;
  - lanzar con `permitir_cmd_texto:=true`;
  - que la Deck llame `pinza_*`, `trabajo` y `rearmar`.
- [x] Probado en el dominio 99 con `tools/brazo_nxp_falso.py` (consola, fallas, «ocupado», paro y rearme): 23/23 OK
      (`docs/pruebas/2026-12-02-v110-sin-robot.md`).
- [ ] Primera prueba en vivo: brazo en la pose de trabajo, con el equipo presente y pasos cortos de 2° solamente.
