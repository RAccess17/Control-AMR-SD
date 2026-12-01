# Relevamiento de la NUC (solo lectura)

- Fecha: 2026-11-27
- Acceso: laptop → Deck (Tailscale) → `ciberfisicos1@10.43.94.69`
- Método: solo lectura (`cat`, `grep`, `ls`, `ps`, `systemctl list-units`). No se ejecutó,
  modificó ni reinició nada del equipo. Ningún nodo de ROS estaba corriendo en ese momento.

> Este documento describe lo que **ya existe** y es del equipo. Si algo de aquí cambia,
> hay que revisar el [ICD](interfaz-teleop.md) antes de usar la teleop.

## Sistema
| Dato | Valor |
|---|---|
| SO | Ubuntu 24.04.5 LTS |
| ROS 2 | **Jazzy** (`/opt/ros/jazzy`) |
| `ROS_DOMAIN_ID` | **37** (en `~/.bashrc`, después de la guarda de shell interactiva ⇒ no aplica en `ssh host 'comando'`) |
| Interfaces | `eno1` 192.168.50.122/24 (router del robot), `wlp58s0` 10.43.94.69/21 (WiFi del Tec), `tailscale0` 100.89.36.8 |
| Servicios relevantes | `mosquitto`, `docker`, `tailscaled` |
| `twist_mux` | **No instalado** |
| `authorized_keys` | `raccess-laptop`, `adria@DESKTOP-L36N18H` (×2). Se agregó `deck-teleop@steamdeck` el 2026-11-27 (ICD §1.3). |

## Robot
- Nombre: **Tlaloc**, base **mecanum** (omnidireccional: `linear.x`, `linear.y`, `angular.z`).
- MCU: S32K344, recibe velocidad por MQTT y tiene su propio watchdog.
- Workspace del equipo: `~/tlaloc_ws` (paquetes `tlaloc_bringup`, `tlaloc_cobot`,
  `tlaloc_mqtt_bridge`, `tlaloc_navegacion`, `tlaloc_odometry`). No es un repositorio git.

## Cadena de velocidad

```
teleop_tlaloc / optix_bridge ───────────┐
Nav2 ─► /nav2/cmd_vel_raw ─► velocity_smoother ─┤
                                                ▼
                                          /cmd_vel_nav   (geometry_msgs/Twist)
                                                ▼
              motion_safety_gate (arme, paro, localización, timeouts, límites)
                                                ▼
          /tlaloc/cmd_vel_safe ─► cmd_vel_bridge ─► MQTT tlaloc/cmd_vel ─► S32K344
```

Nada llega a los motores sin pasar por el gate. **No hay multiplexor**: todo lo que
publique en `/cmd_vel_nav` compite. Por eso la teleop del equipo se usa con
`mapeo.launch.py` (slam_toolbox, sin Nav2).

## `motion_safety_gate` (tlaloc_odometry)
| Aspecto | Comportamiento |
|---|---|
| Arranque | `BLOCKED`. Estados: `BLOCKED`, `ARMED`, `FAULT`. |
| Armar | Servicio `/tlaloc/arm_motion` (`std_srvs/Trigger`). Exige paro liberado y reciente, y localización válida. |
| Desarmar | Servicio `/tlaloc/disarm_motion` (`std_srvs/Trigger`) → `BLOCKED`, salida a cero. |
| Tras armar | Ignora comandos hasta recibir uno **neutral** (cero). |
| Límites | `max_linear_mps` 0.40 (aplica a x **y** a y), `max_angular_radps` 0.70. Fuera de límites o no planar con `ARMED` ⇒ **FAULT**. |
| Timeout de comando | 0.50 s (en `motion.launch.py`). Se pierde un comando **en movimiento** ⇒ **FAULT**; si el último fue cero, solo se detiene. |
| Paro | Se suscribe a `/tlaloc/estop` (Bool, lo publica `status_bridge` desde el firmware a 1 Hz; timeout 3 s). |
| Localización | `/tlaloc/localization_valid` (Bool), timeout 1.0 s en el launch. |
| Salidas | `/tlaloc/motion_state` (String), `/tlaloc/motion_enabled` (Bool), `/tlaloc/cmd_vel_safe` a 20 Hz. |
| FAULT | Requiere rearme manual con `/tlaloc/arm_motion`. |

## `teleop_tlaloc` (tlaloc_navegacion) — referencia
- Publica `Twist` en `/cmd_vel_nav` a 10 Hz siempre.
- Máximos: 0.20 m/s (x e y), 0.50 rad/s. Al arrancar y con `r` llama a `/tlaloc/arm_motion`.
- Uso documentado: `ros2 launch tlaloc_navegacion mapeo.launch.py` + `ros2 run tlaloc_navegacion teleop_tlaloc`.

## Nav2 (`nav2_tlaloc.yaml`, velocity_smoother) — referencia
`max_velocity [0.20, 0.15, 0.50]`, `min_velocity [-0.15, -0.15, -0.50]`,
`max_accel [0.5, 0.5, 1.0]`, `max_decel [-0.5, -0.5, -1.0]`.

## LiDAR y odometría (revisado el 2026-11-27)
- `/scan` (`sensor_msgs/LaserScan`, RPLidar A1, frame `laser`): 720 lecturas cada 0.5° (−179°…180°),
  0.15–12 m, ≈ 6 Hz. TF `base_link → laser`: (0.185, 0, 0.315) m, **yaw +90°**.
- `/odom` (EKF, `odom → base_link`) ≈ 15 Hz. **El desplazamiento (`vx`, `vy`) sale de los encoders** y el
  giro (`wz`) también de la IMU. Prueba del 2026-11-27 **con las ruedas en el aire**: al empujar el robot
  las ruedas no tocan el piso, así que `vx = vy = 0` exactos y solo cambia `wz` (90 s de empujones,
  `/tlaloc/wheel/odom_raw` < 0.01 m/s). Es lo esperado. Con los motores girando, los encoders sí miden.

## MQTT (Mosquitto)
- `listener 1883 192.168.50.122` y `listener 8883` (TLS 1.2), ambos con usuario/contraseña y ACL, sin anónimos.
- Es el canal **NUC ⇄ firmware** (`tlaloc/cmd_vel`, `tlaloc/status`, IMU, encoders) y con FactoryTalk Optix.
- La teleop **no** lo usa: publicar ahí se saltaría el gate y requeriría tocar `passwd`/`acl` (ADR-0004).

## Brazo: `tlaloc_cobot` (revisado el 2026-11-27, solo lectura)
Descripción del paquete: *"Puente NUC – S32K312 del cobot de 4 GDL (cinemática CLIK + UART)"*.
No lo lanza ningún launch file: se corre a mano (`ros2 run tlaloc_cobot cobot_bridge`).

| Aspecto | Valor |
|---|---|
| Cinemática | 4 GDL: `q1` giro de la base, `q2` hombro, `q3` codo, `q4` muñeca (cabeceo de la pinza). DH estándar corregida con el CAD (`cinematica.py`, traducción de `Cobot_4GDL_CLIK_Gemelo.m`). |
| Eslabones | `a = [0, 0.418, 0.380, 0.220]` m, `d1 = 0.180` m ⇒ alcance ≈ 1.0 m desde el hombro |
| Límites articulares | `q1` ±90° (solo la mitad delantera), `q2` −180…0°, `q3` −315…0°, `q4` ±175° |
| Espacio de tarea | `x = [x, y, z, φ]` en el marco 0 (eje de `q1`, cara superior del pedestal; piso en z = −0.074 m). φ = cabeceo de la pinza (0 = horizontal). Modo "muñeca paralela al piso" por defecto. |
| Controlador | CLIK, `T` = 20 ms, `v_max` 0.15 m/s, `qd_max` 0.5 rad/s; revisión de choques con piso, base y hombro (`zona_prohibida`). |
| Hardware | S32K312 por UART (115200), motores por CAN, reducción 48:1; pinza por servo (1000/1900 µs). |
| Ejecución | Punto a punto: calcula y revisa **toda** la secuencia, la convierte a comandos `multi` (ángulos) y los manda uno por uno, con un perfil de **5 °/s y 10 °/s²**. No hay control continuo ni *streaming*. |
| Seguridad | `enviar_movimientos = False` por defecto (simulación); sin `tomar_cero` no se mueve; `/tlaloc/estop` ⇒ `!` + PARO (detiene y sostiene); *watchdog* del firmware (byte cada 200 ms). |
| Servicios (`std_srvs/Trigger`) | `/cobot/tomar_cero`, `ir_a_trabajo`, `ir_a_lista`, `secuencia_demo`, `ir_a_reposo`, `regresar`, `detener`, `rearmar` |
| Tópicos | `/cobot/joint_states` (medido), `/cobot/q_plan` (plan de la NUC) |

**Consecuencias para la teleop:**
- Hoy **no existe** una interfaz para mandar el brazo a un punto arbitrario: solo poses fijas y la demo.
- El puerto serie lo abre `cobot_bridge`; otro proceso no puede mandar comandos al S32K312 en paralelo.
  Ir a un punto arbitrario requeriría que **el equipo** agregue un servicio a `cobot_bridge`
  (no se modifica su código desde este proyecto).
- Con 5 °/s, el brazo sirve para "definir un punto y luego ir", no para moverlo en vivo con el mando.

## Batería (actualizado el 2026-11-29)
`battery_monitor` (del equipo) toma el voltaje de `/tlaloc/status` (campos `batt_ok` y `batt_mV`, firmware v23)
y publica `/tlaloc/battery` y `/tlaloc/battery_level`. El 2026-11-27 leía 24.98 V; el 2026-11-29 el MCU
manda `batt_ok: false`, `batt_mV: 0` con el robot en pila. Ver [hallazgo H-01](hallazgos-para-el-equipo.md#h-01--el-mcu-reporta-la-batería-como-inválida).

## Cambios del equipo al 2026-12-01 (revisado en solo lectura)
Nada corría al momento de revisar; se leyeron código, launch files y configuración.

| Componente | Qué es | Interfaces relevantes para la Deck |
|---|---|---|
| `brazo_nxp` (`tlaloc_navegacion`) | Puente al cobot por USB (`/dev/ttyACM0`, 460800). El firmware nuevo de la NXP hace cinemática, choques, homing (Hall) y pinza. Sustituye a `cobot_bridge`. | Servicios `Trigger`: `/cobot/inicializar`, `homing`, `trabajo`, `pinza_abrir`, `pinza_cerrar`, `detener` (congela y **sostiene**), `rearmar`. Topics: `/cobot/joint_states` (q1..q4, rad), `/cobot/en_trabajo` (Bool), `/cobot/estado` (String), `/cobot/cmd` (texto libre, solo con `permitir_cmd_texto`), `/cobot/respuesta` (JSON). Escucha `/tlaloc/estop`. |
| `rutina` (en `navegacion.launch.py`) | Ciclo de la celda: Nav2 a RECOGER → ajuste a la mesa → 2 fotos (triangulación) → agarre → UR3 → dejar → INICIO. Mientras el brazo se mueve, la base queda desarmada. | Servicios `/rutina/ciclo`, `detener` (cancela Nav2, desarma y congela el brazo), `ir_recoger`, `recoger`, `ir_ur3`, `dejar`, `ir_inicio`, `fotos`, calibraciones. Topic `/rutina/estado` (JSON, 2 Hz). **Publica en `/cmd_vel_nav`** y es **cliente de `navigate_to_pose`**. |
| `ajuste_mesa` (en `robot.launch.py`) | Acercamiento fino a la mesa con el LiDAR (ve el frente como línea). | Servicios `/tlaloc/ajuste_mesa/medir` (no mueve), `ajustar`, `ajustar_recoger`, `ajustar_ur3`, `retroceder`. **Publica en `/cmd_vel_nav`** (siempre tiene el publicador creado). |
| `filtro_cuerpo` (en `robot.launch.py`) | Quita del LiDAR los puntos sobre el robot (brazo, cables): `rplidar` → `/scan_crudo` → `/scan`. | `/scan` ya llega **sin el cuerpo**. |
| `union_joint_states` | Une ruedas (`/tlaloc/joint_states`) y brazo (`/cobot/joint_states`) en `/joint_states` para `robot_state_publisher`/RViz. | El URDF ahora incluye el brazo. |
| Cámara | Logitech **Brio 100** en `/dev/video0` (YUYV 640×480 a 30 fps). Driver `v4l2_camera` → `/camera/image_raw`; `compressed_image_transport` instalado. | `hw_triangulation` (`~/hw03_ws`): servicios `/triangulation/capture`, `capture_background(_2)`, `debug_snapshot(_2)`, `reset`; topics `/triangulation/result_json` y un `PointStamped`. |
| `optix_bridge` | Con `usar_rutina:=true` (por defecto desde el 30-nov), INICIAR corre `/rutina/ciclo`; DETENER llama `/rutina/detener`. | — |
| Zonas (`~/mapas/zonas.yaml`) | INICIO (0, 0.12), **RECOGER** (1.418, −0.026, −97.35°), **UR3** (7.236, 4.631, 83.05°); CARGA sin coordenadas. | La Deck ya las dibuja (solo lee el archivo). |
