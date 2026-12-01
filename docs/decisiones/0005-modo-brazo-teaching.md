# ADR-0005: Modo brazo / teaching con la Steam Deck

- Estado: **Propuesta, reactivada** (usuario, 2026-12-01). Del 2026-11-27 al 2026-12-01 estuvo en pausa
  para terminar primero el control de la base. Falta revisarla con el equipo del brazo.
- Fecha: 2026-11-27
- Relacionadas: [ADR-0002](0002-deadman-y-no-bloquear-autonomia.md) (deadman/e-stop),
  [ADR-0004](0004-transporte-ssh.md) (SSH), [relevamiento del brazo](../nuc-relevamiento.md#brazo-tlaloc_cobot-revisado-el-2026-11-27-solo-lectura),
  [prueba del mando e IMU](../pruebas/2026-11-27-mando-deck.md)

## Actualización 2026-12-01 (reactivación)
El equipo cambió el puente del brazo (ver [relevamiento](../nuc-relevamiento.md#cambios-del-equipo-al-2026-12-01)).
Esto cambia varias premisas de abajo:
- **`brazo_nxp` reemplaza a `cobot_bridge`.** Ahora el firmware de la NXP hace la cinemática, la revisión
  de choques, el homing (Hall) y la pinza. Servicios: `inicializar`, `homing`, `trabajo`, `pinza_abrir`,
  `pinza_cerrar`, `detener`, `rearmar`. Mide `/cobot/joint_states` y publica `/cobot/en_trabajo` y `/cobot/estado`.
- Ya existe un canal de texto `/cobot/cmd` para mover a ángulos (`q …`). Solo funciona con
  `permitir_cmd_texto:=true` y lo usa la `rutina`. Podría servir para "ir a un punto", pero es del
  equipo: usarlo desde la Deck requiere su acuerdo.
- Hay una **cámara** (Brio 100) en el brazo, usada por la rutina para corregir el agarre. Esto acerca la
  variante experimental **A** (marcador visual), que antes no tenía cámara.
- **El brazo está montado.** Si se suelta, cae sobre el LiDAR. El paro de la Deck ya lo **congela**
  ([ADR-0007](0007-paro-congela-brazo.md)). Cualquier comando que **mueva** el brazo desde la Deck
  sigue prohibido hasta que el equipo y el usuario aprueben esta ADR.

## Contexto (original, 2026-11-27)
- El AMR es un **MoMA**: base mecanum + brazo articulado de **4 GDL** (`tlaloc_cobot`).
  `q1` gira la base del brazo (±90°, solo hacia el frente), luego hombro, codo y cabeceo de la pinza.
  Alcance ≈ 1.0 m. Espacio de tarea `[x, y, z, φ]` en el marco 0 del brazo.
- El brazo se mueve **punto a punto** a **5 °/s**: el equipo calcula y revisa toda la secuencia
  (cinemática CLIK y choques con piso, base y hombro) y la manda al S32K312 por UART.
  **No hay modo continuo** ni servicio para ir a un punto arbitrario; solo poses fijas y una demo.
- El puerto serie lo abre `cobot_bridge` (del equipo): nadie más puede mandar comandos al brazo.
- La Deck tiene IMU utilizable (acelerómetro sin deriva para inclinación; giroscopio con ruido
  ≤ 0.01 rad/s), pero **solo con Steam cerrado**. Los botones traseros se presionan sin querer al sujetarla.
- La idea del usuario: usar el giroscopio para definir un punto al que vaya el efector final, y los
  botones traseros para fijarlo, como en un *teaching pendant*.

## Opciones
1. **Mover el brazo en vivo** con el mando (*jog* continuo). Descartada: el brazo va a 5 °/s y su
   bridge solo acepta movimientos punto a punto revisados.
2. **Usar la posición física de la Deck como el punto.** No es la opción principal, pero queda como
   **línea experimental** (ver la sección "Experimental" abajo): con solo la IMU, integrar el
   acelerómetro se desvía metros en segundos, así que hace falta un sensor externo o limitarse a
   desplazamientos cortos.
3. **Cursor virtual + teaching (propuesta):** la Deck mueve un punto objetivo *virtual* en el marco
   del brazo, lo muestra con una vista previa, se guarda como punto enseñado y luego el brazo
   va a él con un movimiento revisado por el código del equipo.

## Decisión propuesta: opción 3

### Modos
- Un solo modo activo: **BASE** o **BRAZO**, mostrado en grande en la pantalla de la Deck.
- Cambio de modo: **mantener View 1 s** con el deadman suelto.
- Al entrar en BRAZO, `bridge.py` deja de publicar en `/cmd_vel_nav` y llama a `/tlaloc/disarm_motion`
  (la base queda `BLOCKED`). Para volver a mover la base hace falta Start (ADR-0002).
- En modo BRAZO nunca se mueve la base, y en modo BASE nunca se mueve el brazo.

### Mover el cursor (coordenadas cilíndricas del brazo: azimut θ, alcance r, altura z)
| Entrada | Efecto en el cursor | Fuente |
|---|---|---|
| **Mantener RB** ("embrague") + girar la Deck a izquierda/derecha | θ (azimut, el mismo giro que `q1`) | Giroscopio, **relativo**: componente vertical `ω · ĝ` (proyección sobre la gravedad medida), así no depende de cómo se sostenga la Deck |
| Mantener RB + inclinar hacia ti / hacia afuera | z (altura), relativa a la postura al presionar RB | Acelerómetro (sin deriva) |
| Stick izquierdo Y | r (alcance) | — |
| Stick izquierdo X / stick derecho | Ajuste fino en x, y | — |
| LT / RT | Bajar / subir z fino | — |
| Pantalla táctil (vista superior del área de trabajo) | Colocar el cursor en x, y de un toque | — |
| Sin IMU (Steam abierto) | Solo sticks, gatillos y pantalla táctil | — |

- Al soltar RB el cursor **se queda donde está**: el giroscopio solo se integra mientras el embrague
  está presionado, lo que evita la deriva acumulada.
- La pinza conserva el modo del equipo "muñeca paralela al piso" (φ = 0) salvo que se defina otra cosa.
- El cursor se **satura** al espacio alcanzable (θ ±90°, r ≤ alcance) antes de mostrarse.

### Vista previa (en la Deck, con las reglas del OLED)
- Vista superior y lateral del área de trabajo con: el cursor, la pose actual del brazo
  (leída de **`/cobot/joint_states`**, solo lectura) y los puntos guardados.
- Indicador de validez: **alcanzable / fuera de límites / choque** (piso, base, hombro), calculado con
  las funciones de cinemática del equipo **sin modificarlas** (cómo se importan: pendiente, ver abajo).

### Teaching
| Acción | Entrada |
|---|---|
| Guardar el cursor como punto | **Mantener un botón trasero 0.5 s** (umbral contra los toques accidentales medidos) |
| Elegir un punto guardado | D-pad arriba/abajo |
| Borrar el punto elegido | X mantenido 1 s |
| **Ir al punto elegido** | **A**, solo con **LB (deadman) presionado**; si se suelta LB durante el movimiento ⇒ `/cobot/detener` |
| Paro | **B** ⇒ `/cobot/detener` + desarmar la base (ya implementado en [ADR-0007](0007-paro-congela-brazo.md)). Rearmar el brazo (`/cobot/rearmar`) desde la Deck: **pendiente de acordar**; hoy lo hace el equipo |

- Los puntos se guardan en el **marco 0 del brazo** (no en el mapa: la base se mueve), en un archivo
  de la Deck (p. ej. `~/.config/deck-teleop/puntos.json`).
- Los botones traseros **nunca** generan movimiento ni habilitan nada: solo guardan.

### Lo que necesita del equipo (no se modifica su código desde este proyecto)
- Un servicio en `cobot_bridge` para **ir a un punto** `[x, y, z, φ]`, que use su propia planeación y
  revisión de choques (p. ej. `/cobot/ir_a_punto`; el tipo de mensaje lo definen ellos).
- Correr `cobot_bridge` con `enviar_movimientos = true` y el cero tomado cuando se use el modo brazo.
- Confirmar que `/cobot/detener` es seguro de llamar en cualquier momento (hoy: detiene y sostiene).

## Experimental: posición física de la Deck como punto objetivo
Objetivo: que el efector final vaya a donde **está** la Deck (o la siga), en vez de a un cursor virtual.
Se desarrolla **después** del modo con cursor y **nunca** reemplaza sus protecciones (vista previa,
validación de alcance y choques del equipo, deadman). Siempre termina en un punto que se revisa y
confirma; no hay seguimiento en vivo mientras el brazo vaya a 5 °/s.

| Variante | Cómo | Precisión esperada | Qué hace falta |
|---|---|---|---|
| **A. Marcador visual** (la más prometedora) | Marcador ArUco/AprilTag fijo en la Deck; una cámara en el robot calcula su pose en el marco del brazo | cm, sin deriva | Una cámara en el robot (hoy el relevamiento no muestra ninguna; solo el RPLidar 2D) y su calibración extrínseca con el marco 0. Software del lado de la NUC, en `~/deck_teleop/` |
| **B. Toque con la Deck** | Se apoya la Deck en el punto deseado y se aprieta un botón; la posición se obtiene con A | igual que A | Igual que A; es la misma medición pero en un instante |
| **C. Solo IMU, desplazamiento corto** | Integrar el acelerómetro durante un movimiento corto (≤ 1 s) desde una postura conocida, con corrección de velocidad cero al detenerse (ZUPT) | decenas de cm, empeora rápido | Nada de hardware; sirve solo como experimento para medir el error real |

**Variante elegida para el experimento: C (solo IMU)** — decisión del usuario, 2026-11-27. No requiere
hardware nuevo. Primero se mide su error real con el visor; A y B quedan como alternativas si C no alcanza.

Reglas para el experimental:
- Se activa con una opción explícita (`--experimental-posicion`) y se marca en pantalla como EXPERIMENTAL.
- La pose medida se convierte al marco 0 del brazo y pasa por la **misma** vista previa y validación
  que el cursor virtual. Fuera del alcance o con choque ⇒ no se puede enviar.
- Cualquier sensor nuevo en la NUC sigue la regla de no interferencia (ICD §1.3) y se acuerda con el equipo.

## Consecuencias
- (+) Coincide con cómo funciona el brazo (punto a punto, revisado) y con el paradigma de *teaching pendant*.
- (+) Toda la validación de alcance y choques la sigue haciendo el código del equipo: una sola fuente de verdad.
- (+) El embrague evita la deriva del giroscopio y los toques accidentales no mueven nada.
- (−) Depende de que el equipo agregue el servicio "ir a punto"; sin él solo hay vista previa.
- (−) La IMU exige Steam cerrado; sin IMU el modo funciona, pero solo con sticks y pantalla táctil.
- (−) Más estado en la Deck (modos, puntos, vista previa): requiere una interfaz gráfica (RF-10 se vuelve **S**).
- (−) El ICD tendrá que crecer (mensajes de modo, cursor, puntos, `ir_a_punto`): se haría en una versión aparte.

## Pendientes
- [ ] Revisar esta propuesta con el usuario y con quien desarrolla `brazo_nxp` (antes `tlaloc_cobot`).
- [ ] Rehacer la propuesta con `brazo_nxp`: ¿"ir a punto" por un servicio nuevo del equipo o por `/cobot/cmd`?
- [x] Paro del brazo desde la Deck: [ADR-0007](0007-paro-congela-brazo.md) (2026-12-01).
- [ ] Acordar con el equipo el servicio "ir a punto" (nombre, tipo, respuesta, tiempos).
- [ ] Cómo validar la vista previa con su cinemática sin modificarla: importar `cinematica.py`
      desde su `src` (solo lectura) o pedirles un servicio de validación.
- [ ] Prototipo del cursor en el visor (sin robot): probar el embrague, la proyección `ω · ĝ` y las ganancias.
- [ ] Experimental (variante C elegida): medir con el visor el error de posición de la IMU en
      desplazamientos cortos. Si no alcanza, evaluar A (cámara + marcador).
- [ ] Definir la seguridad del brazo con el equipo: ¿el deadman de la Deck basta, o el brazo
      necesita su propio permiso como el gate de la base?
