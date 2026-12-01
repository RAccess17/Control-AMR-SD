# ADR-0008: Ver la cámara del brazo en la Deck

- Estado: **Aceptada** (usuario, 2026-12-01). Falta avisar al equipo.
- Fecha: 2026-12-01
- Relacionadas: [ADR-0004](0004-transporte-ssh.md) (SSH), [ADR-0005](0005-modo-brazo-teaching.md)
  (modo brazo), [requisitos](../requisitos.md) (RF-13), [ICD v1.8](../interfaz-teleop.md) (§4.15–4.16, ROS-17),
  [relevamiento](../nuc-relevamiento.md#cambios-del-equipo-al-2026-12-01)

## Contexto
- La cámara Logitech **Brio 100** va montada en el brazo. El equipo la usa para corregir el agarre
  (triangulación con dos fotos).
- **Quién la abre:** solo `hw03_camera_node` (de `~/hw03_ws`, del equipo) abre `/dev/video0`, con OpenCV, y publica
  `/camera/image_raw` (`bgr8`, QoS de sensores; por defecto 1280×720 a 30 fps).
- **Versión comprimida:** su `camera.launch.py` también lanza un `image_transport republish`, que la publica en JPEG
  en **`/camera/image_transport/compressed`** (`sensor_msgs/CompressedImage`).
- **Quién la usa:** la triangulación y su visor web (`live_view`) solo se **suscriben** al topic.
- **Un solo dueño:** la V4L2 solo deja que un proceso abra el dispositivo. Si otro proceso lo abriera, el nodo del
  equipo fallaría y la rutina se quedaría sin fotos.
- **Alcance actual:** el video está "fuera de alcance" en los requisitos. El usuario pidió ahora ver la cámara en la Deck
  (2026-12-01). Para teleop y mapeo sirve para ver qué hay frente al brazo y a la pinza.
- **Canal compartido:** todo viaja por la misma sesión SSH que los comandos. La salida del puente (stdout) también lleva
  `state`, `odom` y `scan`.

## Decisión
1. **Solo lectura del topic del equipo.** El puente **nunca** abre `/dev/video0` ni lanza nodos de cámara. Se suscribe a
   `/camera/image_transport/compressed` **solo si alguien lo publica**. Si la cámara del equipo no corre, la Deck
   muestra «Cámara del equipo apagada».
2. **Bajo demanda.**
   - La Deck pide la cámara (`camera` con `on: true`) **solo mientras la vista de cámara está abierta**.
   - El puente crea la suscripción al recibir el pedido y **la destruye** al cerrarse la vista o la sesión.
   - Sin la vista abierta no hay costo ni en la NUC ni en el WiFi.
3. **Tasa y tamaño bajos.**
   - Por defecto **3 fps**, con un techo de 5 fps. Se reenvía el cuadro más reciente y se descartan los demás.
   - Si `cv2` está disponible (viene con `cv_bridge` de ROS Jazzy), el puente reduce el cuadro a ≤ 320 px de ancho
     (JPEG de calidad 60, unos 10–15 KB). Si no, reenvía el JPEG tal cual, solo si mide ≤ 80 KB.
   - Estimación: ≈ 60 KB/s por SSH a 3 fps. El ancho de banda medido para la teleop está muy por encima.
4. **Sin cuadros crudos.** Por defecto no se suscribe a `/camera/image_raw`, porque recibir 30 fps en 1280×720 costaría
   CPU a la NUC mientras corre la rutina. Queda una opción explícita `--camera-raw` solo para pruebas.
5. **La salida nunca bloquea el control.**
   - Toda escritura a stdout pasa por un **hilo escritor con cola**. Los cuadros de cámara ocupan un solo lugar:
     si el WiFi se atrasa, se reemplazan por el más nuevo.
   - Los demás mensajes (`state`, `arm_result`, `stop_result`…) nunca se descartan.
   - Así un WiFi lento no detiene el lazo principal, ni el watchdog (ROS-01) ni el paro.
6. **En la Deck.**
   - **Y** cambia la vista en ciclo: normal → mapa → **cámara** → normal. La vista de cámara solo aparece si la cámara
     está disponible.
   - La vista de cámara ocupa la pantalla con:
     - la barra de estado de siempre;
     - un **radar pequeño** en una esquina, para no perder el LiDAR mientras se maneja;
     - la **edad del cuadro**. Si pasa de 1 s, el cuadro se oscurece y aparece «imagen congelada».
   - Los sticks, LB y B funcionan igual en todas las vistas. Se mantiene el apagado por inactividad del OLED.

## Enmienda 2026-12-01: todos los datos en todas las vistas
> **Reemplazada** el mismo día por las vistas temáticas de la [ADR-0009](0009-vistas-tematicas-y-gemelo-del-cobot.md)
> : la cámara se ve en las vistas General (miniatura, 2 fps) y Cobot (grande, 3 fps), y no en la de
> navegación. Lo demás de esta enmienda sigue igual: se pide mientras se muestra (lo de soltarla con la pantalla apagada ya no aplica: la duerme el sistema).
A pedido del usuario, ver la Deck ya no es cambiar de pantalla, sino **elegir qué se ve en grande**.
Cambian los puntos 2 y 6.

**Vistas.** Las tres muestran siempre estado, velocidad, radar, mapa y cámara. **Y** elige cuál panel va en grande:

| Vista | En grande | En pequeño |
|---|---|---|
| Radar | radar | conexión, velocidad, minimapa y cámara |
| Mapa | mapa | cámara, radar y estado |
| Cámara | cámara | radar, minimapa y estado |

El ciclo de **Y** siempre es radar → mapa → cámara. Si la cámara del equipo está apagada, su panel lo dice.

**Cuándo se pide la cámara.** La Deck la pide **mientras la imagen está en pantalla**, es decir, con la sesión
lista y en cualquier vista:
- en la vista de cámara, a `camera_fps` (3 por defecto);
- en las demás, a `camera_fps_mini` (2 por defecto).

Al cambiar de vista solo se reenvía `camera` con los fps nuevos. **La suelta** (`on: false`):
- ~~cuando la pantalla se apaga por inactividad (OLED)~~: desde 2026-12-01 la app ya no apaga la pantalla
  (la duerme el sistema), así que este caso no aplica;
- si se desactiva con `[ui] camera = false`, por ejemplo con WiFi débil.

**Costo.** Sigue siendo bajo: unos 15 KB/s en miniatura y 23 KB/s en grande, medidos en el dominio 99. La NUC
solo suma una suscripción a un topic que el equipo ya publica. El puente y el ICD no cambian de mensajes;
solo cambia cuándo los envía la Deck.

## Alternativas descartadas
- **Abrir la cámara desde el puente** (`v4l2_camera` u OpenCV): le quitaría el dispositivo al equipo y rompería la rutina.
- **Visor web del equipo (`live_view`, MJPEG por HTTP):** habría que abrir un puerto o un túnel aparte, y dependería de
  que el equipo lo tenga corriendo. No pasa por la sesión SSH ni por sus reglas (una sesión, cierre limpio).
- **Video continuo de alta tasa (H.264/Theora):** necesita GStreamer o FFmpeg en la Deck y en la NUC. Para ver la
  pinza bastan pocas imágenes por segundo.
- **Segundo canal SSH solo para video:** evitaría compartir stdout, pero duplica las sesiones, rompe ROS-10 (una sola
  sesión) y complica el cierre. Con el hilo escritor y el descarte de cuadros no hace falta.

## Consecuencias
- (+) No interfiere con el equipo: solo una suscripción más a un topic que ya publican, y solo mientras la Deck muestra la imagen.
- (+) No hacen falta paquetes nuevos: `pygame` ya decodifica JPEG y `cv2` ya está en la NUC.
- (−) Solo hay imagen si el equipo lanzó su `camera.launch.py` (con el `republish`). Con solo `camera_node` no hay
  versión comprimida, salvo con `--camera-raw`.
- (−) Más tráfico en el WiFi del Tec mientras la vista está abierta. Hay que medir que la latencia de los comandos
  no empeore (RNF-01).
- (−) Mirar la cámara distrae de manejar. Por eso se agrega el radar pequeño en la vista de cámara, y la velocidad
  sigue limitada por ADR-0003.

## Pendientes
- [x] Aprobación del usuario (ADR + ICD v1.8), 2026-12-01.
- [ ] Prueba en el dominio 99 con una cámara falsa (publicador de `CompressedImage`).
- [ ] Prueba en vivo con la cámara del equipo, midiendo la latencia de los comandos con la vista abierta.
- [ ] Avisar al equipo (solo una suscripción de lectura).
