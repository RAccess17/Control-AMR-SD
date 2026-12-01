# ADR-0009: Tres vistas temáticas y gemelo virtual del cobot

- Estado: **Aceptada** (usuario, 2026-12-01).
- Fecha: 2026-12-01
- Relacionadas: [ADR-0006](0006-metas-nav2-desde-la-deck.md) (metas), [ADR-0007](0007-paro-congela-brazo.md)
  (paro del brazo), [ADR-0008](0008-camara-del-brazo-en-la-deck.md) (cámara; esta ADR reemplaza su
  enmienda de vistas), [ADR-0005](0005-modo-brazo-teaching.md) (modo brazo, propuesta), [ICD v1.9](../interfaz-teleop.md)

## Contexto
- Hasta la v1.8 la pantalla tenía dos vistas: radar (con conexión, velocidad y minimapa) y mapa completo.
  Con la cámara se agregó una tercera. La enmienda de la ADR-0008 proponía que las tres mostraran todo,
  cambiando solo el tamaño de cada panel.
- El usuario prefiere que **cada vista sea un aspecto del AMR** (2026-12-01):
  1. una vista **general**;
  2. una vista del **AMR y su navegación**, autónoma o manual;
  3. una vista del **cobot**: su posición actual con un **gemelo virtual** y la **cámara**.
- La geometría del brazo está en `tlaloc_cobot/cinematica.py` del equipo (DH estándar corregida con el
  CAD) y en su URDF (`tlaloc.urdf` v3, 29-nov). Los datos, leídos en solo lectura el 2026-12-01:

| Parámetro | Valor |
|---|---|
| `a` (m) | `[0, 0.41761, 0.38, 0.22]` |
| `alpha` | `[−π/2, 0, 0, 0]` |
| `d` (m) | `[0.17995, −0.0755, 0, 0]` |
| `theta_off` (°) | `[0, 13.091, −165.361, 180]` |
| `signo_dh` | `[1, 1, −1, 1]` |
| `θ` | `θ = signo·q + theta_off` |
| Límites `q` (°) | `[−90, 90]`, `[−180, 0]`, `[−315, 0]`, `[−175, 175]` |
| Montaje | `cobot_base` en `base_link` a (−0.100, 0, 0.28) m |

- En el plano del brazo, el modelo del equipo (`puntos_plano`) calcula:
  `e2 = −θ2`, `e3 = e2 − θ3`, `e4 = e3 − θ4`; el hombro está a `d1` sobre la base; los tramos miden
  `a2`, `a3` y `a4`.
- `brazo_nxp` publica `/cobot/joint_states` (q1..q4 en rad, desde el homing) a la tasa de su
  telemetría (10 Hz). Hasta la v1.8, `state.cobot.q` llega a la Deck solo a 1 Hz.

## Decisión

### Vistas (Y en ciclo: General → AMR → Cobot)

| Vista | Qué muestra |
|---|---|
| **1. General** | Tablero con lo esencial de todo: conexión y gate, baterías, modo del AMR (manual / Nav2 / rutina y su paso), velocidad ordenada y medida, radar pequeño, minimapa con pose y meta, y una **miniatura del gemelo y de la cámara** con el estado del brazo. |
| **2. AMR y navegación** | **Mapa grande** (tocar para elegir destino, ADR-0006) y **radar grande**, lado a lado. Una franja con el **modo**: manual (sticks) o autónomo (Nav2: dueño de la meta, estado, distancia y tiempo; rutina y su paso). También la velocidad ordenada contra la medida y si las metas están permitidas y por qué. |
| **3. Cobot** | **Gemelo virtual** del brazo con su posición actual, en vista lateral (plano del brazo, con el piso, el cuerpo del AMR y la altura del LiDAR) y vista superior (giro `q1`). Junto a él, la **cámara** en grande y el estado: homing, en trabajo, ocupado, pinza, paro del AMR, ángulos q1..q4 y el resultado del último paro B. |

- Los sticks, LB, B y Start funcionan igual en las tres vistas. La barra superior (estado y baterías) es común.
- La **cámara** se pide en las vistas 1 (miniatura, 2 fps) y 3 (grande, 3 fps). En la 2 no se pide: el
  WiFi queda libre para manejar. Esto reemplaza la enmienda de vistas de la ADR-0008.

### Gemelo del cobot
- **Solo lectura.** Dibuja lo que miden los encoders y **no manda nada al brazo**.
- **Cálculo en la Deck.** Usa las fórmulas del equipo, copiadas en `deck_teleop/cobot.py` con su origen y
  fecha. No hace falta `numpy`: son unas pocas líneas de trigonometría en el plano. Si el equipo cambia
  la geometría, se actualiza ese archivo. Una prueba compara el resultado con valores calculados con
  su `fk_cobot`.
- **Datos desde el puente.** El puente lee `/cobot/joint_states` y envía un mensaje nuevo, `cobot_joints`,
  a ≤ 5 Hz, solo cuando cambia algo (≥ 0.2°) y al menos una vez por segundo (ICD v1.9, ROS-18).
- **Vista lateral.** Dibuja:
  - el piso;
  - el contorno del AMR (de la silueta ya usada);
  - una línea punteada a la altura del LiDAR;
  - el brazo con sus tramos y articulaciones;
  - la pinza (abierta o cerrada según `/cobot/estado`).

  Si el gemelo calcula que la pinza o el antebrazo están a menos de 5 cm del cuerpo o del LiDAR, ese
  tramo se pinta en ámbar. Es solo un aviso visual: la revisión real la hace el firmware del equipo.
- **Sin datos.** Sin homing o sin `joint_states` por más de 2 s, el gemelo aparece en gris con
  «sin datos del brazo».

## Alternativas descartadas
- **Gemelo en 3D** (OpenGL): pesa en la Deck y no aporta para un brazo plano. Las vistas lateral y superior
  muestran todo lo que importa.
- **Gemelo calculado en la NUC** (el puente importa `cinematica.py` del equipo): depende de su workspace,
  lo que contradice ROS-07 («nada de `source` del workspace del equipo»), y agrega `numpy` al puente sin
  necesidad.
- **Usar `state.cobot.q` a 1 Hz:** el gemelo se vería a saltos mientras el brazo se mueve.

## Consecuencias
- (+) Cada vista responde a una pregunta: ¿cómo está todo?, ¿a dónde va y quién lo mueve?, ¿qué hace el brazo?
- (+) El gemelo permite ver la postura del brazo sin acercarse al robot, útil con el brazo montado sobre el LiDAR.
- (−) Las medidas del brazo quedan duplicadas en la Deck; hay que mantenerlas al día si el equipo cambia
  su geometría.
- (−) Más trabajo de interfaz: se rehacen las tres vistas.

## Pendientes
- [x] Aprobación del usuario (esta ADR e ICD v1.9), 2026-12-01.
- [x] Prueba de la cinemática de la Deck contra `fk_cobot` del equipo (< 1 mm, `deck/tests`).
- [x] Prueba en el dominio 99 con `joint_states` falsos (`docs/pruebas/2026-12-01-v19-camara-gemelo.md`).
- [ ] Prueba en vivo con `brazo_nxp`.
