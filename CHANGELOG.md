# Changelog

## [No publicado]
### Añadido
- **ICD v1.10: control seguro del cobot desde la Deck** (ROS-19; [ADR-0005](docs/decisiones/0005-modo-brazo-teaching.md) rev. 2). Probado en el dominio 99 (23/23) y con el acuerdo del equipo; **aún no se ha movido el brazo real**.
  - **Modo BRAZO:**
    - se entra y se sale manteniendo View 1 s; al entrar, la base se desarma y deja de recibir velocidades;
    - los sticks mueven un **brazo fantasma** en el gemelo (verde si se puede, rojo si no);
    - **LB + A** va al fantasma, y **LB + cruceta/gatillos** da pasos cortos (2° o 1 cm);
    - **LB + RB + A/X** abre o cierra la pinza; la lista táctil lleva a la pose de trabajo o a puntos enseñados (se guardan con un botón trasero sostenido 0.5 s);
    - **Start 1.5 s** con confirmación rearma el brazo tras un paro.
  - **Seguridad en el puente:**
    - **Lista blanca:** a `/cobot/cmd` solo `xyz` con números validados (alcance, límites y distancia al cuerpo o al LiDAR), con la misma cinemática que la Deck (`cobot.py`). Servicios: solo `pinza_*`, `trabajo` y `rearmar`.
    - **Deadman del brazo:** `cobot_hold` cada 100 ms; si se suelta LB, faltan 0.5 s de hold, llega B o se cierra la sesión con un movimiento en curso, se llama a `/cobot/detener`.
    - **Prioridad del equipo:** si la rutina se ocupa o aparece Nav2 u Optix, el puente sale solo del modo sin tocar nada del equipo.
  - Mensajes `cobot_mode`, `cobot_hold`, `cobot_stop`, `cobot_move`, `cobot_action`, `cobot_mode_result`, `cobot_result` y `state.cobot_ctl`.
- **Gemelo del cobot en 3D** ([ADR-0010](docs/decisiones/0010-gemelo-3d.md)):
  - se dibuja por software con pygame, con caras sombreadas y una cámara orbital (arrastrar, pellizcar y botones ISO / Lado / Arriba);
  - los tramos son cilindros, unidos por esferas en las juntas;
  - se pinta pieza por pieza, ordenada con planos separadores entre las piezas que se tocan en pantalla, y la cámara no baja del piso. Así ya no se ven aristas de abajo ni el chasis tapa las ruedas al girar;
  - el modelo sale de las fotos del AMR: chasis sólido de aluminio, caja de MDF con el LiDAR negro, el paro de emergencia atrás a la izquierda junto al brazo, los tres fusibles y el botón azul, pedestal negro, ruedas mecanum (rodillos blancos en la delantera izquierda y la trasera derecha, negros en las otras dos), motores en carcasas blancas; en hombro y codo, placa hexagonal y funda negras a la salida y «bota» blanca en el codo (el tubo de q2 entra bajo el motor, desfasado 13.091° como en la DH); muñeca con bloque blanco y abrazadera hexagonal, cuerpo giratorio blanco con el soporte vertical del hombro, y la pinza con la cámara;
  - zoom real (pellizcar o los botones + y -);
  - **z-buffer con numpy** en un hilo aparte, con supermuestreo a 1.5× contra el aliasing: ninguna pieza se dibuja encima de otra que está más cerca. El ciclo dibuja la vista en 1.9 ms y la imagen tarda unos 33 ms en el hilo. Sin numpy se usa el orden del pintor. Reemplaza las vistas 2D;
  - los tubos van lado a lado, como en el brazo real: cada uno sale de una abrazadera al costado del motor y ninguno atraviesa una carcasa.
- **Dependencia nueva en la Deck:** numpy (instalado en `~/deck-teleop-venv`).
- `tools/brazo_nxp_falso.py`: imita la consola de la NXP (`xyz`, paro con `!` hasta `rearmar`, «Ocupado», pinza, trabajo). `tools/prueba_v110.py` es la prueba integrada del dominio 99, pendiente de correr. `rutina_brazo_falsos.py` agrega `--sin-brazo`.
- `--dry-run` simula el brazo (modo, movimientos a 20 °/s, paro y rearme) para probar la pantalla sin la NUC.

### Añadido (v1.8 y v1.9)
- **ICD v1.8, cámara del brazo en la Deck (ROS-17, [ADR-0008](docs/decisiones/0008-camara-del-brazo-en-la-deck.md)).**
  - El puente se suscribe **solo cuando la Deck la pide** a `/camera/image_transport/compressed`, que publica el equipo. Nunca abre `/dev/video*` ni lanza nodos.
  - Envía cuadros a 5 fps o menos (3 por defecto), reducidos a 320 px de ancho.
  - Mensajes nuevos: `camera` e `image`, y `state.camera`.
  - Las salidas del puente pasan por un hilo escritor; los cuadros que no alcanzan a salir se descartan.
- **ICD v1.9, tres vistas temáticas y gemelo del cobot (ROS-18, [ADR-0009](docs/decisiones/0009-vistas-tematicas-y-gemelo-del-cobot.md)).**
  - **Vistas:** Y cambia en ciclo entre General, AMR y Cobot:
    - **General:** lo esencial de todo.
    - **AMR:** modo manual o autónomo, mapa para elegir destino y radar en grande. Aquí no se pide la cámara.
    - **Cobot:** gemelo lateral y superior, estado del brazo y cámara en grande.
  - **Datos del gemelo:** el puente lee `/cobot/joint_states` y envía `cobot_joints` (5 Hz o menos; 1 Hz si no cambia).
  - **Cálculo:** la Deck aplica la cinemática del equipo (`deck_teleop/cobot.py`). Si un tramo del brazo pasa cerca del cuerpo o del LiDAR, ese tramo se pinta en ámbar.
- `tools/camara_falsa.py` y `tools/prueba_camara.py` (12/12 OK). `tools/rutina_brazo_falsos.py` ahora publica `joint_states`, y con `--auto` el brazo se mueve. Registro: `docs/pruebas/2026-12-01-v19-camara-gemelo.md`.

### Cambiado
- La app ya no oscurece la pantalla por inactividad: la duerme el ahorro de energía de la Deck. `[ui] keep_awake_s` (60 s) lo impide solo mientras se usa el mando, que el sistema no cuenta como actividad. Reemplaza a `idle_blank_s`.

### Añadido (v1.7)
- **ICD v1.7: adaptación a los nodos nuevos del equipo** (`ajuste_mesa`, `rutina`, `brazo_nxp`, cámara; ver `docs/nuc-relevamiento.md`):
  - **ROS-02 por actividad.** Los sticks solo se bloquean si otro nodo **publicó** en `/cmd_vel_nav` en el último segundo, o si la rutina del equipo está ocupada. Antes bastaba con que existiera un publicador, y `ajuste_mesa`/`rutina` siempre tienen uno. El puente distingue su propio eco. Campo nuevo `other_active`.
  - **ROS-14.** La rutina inactiva ya no bloquea las metas de la Deck. Ocupada, sin estado o con Optix conectado, sí las bloquea.
  - **ROS-15, [ADR-0007](docs/decisiones/0007-paro-congela-brazo.md).** Al presionar B, la Deck manda `estop` con `freeze_arm`. El puente llama a `/cobot/detener` (congela y sostiene el brazo) y, si la rutina está ocupada, a `/rutina/detener`. Responde con `stop_result`. Reconectarse con el paro enclavado no vuelve a detener nada. Del brazo solo se usa `/cobot/detener`.
  - **ROS-16.** `state` agrega la rutina (`ocupado`, `paso`) y el brazo (`homing`, `en_trabajo`, `ocupado`, `paro_amr`, `q`). La Deck los muestra en la sección Conexión, junto con el resultado del paro.
- ADR-0005 (modo brazo) **reactivada** como propuesta, con la actualización de `brazo_nxp` y la cámara.
- `tools/rutina_brazo_falsos.py` y `tools/prueba_v17.py`: prueba integrada de la v1.7 en el dominio 99 (13/13 OK, `docs/pruebas/2026-12-01-v17-dominio99.md`).
- `docs/nuc-relevamiento.md`: cambios del equipo al 2026-12-01.

- `docs/hallazgos-para-el-equipo.md`: problemas del sistema del equipo vistos en las pruebas (H-01: el MCU reporta la batería como inválida, `batt_ok: false`/`batt_mV: 0`, desde que se montó el brazo; H-02: cortes del enlace MCU ⇄ MQTT). Regla de seguridad en CLAUDE.md: el brazo está montado y no se debe desbloquear.
- **Meta de Nav2 en la Deck (ICD v1.5, ROS-13, ADR-0006 parte A):** el puente lee la ruta (`/plan`) y el estado/feedback de `navigate_to_pose` (solo lectura) y la Deck dibuja la ruta y la meta en el minimapa y en el mapa completo, con estado, distancia y tiempo restantes.
- **Enviar metas a Nav2 desde la Deck (ADR-0006 parte B, ICD v1.6, ROS-14):** en el mapa completo se toca el destino (arrastrar fija el rumbo); validación en la Deck (dentro del mapa, huella libre de 0.41 m) y en la NUC (`compute_path_to_pose`, sin mover el robot); ventana de confirmación (A confirma, X cancela, 15 s). **La Deck nunca interrumpe a otro cliente** (Optix, RViz…) ni cancela metas ajenas; el paro B sigue desarmando el gate. X cancela la meta propia; también se cancela al cerrar la sesión.
- `tools/nav2_falso.py` (con `--optix`) y `tools/prueba_metas.py`: pruebas del envío de metas sin robot en el dominio 99.
- El robot se dibuja en el mapa como la **silueta del AMR a escala**, con las medidas del URDF del equipo (chasis 0.57 × 0.335 m, segundo piso, 4 ruedas mecanum, LiDAR y flecha del frente), como lo muestra RViz visto desde arriba.
- **Mapa y batería en la Deck (ICD v1.4, ROS-12):** el puente envía el mapa guardado por el equipo (`~/mapas/*.yaml` + `.pgm`, el más reciente; solo lectura; ~2.5 KB comprimido) con sus zonas, la pose del robot (TF `map → base_link` o, si no hay localización, `odom → base_link`) y la batería (`/tlaloc/battery`, `/tlaloc/battery_level`) en `state`. La Deck muestra un **minimapa** junto al radar (zonas y robot) y, con **Y**, el mapa a pantalla completa (toggle; también con el LiDAR proyectado). Arriba se ven la batería del AMR y la de la propia Deck (`/sys/class/power_supply`).
- Iconos en el escritorio de la Deck (`deck/launcher/`): «Teleop AMR» y «Teleop AMR (prueba, dominio 99)», con `lanzar.sh` (registro en `~/.local/state/deck-teleop/`) e `instalar.sh`.
- Paredes en el radar: los tramos rectos del LiDAR se detectan con *split-and-merge* (corte en huecos > 35 cm o 3 sectores, división en esquinas > 6 cm, fusión de tramos colineales —también no vecinos, con huecos ≤ 60 cm—, tramos ≥ 5 puntos y ≥ 30 cm, ajuste por mínimos cuadrados) y se dibujan como líneas bajo los puntos (`ui.walls`). Ajustado con un escaneo real del laboratorio.
- ICD v1.3: `scan` a 360 sectores de 1° (antes 180 de 2°).
- Los puntos del LiDAR que forman parte de una pared detectada ya no se dibujan (la línea los representa); los que están a menos de 0.5 m se ven siempre en ámbar.
- Aviso «PRUEBA: dominio N, sin robot» cuando la app no usa el dominio del equipo.
- **Telemetría en la Deck (ICD v1.2, RF-10):** el puente envía `odom` (velocidad medida del EKF, ≤ 10 Hz) y `scan` (LiDAR reducido a 180 sectores en `base_link`, ≤ 5 Hz; ROS-11). La pantalla muestra un radar con el LiDAR (frente arriba, anillos de 1 m) y los vectores medido (azul) y ordenado (verde), con arco de giro; los puntos del LiDAR se dibujan encima. `--dry-run` simula telemetría.
- `tools/medir_frenado.py`: distancia de frenado con la odometría del EKF (solo lectura).
- **MVP de la base:** `nuc_bridge/bridge.py` (stdin JSON → `/cmd_vel_nav` vía el gate del equipo; ROS-01…09) y app `deck/` (`python -m deck_teleop`: GameController, deadman/e-stop/reset, rampa, ráfaga de paro, SSH, pantalla con cuidado del OLED), con 45 pruebas pytest.
- `docs/pruebas/2026-11-27-fase3.md`: Fase 3 con ruedas en el aire (bloques A y B, salvo el corte de WiFi); FAULT observado por la IMU del equipo.
- `tools/monitor_gate.py`: monitor de solo lectura del gate para las pruebas con el robot.
- `docs/pruebas/fase3-checklist.md`: checklist de la prueba con el robot real (ruedas en el aire, seguridad, corte de WiFi, frenado y mapeo).
- `tools/gate_falso.py`, `tools/prueba_corte_sesion.py` y `docs/pruebas/2026-11-27-mvp-dominio99.md`: pruebas integradas sin robot en el dominio 99.

### Corregido
- Dos copias de la app abiertas a la vez se tumbaban sus puentes entre sí sin fin (ROS-10). Ahora la app tiene candado de una sola instancia y la segunda avisa y no arranca; el puente sale en silencio si lo cierran mientras arranca.
- ICD v1.1 / **ROS-10**: al arrancar, `bridge.py` cierra puentes anteriores de este proyecto (sesión colgada tras un corte de WiFi), que si no bloquearían a la sesión nueva por ROS-02.
- `bridge.py` moría por `BrokenPipeError` al caerse la sesión SSH y no publicaba cero; ahora termina siempre en cero (EOF, tubería rota, SIGHUP/SIGTERM o excepción).
- `docs/nuc-relevamiento.md`: relevamiento en solo lectura de la NUC (Jazzy, `ROS_DOMAIN_ID` 37, cadena `/cmd_vel_nav` → `motion_safety_gate` → MQTT → firmware).
- ADR-0005 (propuesta): modo brazo / teaching con cursor virtual, embrague para el giroscopio y botones traseros solo para guardar puntos; posición física de la Deck como línea experimental; RF-12.
- `docs/nuc-relevamiento.md`: sección del brazo (`tlaloc_cobot`, 4 GDL, punto a punto a 5 °/s, sin servicio para ir a un punto arbitrario).
- `docs/pruebas/2026-11-27-mando-deck.md`: controles del mando con la API GameController de SDL y giroscopio (solo con Steam cerrado).
- `tools/visor_pruebas.py`: visor guiado en la pantalla de la Deck (lanzado por SSH), con cuidado del OLED; modos `--solo-giro` e `--inclinacion` (medición estática del volante).
- `tools/probe_mando.py` y `tools/prueba_latencia_ssh.py`: herramientas de diagnóstico usadas en las pruebas.
- `docs/pruebas/2026-11-27-latencia-ssh.md`: prueba preliminar de conexión y latencia SSH Deck → NUC.
- ADR-0004: transporte por SSH en lugar de MQTT.
- Documentación de la Fase 0: plan, requisitos, ICD MQTT v0.1, arquitectura y ADR-0001/0002.
- ADR-0003: límites de velocidad y aceleración de la teleoperación (nominal del AMR: 1 m/s).

### Cambiado
- Regla del brazo montado (CLAUDE.md): ya no es "nunca tocar `/cobot/*`". Ahora es: del brazo solo `/cobot/detener` (paro B). Nunca rearmar, inicializar, mover ni la pinza, sin acuerdo.
- La barra de estado es **igual en la vista normal y en el mapa** (misma fuente y posición; se reduce sola si no cabe). Cuando Nav2 u otro programa controla el robot ya no pide «mantén LB»: dice «Navegando (Nav2)» o «Sticks bloqueados». El paro sigue teniendo prioridad.
- Botón **(i)** junto a «Salir» con un tutorial de 4 páginas (controles, pantalla, mapa y destinos, seguridad); tocar avanza, tocar a la izquierda retrocede, (i) o X cierran.
- Textos de la pantalla recortados para que no se salgan de su sección (Conexión en tres líneas cortas, sin «puente listo», sin la leyenda de colores del radar —ahora en el tutorial— y un solo «Sin datos del robot»).
- Pantalla de la Deck en **secciones** (Conexión, Velocidad ordenada, Mapa y Radar) con barra superior (estado y baterías) y ayuda abajo; el aviso de otro publicador dice «Nav2 activo» cuando corresponde.
- Pantalla en negro por inactividad: de 30 s a 120 s (`ui.idle_blank_s`).
- La pantalla avisa «Gate: FAULT → pulsa Start».
- **ICD v1.0 aprobado** por el equipo de la NUC; archivo renombrado de `interfaz-mqtt.md` a `docs/interfaz-teleop.md`. Fase 0 cerrada.
- ADR-0005 en pausa (prioridad: control de la base); variante C (solo IMU) elegida para el experimento de posición física.
- ICD v0.4: red de uso WiFi del Tec; llave dedicada de la Deck autorizada en la NUC; Tailscale descartado (otra tailnet); solo red Tec.
- ICD v0.3: `bridge.py` publica `Twist` en `/cmd_vel_nav` (a través del gate del equipo), con `linear.y` (base mecanum), mensajes `arm`/`arm_result`, e-stop vía `/tlaloc/disarm_motion`, detección de otros publicadores y ROS-09.
- ADR-0003 revisada: límites por debajo del gate (0.20 m/s y 0.50 rad/s por defecto; techo 0.35 m/s y 0.60 rad/s); se cierra el pendiente del ancho de vía.
- ADR-0002 ajustada (B desarma y Start arma el gate); ADR-0004 anota que el Mosquitto existente es el canal NUC ⇄ firmware.
- Esquema de control: stick izquierdo X = lateral.
- ICD v0.2: el transporte pasa de MQTT a **SSH** (stdin/stdout de `bridge.py` en la NUC). Esquema `v` = 2 con campo `t` y mensajes `ready`/`state`; hosts de la NUC, comando de sesión y anti-atraso por TCP.
- ADR-0001: la parte de transporte queda sustituida por ADR-0004. ADR-0002: sin `twist_mux` propio; si no existe, la teleop se usa con Nav2 detenido.
- Uso previsto aclarado: entrenamiento y mapeo. Regla de no interferencia: se permiten cambios en la NUC solo si están aislados en `~/deck_teleop/` y no afectan en nada al equipo.
- Requisitos, arquitectura, plan y README actualizados al transporte SSH.
