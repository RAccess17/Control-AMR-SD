# ICD — Interfaz de teleoperación Steam Deck ⇄ NUC (ROS 2)

| Campo | Valor |
|---|---|
| Versión del documento | **1.10** (APROBADO; 1.1 = ROS-10, 1.2 = telemetría, 1.3 = `scan` a 1°, 1.4 = mapa, pose y batería, 1.5 = meta de Nav2, 1.6 = enviar metas, 1.7 = convivencia por actividad, rutina y paro del brazo, 1.8 = cámara bajo demanda, 1.9 = gemelo del cobot, 1.10 = control seguro del cobot; compatibles con 1.0) |
| Versión de esquema (`v`) | 2 |
| Emisor | Steam Deck (`deck-teleop`) |
| Receptor | `bridge.py` en la NUC, lanzado por la propia sesión SSH (RF-11) |
| Transporte | SSH (stdin/stdout), ver [ADR-0004](decisiones/0004-transporte-ssh.md). Hasta la v0.4 el archivo se llamaba `interfaz-mqtt.md`. |
| Lado ROS 2 existente | [Relevamiento de la NUC](nuc-relevamiento.md) (2026-11-27) |

> Este documento es el **contrato** entre ambos lados. Cualquier cambio en el
> canal o en los mensajes se hace primero aquí, se incrementa la versión y después
> se implementa. Cambios incompatibles ⇒ incrementar `v`.

> **Uso previsto:** entrenamiento y mapeo. El modo normal del AMR (Tlaloc, mecanum)
> es el autónomo; la teleop no debe ser necesaria para operarlo ni interferir con
> lo que ya existe en la NUC.

## 1. Conexión

### 1.1 Hosts
| Equipo | Dirección | Usuario | Red | Verificado |
|---|---|---|---|---|
| NUC | `10.43.94.69` | `ciberfisicos1` | WiFi del Tec — **red de uso elegida** | Sí, con la llave de la Deck (2026-11-27) |
| NUC | `192.168.50.122` | `ciberfisicos1` | Router del robot (`eno1`) | No (la Deck no está en esa red) |
| NUC | `100.89.36.8` | `ciberfisicos1` | Tailscale | **Descartado** para la teleop: la NUC está en otra tailnet (cuenta `jpatito16`) |
| Steam Deck | `steamdeck` (Tailscale) / DHCP en el WiFi del Tec | `deck` | — | Sí |

- **Ruta de operación:** Deck → NUC por SSH directo.
- **Ruta de desarrollo/administración:** laptop → Deck (Tailscale, solo para llegar a la Deck) → NUC por la red Tec, con `ssh -J`.
- En la Deck, `~/.ssh/config` (creado el 2026-11-27) define `nuc-tec` (10.43.94.69) y
  `nuc` (192.168.50.122), todos con `IdentityFile ~/.ssh/id_ed25519_nuc` e
  `IdentitiesOnly yes`, así la IP no queda en el código.

### 1.2 Comando de sesión
La Deck lanza (valores configurables en `config/*.toml`, sección `[ssh]`):

```bash
ssh -T -o BatchMode=yes -o ConnectTimeout=5 \
    -o ServerAliveInterval=1 -o ServerAliveCountMax=3 \
    nuc-tec 'ROS_DOMAIN_ID={ros_domain_id} bash -c "source /opt/ros/{ros_distro}/setup.bash && exec python3 -u ~/deck_teleop/bridge.py"'
```

| Parámetro TOML | Valor actual | Origen |
|---|---|---|
| `ssh.host` | `nuc-tec` | Alias de `~/.ssh/config` |
| `ssh.ros_distro` | `jazzy` | `/opt/ros/jazzy` |
| `ssh.ros_domain_id` | `37` | `~/.bashrc` del equipo (no se carga en sesiones no interactivas, por eso se pasa explícito) |

- `-T`: sin TTY, para que stdin/stdout sean un canal limpio.
- `BatchMode=yes`: solo llave, nunca pide contraseña.
- `ServerAlive*`: detecta en ≈ 3 s una conexión muerta que TCP todavía no reporta.
- No se hace `source` del workspace del equipo: `bridge.py` solo usa `geometry_msgs`,
  `std_msgs` y `std_srvs`, que vienen con ROS 2.

### 1.3 Autenticación y huella en la NUC
- Llave dedicada de la Deck: `~/.ssh/id_ed25519_nuc` (ed25519, sin frase, comentario
  `deck-teleop@steamdeck`), generada el 2026-11-27. Su línea se **agregó al final** de
  `~/.ssh/authorized_keys` de `ciberfisicos1`; las tres llaves que ya había quedaron intactas.
  Respaldo previo en `~/deck_teleop/respaldo/authorized_keys.antes-20261127`.
  Para quitarla: borrar la línea que termina en `deck-teleop@steamdeck`.
  Opcional más adelante: restringirla con `command=` y `restrict` para que solo pueda lanzar el puente.
- **Regla de no interferencia en la NUC:** se permiten cambios en la NUC, siempre que
  **no afecten en nada** el trabajo del equipo. En la práctica:
  - Todo lo de este proyecto vive en `~/deck_teleop/` (o en un `venv` propio dentro de esa carpeta).
  - **No** se modifican archivos, workspaces, launch files, parámetros ni servicios del equipo,
    ni el `~/.bashrc` ni variables de entorno globales (`ROS_DOMAIN_ID`, `RMW_*`…).
  - **No** se instalan ni actualizan paquetes del sistema (`apt`) ni de ROS que el equipo use.
  - **No** se reinician ni detienen nodos o servicios del equipo; detener Nav2 lo decide el equipo.
  - **No** se publica en topics que son de otros nodos (`/tlaloc/estop`, `/tlaloc/cmd_vel_safe`,
    `/tlaloc/localization_valid`…) ni en el broker MQTT.
  - Antes de cualquier cambio se revisa qué existe (solo lectura) y se documenta en el ICD
    qué se agregó y cómo quitarlo. Borrar `~/deck_teleop/` y la línea de `authorized_keys`
    debe dejar la NUC exactamente como estaba.
- Ninguna contraseña ni llave privada en el repositorio.

## 2. Integración con ROS 2 (lo que ya existe)

`bridge.py` entra a la cadena del equipo **por el mismo punto que su teleop de teclado**,
así que todo comando pasa por `motion_safety_gate` ([detalle](nuc-relevamiento.md)):

```
Deck ──SSH──► bridge.py ─► /cmd_vel_nav ─► motion_safety_gate ─► /tlaloc/cmd_vel_safe ─► cmd_vel_bridge ─► MQTT ─► S32K344
```

| Interfaz | Tipo | Uso por `bridge.py` |
|---|---|---|
| `/cmd_vel_nav` | `geometry_msgs/msg/Twist` | **Publica** los comandos (`linear.x`, `linear.y`, `angular.z`) |
| `/tlaloc/arm_motion` | `std_srvs/srv/Trigger` | **Llama** al recibir `arm` (Start en la Deck) |
| `/tlaloc/disarm_motion` | `std_srvs/srv/Trigger` | **Llama** al recibir `estop` activo (B en la Deck) |
| `/tlaloc/motion_state` | `std_msgs/msg/String` | **Lee** (`BLOCKED`/`ARMED`/`FAULT`) para reportarlo a la Deck |
| `/tlaloc/motion_enabled` | `std_msgs/msg/Bool` | **Lee** para reportarlo a la Deck |
| `/cmd_vel_nav` | `geometry_msgs/msg/Twist` | **Lee** (desde v1.7) para saber si otro nodo está moviendo el robot (ROS-02) |
| `/rutina/estado` | `std_msgs/msg/String` (JSON) | **Lee** (desde v1.7): `ocupado` y `paso` de la rutina del equipo (ROS-16) |
| `/cobot/estado` | `std_msgs/msg/String` | **Lee** (desde v1.7): estado del brazo de `brazo_nxp` (ROS-16) |
| `/cobot/joint_states` | `sensor_msgs/msg/JointState` | **Lee** (desde v1.9): ángulos q1..q4 para el gemelo de la Deck (ROS-18) |
| `/cobot/detener` | `std_srvs/srv/Trigger` | **Llama** (desde v1.7) al presionar B: congela y **sostiene** el brazo (ROS-15) |
| `/rutina/detener` | `std_srvs/srv/Trigger` | **Llama** (desde v1.7) al presionar B, **solo si la rutina está ocupada** (ROS-15) |
| `/camera/image_transport/compressed` | `sensor_msgs/msg/CompressedImage` (JPEG) | **Lee** (v1.8) solo mientras la Deck pide la cámara (ROS-17). Lo publica el `camera.launch.py` del equipo |
| `/cobot/cmd` | `std_msgs/msg/String` | **Publica** (v1.10), solo en modo BRAZO y **solo** `xyz <x> <y> <z>` armado por el puente con números validados (lista blanca, ROS-19). Existe solo si el equipo lanza `brazo_nxp` con `permitir_cmd_texto:=true` |
| `/cobot/respuesta` | `std_msgs/msg/String` (JSON) | **Lee** (v1.10): resultado de cada comando de `/cobot/cmd`; el puente toma solo el de su propio comando (mismo texto, después de enviarlo) |
| `/cobot/pinza_abrir`, `/cobot/pinza_cerrar`, `/cobot/trabajo`, `/cobot/rearmar` | `std_srvs/srv/Trigger` | **Llama** (v1.10) solo con `cobot_action` en modo BRAZO (ROS-19) |

Precondiciones de uso (las pone el equipo, no este proyecto):
- La base del robot corriendo: `mapeo.launch.py` (mapeo) o `robot.launch.py`.
- `teleop_tlaloc` cerrado. Desde v1.7 Nav2, `rutina`, `ajuste_mesa` y `optix_bridge` pueden estar
  corriendo: la teleop solo se bloquea mientras alguno de ellos **está moviendo** el robot (ROS-02)
  o la rutina está ocupada.

## 3. Canal

| Flujo | Dirección | Formato | Uso |
|---|---|---|---|
| stdin de `bridge.py` | Deck → NUC | JSON por línea (`\n`), UTF-8 | Comandos |
| stdout de `bridge.py` | NUC → Deck | JSON por línea | Estado del puente y del gate |
| stderr de `bridge.py` | NUC → Deck | Texto libre | Log (la Deck lo muestra/guarda, no lo interpreta) |

Cada mensaje lleva un campo `t` (tipo). Un mensaje con `t` o `v` desconocidos se descarta y se registra (ROS-05).

## 4. Mensajes (JSON, UTF-8, una línea cada uno)

Campos comunes:
- `v` (int): versión de esquema (`2`).
- `t` (str): tipo de mensaje.
- `stamp` (float): tiempo UNIX en segundos del emisor. **Informativo**; no se usa
  para validar frescura (los relojes no están sincronizados).

### 4.1 Deck → NUC: `cmd`
Estructura espejo de `geometry_msgs/msg/Twist`.

```json
{"v":2,"t":"cmd","seq":42,"stamp":1763680000.123,"linear":{"x":0.15,"y":-0.05,"z":0.0},"angular":{"x":0.0,"y":0.0,"z":-0.3}}
```

| Campo | Unidad | Rango | Notas |
|---|---|---|---|
| `seq` | — | entero creciente por sesión | Detectar pérdidas/atrasos; empieza en 0 en cada sesión |
| `linear.x` | m/s | ±`max_linear` (≤ 0.35) | + = adelante (REP-103) |
| `linear.y` | m/s | ±`max_linear` (≤ 0.35) | + = izquierda (REP-103). Base mecanum |
| `angular.z` | rad/s | ±`max_angular` (≤ 0.60) | + = giro antihorario (izquierda) |
| `linear.z`, `angular.x`, `angular.y` | — | siempre `0.0` | El gate marca FAULT si no son cero |

Límites en [ADR-0003](decisiones/0003-limites-velocidad-aceleracion.md): siempre por debajo
de los del gate (0.40 m/s, 0.70 rad/s), porque superarlos provoca FAULT.

### 4.2 Deck → NUC: `estop`
```json
{"v":2,"t":"estop","stamp":1763680000.123,"active":true}
```
- `active: true` ⇒ `bridge.py` publica cero, llama a `/tlaloc/disarm_motion` e ignora `cmd` hasta recibir `arm`.
- Se envía al cambiar de estado y **una vez al inicio de cada sesión** (tras `ready`).

Desde v1.7, campo opcional `freeze_arm` ([ADR-0007](decisiones/0007-paro-congela-brazo.md)):
```json
{"v":2,"t":"estop","stamp":1763680000.123,"active":true,"freeze_arm":true}
```
- `freeze_arm: true` ⇒ además, `bridge.py` congela el brazo (`/cobot/detener`) y, si la rutina está
  ocupada, la detiene (`/rutina/detener`). Responde con `stop_result` (§4.14). Ver ROS-15.
- La Deck lo pone en `true` **solo en el `estop` que corresponde a presionar B** (hasta 3 s después,
  si el enlace no estaba listo). El reenvío al inicio de cada sesión va sin `freeze_arm`, para que
  reconectarse con el paro enclavado no vuelva a detener la rutina del equipo.
- Ausente o `false` ⇒ comportamiento de la v1.6.

### 4.3 Deck → NUC: `arm`
```json
{"v":2,"t":"arm","stamp":1763680000.123}
```
Lo envía la Deck al pulsar **Start** (con LB y B sueltos). `bridge.py` publica cero, llama
a `/tlaloc/arm_motion` y, si tuvo éxito, publica un cero más (el gate exige un comando
neutral después de armar). Responde con `arm_result`.
**La sesión nunca arma el gate sola**: siempre hace falta Start.

### 4.4 NUC → Deck: `ready`
```json
{"v":2,"t":"ready","ros_distro":"jazzy","ros_domain_id":37,"topic":"/cmd_vel_nav","msg_type":"geometry_msgs/msg/Twist","gate_state":"BLOCKED","other_publishers":0}
```
`bridge.py` lo emite cuando ya creó el publicador. **La Deck no envía `cmd` antes de recibirlo**
y muestra en pantalla el topic, el estado del gate y si hay otros publicadores (§5, ROS-02).
Si `gate_state` es `null`, la base del robot no está corriendo.

### 4.5 NUC → Deck: `arm_result`
```json
{"v":2,"t":"arm_result","success":false,"message":"No se rearma: paro de emergencia activo o estado desconocido"}
```
`message` es el texto que devuelve el gate; la Deck lo muestra tal cual.

### 4.6 NUC → Deck: `state` (1 Hz)
```json
{"v":2,"t":"state","last_seq":42,"estop":false,"watchdog":false,"dropped":3,"gate_state":"ARMED","motion_enabled":true,"other_publishers":0}
```
`dropped` = comandos atrasados descartados (§6, punto 4). Sirve para diagnosticar el WiFi.

Desde v1.7, `ready` y `state` agregan `other_active` y `state` agrega la rutina y el brazo (ROS-02, ROS-16):
```json
{"…":"…","other_active":false,"rutina":{"ocupado":false,"paso":"LIBRE"},"cobot":{"homing":true,"en_trabajo":true,"ocupado":false,"paro_amr":false,"q":[0.0,-27.0,-2.1,0.0]}}
```
| Campo | Notas |
|---|---|
| `other_active` | `true` si en el último segundo llegó a `/cmd_vel_nav` un mensaje que no publicó el puente. Es lo que bloquea los sticks (ROS-02); `other_publishers` queda solo como dato |
| `rutina` | De `/rutina/estado`; `null` si no hay mensaje en 2 s (la rutina no corre) |
| `cobot` | De `/cobot/estado` (`q` en grados, `null` sin homing); `null` si no hay mensaje en 3 s |

Desde v1.4, `state` agrega la **batería** del AMR (de `battery_monitor` del equipo; `null` si no hay dato):
```json
{"…":"…","battery_v":24.83,"battery_pct":84,"battery_level":"OK"}
```
| Campo | Notas |
|---|---|
| `battery_v` | V, de `/tlaloc/battery` (`sensor_msgs/BatteryState.voltage`) |
| `battery_pct` | 0–100, aproximado (curva LiPo del equipo; en reposo) |
| `battery_level` | `OK` / `BAJA` (< 21.0 V) / `CRITICA` (< 19.8 V) / `SIN_DATO`, de `/tlaloc/battery_level` |

### 4.7 NUC → Deck: `odom` (≤ 10 Hz) — telemetría, desde v1.2
Velocidad **medida** del robot (EKF del equipo, `/odom`, en `base_link`):
```json
{"v":2,"t":"odom","vx":0.18,"vy":-0.01,"wz":0.05}
```
| Campo | Unidad | Notas |
|---|---|---|
| `vx`, `vy` | m/s | + adelante / + izquierda (REP-103), en `base_link` |
| `wz` | rad/s | + antihorario |

### 4.8 NUC → Deck: `scan` (≤ 5 Hz) — telemetría, desde v1.2
LiDAR (`/scan`) **reducido** y ya expresado en `base_link` (el puente aplica la TF `base_link → laser`,
hoy 0.185 m adelante y +90° de giro), para que la Deck no tenga que saber cómo va montado:
```json
{"v":2,"t":"scan","frame":"base_link","angle_min_deg":-180,"step_deg":1,"r_cm":[0,312,309,"…"],"max_m":12.0}
```
| Campo | Notas |
|---|---|
| `r_cm` | N enteros (**360** desde v1.3; 180 en v1.2): distancia (cm, desde el centro de `base_link`) del punto **más cercano** en cada sector de `step_deg`; `0` = sin lectura |
| `angle_min_deg`, `step_deg` | Sector *i* cubre `[angle_min_deg + i·step_deg, +step_deg)`; 0° = adelante, +90° = izquierda |

≈ 2 KB por mensaje (≈ 10 KB/s) con 360 sectores. La Deck debe usar `step_deg` (no suponer 2°). Una Deck con v1.0/1.1 descarta estos tipos sin efecto (ROS-05 del lado Deck).

### 4.9 NUC → Deck: `map` (una vez por sesión) — desde v1.4
Mapa guardado por el equipo (archivos `.yaml` + `.pgm` de `map_saver`, **solo lectura**), enviado tras `ready`:
```json
{"v":2,"t":"map","name":"celda_v1","width":241,"height":223,"resolution":0.05,"origin":[-2.235,-4.65,0.0],"cells":"<zlib+base64>","zones":{"INICIO":[0.0,0.12,1.2]}}
```
| Campo | Notas |
|---|---|
| `cells` | `width × height` bytes, fila 0 = **abajo** (convención de ROS), comprimidos con zlib y en base64: `0` libre, `100` ocupado, `255` desconocido (umbrales del `.yaml`) |
| `origin` | `[x, y, yaw]` de la celda (0, 0) en el marco `map`, como en el `.yaml` |
| `zones` | Zonas con coordenadas de `~/mapas/zonas.yaml` (`[x, y, yaw_deg]`); las que están en `null` no se envían |

Tamaño típico: el mapa de 241 × 223 (53 KB crudos) ocupa unos pocos KB comprimido. Sin mapa, no se envía.

### 4.10 NUC → Deck: `pose` (≤ 5 Hz) — desde v1.4
```json
{"v":2,"t":"pose","x":1.23,"y":-0.40,"yaw":0.52,"frame":"map"}
```
`frame` = `"map"` si existe la TF `map → base_link` (AMCL o SLAM corriendo). Si no, `"odom"` con la TF
`odom → base_link`: coincide con el mapa **solo si la base arrancó en la zona INICIO** (el origen del mapa)
y se va desviando con el tiempo. La Deck lo indica en pantalla.

### 4.11 NUC → Deck: `nav` (≤ 2 Hz) — desde v1.5
Meta en curso de **Nav2** (la mande quien la mande: Optix, RViz…), **solo lectura** ([ADR-0006](decisiones/0006-metas-nav2-desde-la-deck.md), parte A):
```json
{"v":2,"t":"nav","status":"EXECUTING","goal":[2.10,-0.80,1.57],"path":[[0.0,0.12],[0.6,0.1],"…"],"remaining_m":2.3,"eta_s":14}
```
| Campo | Origen / notas |
|---|---|
| `status` | Última meta de `navigate_to_pose` (`/navigate_to_pose/_action/status`): `ACCEPTED`, `EXECUTING`, `CANCELING`, `SUCCEEDED`, `CANCELED`, `ABORTED` o `null` si nunca hubo una |
| `goal` | `[x, y, yaw]` en `map`: último punto de la ruta del planificador (`/plan`); `null` sin ruta |
| `path` | Ruta de `/plan` reducida a ≤ 60 puntos `[x, y]` (m, marco `map`) |
| `remaining_m`, `eta_s` | *Feedback* de la acción (`distance_remaining`, `estimated_time_remaining`); `null` si no hay |

Se envía al cambiar algo y, mientras haya una meta activa, a 2 Hz. Si Nav2 no corre, no se envía.

Desde v1.6, `nav` agrega quién manda y si la Deck puede mandar ([ADR-0006](decisiones/0006-metas-nav2-desde-la-deck.md) parte B):
```json
{"…":"…","owner":"other","can_send":false,"blocked_reason":"Optix conectado","clients":["optix_bridge"]}
```
| Campo | Notas |
|---|---|
| `owner` | `"deck"` si la meta activa la mandó la Deck, `"other"` si otro cliente, `null` sin meta activa |
| `can_send` | `true` solo si Nav2 está disponible, **no hay otro cliente** conectado y **no hay meta ajena** activa |
| `blocked_reason` | Motivo cuando `can_send` es `false` (texto para mostrar) |
| `clients` | Nombres de los otros clientes de `navigate_to_pose` detectados |

### 4.12 Deck → NUC: `goal_check`, `goal_send`, `goal_cancel` — desde v1.6
```json
{"v":2,"t":"goal_check","id":3,"x":4.6,"y":2.2,"yaw":1.57}
{"v":2,"t":"goal_send","id":3,"x":4.6,"y":2.2,"yaw":1.57}
{"v":2,"t":"goal_cancel","id":3}
```
- `goal_check`: el puente pide la ruta a Nav2 con `compute_path_to_pose` **sin mover el robot**.
- `goal_send`: envía la meta con `navigate_to_pose`. Solo se acepta si `can_send` es `true` en ese momento.
- `goal_cancel`: cancela la meta **solo si la mandó la Deck**.
- `id`: entero elegido por la Deck para emparejar la respuesta.

### 4.13 NUC → Deck: `goal_check_result`, `goal_result` — desde v1.6
```json
{"v":2,"t":"goal_check_result","id":3,"ok":true,"reason":null,"path_m":5.2}
{"v":2,"t":"goal_result","id":3,"accepted":false,"reason":"Optix conectado"}
```

### 4.14 NUC → Deck: `stop_result` — desde v1.7
Respuesta a cada servicio llamado por un `estop` con `freeze_arm` (ROS-15):
```json
{"v":2,"t":"stop_result","target":"cobot","success":true,"message":"Detenido con ! (ejes sostenidos)"}
{"v":2,"t":"stop_result","target":"rutina","success":true,"message":"Rutina detenida (base desarmada, brazo congelado)"}
```
`target` es `cobot` o `rutina`. Si el servicio no existe (p. ej. `brazo_nxp` no corre),
`success` es `false` y `message` lo dice. La Deck lo muestra; no reintenta.

### 4.15 Deck → NUC: `camera` — desde v1.8
```json
{"v":2,"t":"camera","on":true,"fps":3,"max_w":320}
{"v":2,"t":"camera","on":false}
```
- La Deck lo envía con `on: true` mientras muestra la imagen: en las vistas General (miniatura, 2 fps) y
  Cobot (grande, 3 fps), ADR-0009.
- Envía `on: false` en la vista AMR y con `[ui] camera = false`. La app no apaga la pantalla por su cuenta
  (la duerme el sistema), así que no la suelta por inactividad.
- Un `camera` con `on: true` estando ya pedida solo actualiza `fps` y `max_w`.
  Al cerrarse la sesión se considera `on: false`.
- `fps`: de 1 a 5; si viene fuera de ese rango, el puente lo satura. Por defecto 3.
- `max_w`: ancho máximo en px; por defecto 320. Solo se aplica si el puente puede reescalar
  (`cv2` disponible).

### 4.16 NUC → Deck: `image` — desde v1.8
```json
{"v":2,"t":"image","seq":17,"w":320,"h":180,"fmt":"jpeg","age_ms":85,"data":"/9j/4AAQ…"}
```
| Campo | Notas |
|---|---|
| `seq` | Contador de cuadros enviados en la sesión. Si salta, hubo cuadros descartados |
| `w`, `h` | Tamaño del JPEG enviado |
| `fmt` | Siempre `jpeg` en esta versión |
| `age_ms` | Edad del cuadro en ms: desde su captura (`header.stamp`, reloj de la NUC) hasta que el puente lo pone en cola; `0` si no trae hora. La Deck suma lo que tarde en mostrarlo |
| `data` | JPEG en base64 (≤ 80 KB antes de codificar) |

`state` agrega `camera` (v1.8):
```json
{"…":"…","camera":{"available":true,"on":true,"topic":"/camera/image_transport/compressed","resized":true}}
```
- `available` indica si alguien publica el topic comprimido.
- `on` indica si la Deck pidió la cámara.
- Si no está disponible, la Deck muestra «Cámara del equipo apagada».

### 4.17 NUC → Deck: `cobot_joints` — desde v1.9
```json
{"v":2,"t":"cobot_joints","q":[0.0,-33.2,-16.9,-11.3],"pinza":"cerrada","age_ms":40}
```
| Campo | Notas |
|---|---|
| `q` | q1..q4 en **grados**, desde el homing (convención de `brazo_nxp` y `cinematica.py`), de `/cobot/joint_states` |
| `pinza` | Último valor de `pinza=` en `/cobot/estado`; `null` si no se sabe |
| `age_ms` | Edad del mensaje desde su `header.stamp` (reloj de la NUC); `0` si no trae hora |

Se envía a ≤ 5 Hz cuando algún ángulo cambia ≥ 0.2° y, si no cambia, una vez por segundo. Sin
`/cobot/joint_states` no se envía nada; la Deck muestra el gemelo en gris tras 2 s sin mensaje.

### 4.18 Control del cobot — desde v1.10 ([ADR-0005](decisiones/0005-modo-brazo-teaching.md) rev. 2)

**Marco y unidades.** `xyz` va en **mm**, en el marco 0 del brazo (origen en `cobot_base`, x al frente del
robot con q1 = 0, z hacia arriba), como el comando `xyz` de la NXP. q4 no se ordena: lo resuelve la NXP.

#### Deck → NUC
```json
{"v":2,"t":"cobot_mode","on":true}
{"v":2,"t":"cobot_hold"}
{"v":2,"t":"cobot_stop"}
{"v":2,"t":"cobot_move","id":12,"xyz":[690.0,-100.0,466.0],"confirmed":false}
{"v":2,"t":"cobot_action","id":13,"action":"pinza_abrir"}
```
| Mensaje | Notas |
|---|---|
| `cobot_mode` | Entrar (`on: true`) o salir del modo BRAZO. El puente responde `cobot_mode_result`. |
| `cobot_hold` | Cada 100 ms **mientras LB está presionado** en modo BRAZO. Es el deadman del brazo. |
| `cobot_stop` | Al soltar LB (flanco). Si hay un movimiento o acción propia en curso ⇒ `/cobot/detener`. |
| `cobot_move` | Ir a `xyz`. `confirmed` debe ser `true` si el destino está a más de 150 mm del TCP actual (la Deck lo pide confirmar). |
| `cobot_action` | `action` ∈ `pinza_abrir`, `pinza_cerrar`, `trabajo`, `rearmar`. |

#### NUC → Deck
```json
{"v":2,"t":"cobot_mode_result","on":true,"ok":true,"reason":null}
{"v":2,"t":"cobot_result","id":12,"stage":"done","ok":true,"reason":null,"lines":["[MOVE] OK"]}
```
| Campo | Notas |
|---|---|
| `cobot_mode_result.on` | Modo en que quedó el puente. También se envía sin pedirlo cuando el puente **sale solo** del modo BRAZO (`reason` dice por qué). |
| `cobot_result.stage` | `rejected` (no se mandó nada), `sent` (en curso), `done` (terminó; `ok` dice si la NXP lo logró), `stopped` (se detuvo con `/cobot/detener`: deadman, `cobot_stop`, sesión cerrada, salida del modo) o `timeout`. |
| `cobot_result.lines` | Últimas líneas de la NXP o mensaje del servicio (máx. 6). |

`state` agrega `cobot_ctl`:
```json
{"…":"…","cobot_ctl":{"mode":false,"busy":false,"cmd_channel":true,"blocked_reason":null}}
```
- `mode`: si el puente está en modo BRAZO.
- `busy`: si hay un movimiento o acción de la Deck en curso.
- `cmd_channel`: si `/cobot/cmd` tiene suscriptor (`brazo_nxp` con `permitir_cmd_texto`).
- `blocked_reason`: por qué no se puede entrar (o seguir) en modo BRAZO; `null` si se puede.

## 5. Requisitos sobre el lado NUC (`bridge.py`)

| ID | Requisito |
|---|---|
| ROS-01 | Watchdog: si no llega `cmd` en **≤ 300 ms** mientras el último `cmd` no fue cero, publicar velocidad cero. Debe ser menor que el `cmd_timeout_s` del gate (0.5 s) para que una caída del WiFi **detenga** el robot sin provocar FAULT. |
| ROS-02 | Convivencia (rev. v1.7): no hay multiplexor. El puente se suscribe a `/cmd_vel_nav` y descarta los mensajes que él mismo publicó (mismos valores, publicados hace < 1 s). Si en el **último segundo** llegó otro mensaje (Nav2, `rutina`, `ajuste_mesa`, `optix_bridge`, `teleop_tlaloc`…), o si la rutina está ocupada (ROS-16), **no publica** `cmd`; si estaba moviendo, publica un cero y para. Lo avisa con `other_active` en `ready`/`state`. Tener publicadores conectados pero callados **no** bloquea (`ajuste_mesa` y `rutina` siempre lo están); su número sigue en `other_publishers` como dato. Antes de la v1.7 bastaba con que existiera otro publicador. |
| ROS-03 | `estop.active == true` ⇒ publicar cero, llamar a `/tlaloc/disarm_motion` e ignorar `cmd` hasta un `arm`. Nunca publicar en `/tlaloc/estop` (es del firmware). |
| ROS-04 | EOF en stdin o error de lectura ⇒ publicar cero (varias veces, p. ej. 0.3 s) y salir. No desarma el gate: al reconectar hace falta Start de todos modos (`arm` es explícito). |
| ROS-05 | Descartar mensajes con `v` o `t` desconocidos, o JSON inválido, y registrarlos en stderr. |
| ROS-06 | Saturar `linear.x` y `linear.y` a ±0.35 m/s y `angular.z` a ±0.60 rad/s, y poner en cero los demás campos, aunque la Deck ya lo haga. Saturar, no rechazar: un valor fuera de rango que llegue al gate provoca FAULT. |
| ROS-07 | Solo dependencias que ya traiga ROS 2 Jazzy (`rclpy`, `geometry_msgs`, `std_msgs`, `std_srvs`) y la biblioteca estándar de Python. Nada de `pip install` ni `source` del workspace del equipo. |
| ROS-08 | Topic y servicios configurables por argumentos (`--topic`, `--arm-service`, `--disarm-service`, `--state-topic`) con los valores de §2 por defecto, sin modificar el script. |
| ROS-09 | No crear nodos con nombres que ya use el equipo (nombre del nodo: `deck_teleop_bridge`). |
| ROS-10 | **Una sola sesión a la vez.** Al arrancar, `bridge.py` busca otros procesos `bridge.py` de este proyecto del mismo usuario (p. ej. uno que quedó colgado tras un corte de WiFi), les manda SIGTERM (publican cero y salen, ROS-04) y, si en 2 s siguen vivos, SIGKILL. Solo toca procesos cuyo comando incluye `deck_teleop/bridge.py`; **nunca** procesos del equipo. Lo reporta en stderr. |
| ROS-11 | **Telemetría de solo lectura** (v1.2): se suscribe a `/odom` y `/scan` (QoS de sensores, *best effort*) y lee la TF `base_link → laser` una vez al arrancar (si no está, usa 0.185 m / +90° y lo avisa). Envía `odom` a ≤ 10 Hz y `scan` a ≤ 5 Hz; si no hay datos, no envía nada. No publica nada. Se desactiva con `--no-telemetry`. |
| ROS-12 | **Mapa, pose y batería de solo lectura** (v1.4): lee el mapa (`--map`, por defecto el `.yaml` más reciente de `~/mapas/`) y `~/mapas/zonas.yaml` **sin modificarlos**; se suscribe a `/tlaloc/battery` y `/tlaloc/battery_level`; consulta las TF `map → base_link` / `odom → base_link`. No publica nada. Se desactiva con `--no-telemetry`. |
| ROS-13 | **Meta de Nav2 de solo lectura** (v1.5): se suscribe a `/plan` y al estado y *feedback* de `navigate_to_pose`; no envía ni cancela metas. `nav2_msgs`/`action_msgs` son opcionales: si no están instalados, no hay `nav`. Se desactiva con `--no-telemetry`. |
| ROS-14 | **Metas desde la Deck sin interrumpir al equipo** (v1.6): `goal_check` usa `compute_path_to_pose` (no mueve el robot); `goal_send` usa `navigate_to_pose` **solo** si no hay otro cliente de esa acción conectado (nodos suscritos a `/navigate_to_pose/_action/status`, sin contar el puente, `bt_navigator` ni `waypoint_follower`) y no hay meta ajena activa; si no, responde `accepted: false` con el motivo. Solo cancela sus propias metas: con `goal_cancel`, con `estop.active` y al cerrarse la sesión (ROS-04). El `estop` sigue desarmando el gate aunque la meta sea ajena (seguridad). **Rev. v1.7:** el nodo `rutina` del equipo siempre es cliente de la acción, así que no bloquea por existir: bloquea si está **ocupada** (`/rutina/estado`), o si es cliente y no hay estado en 2 s (no se sabe qué hace). `optix_bridge` conectado bloquea siempre; cualquier otro cliente (RViz, otra computadora), también. |
| ROS-15 | **Paro que congela el brazo** (v1.7, [ADR-0007](decisiones/0007-paro-congela-brazo.md)): con `estop.active` y `freeze_arm: true`, además de ROS-03 llama a `/cobot/detener` (congela y **sostiene** los ejes; nunca los suelta) y, si la rutina está ocupada, a `/rutina/detener` (cancela su meta, desarma la base y congela el brazo). Responde `stop_result` por cada uno. Fuera del modo BRAZO (ROS-19), del brazo **solo** llama a `/cobot/detener`. **Nunca** llama a `inicializar` ni `homing`. Start en la Deck solo rearma la base. Ni el watchdog de la base ni el cierre de la sesión (ROS-01, ROS-04) tocan el brazo, salvo que haya un movimiento de la Deck en curso (ROS-19). |
| ROS-16 | **Rutina y brazo de solo lectura** (v1.7): se suscribe a `/rutina/estado` y `/cobot/estado` y los reporta en `state`. No llama a ningún otro servicio de la rutina ni del brazo. |
| ROS-17 | **Cámara bajo demanda, solo lectura** (v1.8; [ADR-0008](decisiones/0008-camara-del-brazo-en-la-deck.md)).<br>• **Nunca** abre `/dev/video*` ni lanza o detiene nodos de cámara.<br>• Se suscribe a `/camera/image_transport/compressed` (`--camera-topic`) **solo** entre `camera.on: true` y `on: false` o el fin de la sesión, y destruye la suscripción al terminar.<br>• Reenvía como máximo `fps` cuadros por segundo, siempre el más reciente. Si hay `cv2`, los reduce a `max_w`; si no, solo envía los JPEG de ≤ 80 KB.<br>• No se suscribe a `/camera/image_raw` salvo con `--camera-raw`, que es solo para pruebas.<br>• Toda la salida a stdout pasa por un hilo escritor con cola. Los cuadros ocupan un único lugar descartable y los demás mensajes nunca se descartan, para que un WiFi lento no bloquee el lazo principal (ROS-01, ROS-03). |
| ROS-18 | **Ángulos del cobot de solo lectura** (v1.9; [ADR-0009](decisiones/0009-vistas-tematicas-y-gemelo-del-cobot.md)): se suscribe a `/cobot/joint_states` y envía `cobot_joints` (§4.17) a ≤ 5 Hz. No calcula cinemática ni importa código del equipo: el gemelo se dibuja en la Deck. No llama a ningún servicio del brazo (ROS-15 sigue siendo lo único). Se desactiva con `--no-telemetry`. |
| ROS-19 | **Control seguro del cobot** (v1.10, [ADR-0005](decisiones/0005-modo-brazo-teaching.md) rev. 2).<br>• **Entrar en modo BRAZO** (`cobot_mode`) solo si: `/cobot/estado` reciente con `homing=True`, `paro_amr=False` y `ocupado=False`; rutina no ocupada; sin meta de Nav2 activa (propia o ajena) ni `optix_bridge` conectado; `/cobot/cmd` con suscriptor; base sin moverse (último `cmd` en cero). Al entrar publica cero en `/cmd_vel_nav` y llama a `/tlaloc/disarm_motion`. En modo BRAZO ignora `cmd` (no publica en `/cmd_vel_nav`).<br>• **Salir solo** si aparece cualquiera de esas condiciones (rutina ocupada, meta, Optix, paro del AMR): si hay algo propio en curso llama a `/cobot/detener`, sale del modo y envía `cobot_mode_result` con el motivo. **Nunca** llama a `/rutina/detener` ni cancela nada del equipo por esto.<br>• **Lista blanca:** a `/cobot/cmd` solo publica `xyz %.1f %.1f %.1f`, armado con tres números finitos del `cobot_move`; nunca reenvía texto de la Deck. Antes valida con la misma cinemática de la Deck (copia de `cobot.py`, solo matemática): alcanzable con la pinza horizontal, dentro de los límites `q`, sin tramos a < 5 cm del cuerpo o del LiDAR, y `confirmed` si está a > 150 mm del TCP actual. Servicios: solo `pinza_abrir`, `pinza_cerrar`, `trabajo` y `rearmar` (este, solo con `paro_amr=False` y la rutina libre).<br>• **Deadman:** `cobot_move` y `cobot_action` (salvo `rearmar`) se rechazan si no llegó `cobot_hold` en los últimos 300 ms. Con un movimiento o acción propia en curso, `cobot_stop`, 500 ms sin `cobot_hold`, `estop`, salir del modo o EOF ⇒ `/cobot/detener` (congela y sostiene; la NXP queda en paro hasta `rearmar`).<br>• **Una cosa a la vez:** rechaza un `cobot_move`/`cobot_action` si hay otro propio en curso o `/cobot/estado` dice `ocupado=True`. Toma de `/cobot/respuesta` solo la respuesta con el mismo texto y posterior al envío; sin respuesta en 90 s ⇒ `timeout` y `/cobot/detener`. `/cobot/estado` llega a 2 Hz, así que, durante 0.7 s después de terminar una orden propia, ignora su `ocupado=True` atrasado.<br>• **Nunca** publica `soltar`, `homing`, `perfil`, `gravedad`, `paralelo`, `velmin`, `wd`, `tele` ni otro texto; nunca publica en `/tlaloc/estop`; nunca lanza ni detiene nodos del equipo. |

## 6. Comportamiento temporal

1. La Deck abre la sesión y espera `ready` (timeout configurable, p. ej. 10 s).
2. Envía su estado de `estop`. Si quien opera pulsa Start, envía `arm` y espera `arm_result`.
3. Con el deadman presionado y el gate `ARMED`, la Deck envía `cmd` a `rate_hz` (20 Hz).
4. **Anti-atraso (TCP):** en cada ciclo `bridge.py` lee *todas* las líneas disponibles
   en stdin y aplica solo la de mayor `seq`; las demás cuentan en `dropped`.
5. Al soltar el deadman (o con el mando desconectado), la Deck envía ceros
   durante `stop_burst_s` (0.5 s) y **después deja de enviar** (ADR-0002). El gate ve
   un último comando en cero, así que su timeout solo detiene, no marca FAULT.
6. Cerrar la sesión (salir de la app, caída del WiFi, apagado de la Deck) ⇒ EOF en
   stdin ⇒ `bridge.py` publica cero y termina.

## 7. Acuerdos y pendientes
- [x] ~~Qué broker se usa y dónde corre.~~ Ya no aplica: la teleop no usa MQTT (ADR-0004). Mosquitto existe en la NUC, pero es el canal NUC ⇄ firmware.
- [x] ~~Prefijo real de topics MQTT.~~ Ya no aplica.
- [x] Formato: JSON por línea.
- [x] Autenticación/cifrado: los da SSH con llave (§1.3).
- [x] Límites físicos: los fija el gate del equipo (0.40 m/s, 0.70 rad/s); límites de teleop en ADR-0003.
- [x] Versión de ROS 2 (`jazzy`), `ROS_DOMAIN_ID` (`37`), `twist_mux` (no existe), topic (`/cmd_vel_nav`) y tipo (`Twist`) — [relevamiento](nuc-relevamiento.md).
- [x] Convivencia con Nav2: sin mux; `bridge.py` no publica mientras otro nodo esté publicando en `/cmd_vel_nav` o la rutina esté ocupada (ROS-02 rev. v1.7; antes bastaba con que hubiera otro publicador).
- [ ] Avisar al equipo (v1.7) que el paro B de la Deck llama a `/cobot/detener` y, con la rutina ocupada, a `/rutina/detener` (ADR-0007).
- [x] **Acuerdo del equipo para la v1.10** (lo confirmó el usuario el 2026-12-02): la Deck puede mover el brazo, con `xyz` en `/cobot/cmd` (lista blanca) y llamando `pinza_*`, `trabajo` y `rearmar`; el equipo ya lanza `brazo_nxp` con `permitir_cmd_texto:=true`. **No se mueve todavía:** el equipo sigue con sus pruebas de recoger piezas, y la primera prueba en vivo se hará cuando el usuario lo diga.
- [x] El equipo **confirmó** (2026-11-27) que la teleop entra por `/cmd_vel_nav` y usa `/tlaloc/arm_motion` y `/tlaloc/disarm_motion`.
- [x] Red de uso: **WiFi del Tec** (`nuc-tec`).
- [x] ~~Tailscale como respaldo~~ → **descartado** (la NUC está en otra tailnet). Solo red Tec.
- [x] Llave de la Deck generada y agregada a `authorized_keys` (§1.3).
Pendientes que **no bloquean** la v1.0 (se resuelven en las Fases 1–4 sin cambiar el contrato):

- [ ] Latencia (RNF-01): medición preliminar por la red Tec en [pruebas/2026-11-27-latencia-ssh.md](pruebas/2026-11-27-latencia-ssh.md) (p50 7 ms, p99 106 ms, 1 pico > 300 ms en 60 s). Falta repetirla con el robot en movimiento.
- [x] Telemetría en la Deck (RF-10), v1.2: velocidad medida (`odom`) y LiDAR (`scan`). Batería: pendiente.
- [x] Archivo renombrado a `interfaz-teleop.md` (v1.0).

## Historial
| Versión | Fecha | Cambio |
|---|---|---|
| 0.1 | 2026-11-20 | Borrador inicial (MQTT) |
| 0.2 | 2026-11-27 | Transporte cambia de MQTT a SSH stdin/stdout (ADR-0004). Esquema `v` = 2 con campo `t` y mensajes `ready`/`state`. Hosts de la NUC, comando de sesión, anti-atraso por TCP, ROS-02/04 reescritos, ROS-07/08 nuevos. Regla de no interferencia (§1.3). Uso previsto: entrenamiento y mapeo. |
| 0.3 | 2026-11-27 | Adaptado a la NUC real ([relevamiento](nuc-relevamiento.md)): Jazzy, `ROS_DOMAIN_ID` 37, publicar `Twist` en `/cmd_vel_nav` a través de `motion_safety_gate`; `linear.y` (mecanum); mensajes `arm`/`arm_result`; e-stop vía `/tlaloc/disarm_motion`; límites ≤ 0.35 m/s y 0.60 rad/s; ROS-01/02/03/04/06/07/08 ajustados y ROS-09 nuevo. Sin cambio de `v`: la v2 no se ha implementado. |
| 0.4 | 2026-11-27 | Red de uso: WiFi del Tec (`nuc-tec`). Llave dedicada de la Deck (`id_ed25519_nuc`) agregada a `authorized_keys`, con respaldo. Alias SSH de la Deck. Tailscale descartado para la teleop (otra tailnet). Medición preliminar de latencia. |
| 1.0 | 2026-11-27 | **Aprobado.** El equipo confirmó el uso de `/cmd_vel_nav` y de los servicios de arme/desarme del gate. Archivo renombrado a `interfaz-teleop.md`. Sin cambios en los mensajes respecto a la v0.4. |
| 1.1 | 2026-11-27 | ROS-10: al arrancar, el puente cierra cualquier puente anterior de este proyecto (sesión colgada tras un corte de WiFi), para que no bloquee a la sesión nueva por ROS-02. Sin cambios en los mensajes. |
| 1.2 | 2026-11-27 | Telemetría NUC → Deck: `odom` (velocidad medida, §4.7) y `scan` (LiDAR reducido a 180 sectores en `base_link`, §4.8); ROS-11. Compatible: no cambia `v` ni los mensajes existentes. |
| 1.3 | 2026-11-27 | `scan` pasa de 180 sectores de 2° a **360 de 1°** (con 2° las paredes lejanas llegaban rotas). Compatible: el tamaño sale de `step_deg`. |
| 1.4 | 2026-11-28 | Mapa (`map`, §4.9), pose en el mapa (`pose`, §4.10) y batería en `state` (§4.6); ROS-12. Compatible: tipos y campos nuevos. |
| 1.5 | 2026-11-28 | Mensaje `nav` (§4.11): meta, ruta, estado, distancia y tiempo restantes de Nav2, solo lectura; ROS-13. Envío de metas: propuesta en ADR-0006 parte B (aún no en el ICD). |
| 1.6 | 2026-11-28 | Enviar metas desde la Deck (§4.12–4.13, ROS-14): verificar ruta, enviar y cancelar las propias; `nav` agrega `owner`, `can_send`, `blocked_reason` y `clients`. **La Deck nunca interrumpe a otro cliente** (Optix, RViz…); el paro sigue desarmando el gate. |
| 1.7 | 2026-12-01 | Ajuste a los nodos nuevos del equipo (`ajuste_mesa`, `rutina`, `brazo_nxp`; [relevamiento](nuc-relevamiento.md#cambios-del-equipo-al-2026-12-01)). **ROS-02 por actividad**: solo bloquea si otro nodo publica en el último segundo o la rutina está ocupada (`other_active`). **ROS-14**: la rutina inactiva ya no bloquea las metas. **ROS-15**: `estop` con `freeze_arm` congela el brazo (`/cobot/detener`) y detiene la rutina si está ocupada; mensaje `stop_result` (§4.14) ([ADR-0007](decisiones/0007-paro-congela-brazo.md)). **ROS-16**: `state` agrega `rutina` y `cobot` (solo lectura). Compatible: campos y tipos nuevos. |
| 1.8 | 2026-12-01 | Aprobado por el usuario. Cámara del brazo en la Deck bajo demanda: mensajes `camera` (§4.15) e `image` (§4.16), `state.camera` y ROS-17 ([ADR-0008](decisiones/0008-camara-del-brazo-en-la-deck.md)). Compatible: tipos y campos nuevos. |
| 1.9 | 2026-12-01 | Aprobado por el usuario. Gemelo del cobot en la Deck: mensaje `cobot_joints` (§4.17) y ROS-18 ([ADR-0009](decisiones/0009-vistas-tematicas-y-gemelo-del-cobot.md)). La cámara se pide en las vistas General y Cobot. Compatible: tipo nuevo. |
| 1.10 | 2026-12-02 | Aprobado por el usuario; el equipo dio su acuerdo el mismo día. Control seguro del cobot: `cobot_mode`, `cobot_hold`, `cobot_stop`, `cobot_move`, `cobot_action`, `cobot_mode_result`, `cobot_result` y `state.cobot_ctl` (§4.18); ROS-19 con lista blanca, deadman del brazo y modo BRAZO; ROS-15 ajustado ([ADR-0005](decisiones/0005-modo-brazo-teaching.md) rev. 2). Compatible: tipos y campos nuevos. |
