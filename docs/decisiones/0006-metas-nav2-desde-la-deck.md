# ADR-0006: Ver y enviar metas de navegación (Nav2) desde la Deck

- Estado: **Aceptada.** Parte A (ver la meta, ICD v1.5) y parte B (enviar metas, ICD v1.6), esta
  última aprobada por el usuario el 2026-11-28 con la regla de prioridad de abajo. Falta avisar al equipo.
- Fecha: 2026-11-28
- Relacionadas: [ADR-0002](0002-deadman-y-no-bloquear-autonomia.md), [ADR-0004](0004-transporte-ssh.md),
  [ICD](../interfaz-teleop.md), [relevamiento](../nuc-relevamiento.md)

## Contexto
- El modo normal del AMR es el autónomo: **Nav2** (`navegacion.launch.py` del equipo: `map_server`,
  AMCL, planner con A*, controlador MPPI) recibe metas por la acción `navigate_to_pose`.
  Hoy se las manda la rutina de FactoryTalk Optix (`optix_bridge`, zonas INICIO/UR3/CARGA).
- La meta en curso no se publica como tópico, pero el planificador publica la ruta en **`/plan`**
  (su último punto es la meta) y la acción publica estado y *feedback* (distancia y tiempo restantes).
- Nav2 publica velocidad en `/cmd_vel_nav` (por el `velocity_smoother`), el mismo punto que la teleop.
  Sin `twist_mux`, **teleop y Nav2 no conviven**: con Nav2 corriendo, `bridge.py` no publica (ROS-02).
  *(Rev. 2026-12-01, ICD v1.7: ahora solo bloquea mientras Nav2 u otro nodo **está publicando**; la rutina
  del equipo inactiva ya no bloquea las metas, ocupada sí. Ver ROS-02 y ROS-14.)*
- Huella del robot en Nav2: 0.63 × 0.51 m (`footprint` + 0.02 de *padding*), inflado de 0.55 m.

## Parte A — Ver la meta y la ruta (aceptada, solo lectura)
El puente se suscribe a `/plan` y al estado y *feedback* de `navigate_to_pose`, y envía un mensaje
`nav` (ICD v1.5 §4.11). La Deck dibuja la ruta y la meta en el mapa y muestra distancia, tiempo y estado.
No envía nada a Nav2. Muestra también las metas que manda Optix u otro cliente.

## Parte B — Enviar una meta desde la Deck (aceptada)

### Flujo
1. En el **mapa a pantalla completa** (Y), se **toca** el punto de destino en la pantalla táctil.
   Arrastrar el dedo antes de soltar fija el **rumbo** de llegada; un toque sin arrastre usa el rumbo
   desde el robot hacia el punto.
2. **Validación en la Deck** (inmediata, con el mapa que ya tiene):
   - dentro del mapa;
   - la celda y un círculo de **0.41 m** alrededor (radio que circunscribe la huella) son **libres**:
     ni ocupadas ni desconocidas;
   - si falla, el punto se marca en rojo con el motivo y no se puede confirmar.
3. **Validación en la NUC:** el puente pide la ruta a Nav2 con la acción `compute_path_to_pose`,
   **sin moverse**. Sin ruta posible ⇒ rojo, con el motivo.
4. **Ventana de confirmación:** «¿Ir a (x, y), rumbo θ? Ruta de N m». **A** confirma y **X** cancela.
   La ventana se cierra sola a los 15 s sin respuesta.
5. Al confirmar, el puente envía la meta con `navigate_to_pose`.

### Seguridad
- **B** (e-stop) **cancela la meta** además de desarmar el gate (ADR-0002). Salir de la app o que se
  caiga la sesión también la cancela: el puente la cancela en su cierre (ROS-04).
- Solo hay **una meta de la Deck a la vez**: una nueva reemplaza a la anterior.
- Para que el robot se mueva, el gate tiene que estar **armado** (Start), igual que con la teleop.
- La teleop por sticks queda deshabilitada mientras Nav2 corre, porque ROS-02 ya lo impide. La pantalla
  lo indica: «Nav2 activo: teleop por sticks deshabilitada; usa metas».

### Convivencia con el equipo: **el equipo tiene prioridad** (decisión del usuario)
- No se modifica nada suyo: la Deck es **un cliente más** de la acción de Nav2, como `optix_bridge`.
- **La Deck no puede interrumpir a nadie.** No envía metas ni cancela metas ajenas si:
  1. hay **otro cliente** de `navigate_to_pose` conectado: la rutina de Optix (`optix_bridge`),
     RViz en otra computadora o cualquier otro programa. Se detecta por los nodos suscritos a
     `/navigate_to_pose/_action/status`, descontando el propio puente y los clientes internos de Nav2
     (`bt_navigator`, `waypoint_follower`); o
  2. hay una **meta activa que no mandó la Deck**.
  En ese caso la pantalla dice por qué («Optix conectado», «meta de otro cliente en curso») y no deja
  tocar el mapa para mandar metas. No hay forma de saltarse esta regla desde la Deck.
- La Deck solo cancela **sus propias** metas.
- **Excepción de seguridad:** el **paro B** siempre desarma el gate del equipo (ADR-0002), aunque la meta
  sea de otro. Es el paro de emergencia; detener el robot tiene prioridad sobre cualquier rutina.
- Hay que **avisar al equipo** antes de usarla, porque es una forma nueva de mover el robot en
  autónomo.

## Consecuencias
- (+) La Deck sirve también para dirigir el modo autónomo con el mapa, sin RViz ni Optix.
- (+) Toda la planeación, la evasión y los límites siguen en Nav2 y en el gate del equipo.
- (−) Más estado y más pantallas en la Deck; requiere tener Nav2 corriendo (`navegacion.launch.py`).
- (+) La rutina del equipo nunca es interrumpida por la Deck (salvo el paro de emergencia).
- (−) Mientras Optix o RViz estén conectados, la Deck solo puede **ver** la meta, no mandarla.

## Pendientes
- [x] Aprobación de la parte B por el usuario (2026-11-28), con prioridad del equipo.
- [ ] Avisar al equipo de que la Deck puede mandar metas cuando nadie más esté conectado.
- [ ] Probar primero en el dominio 99 con un Nav2 simulado o un servidor de acción falso.
