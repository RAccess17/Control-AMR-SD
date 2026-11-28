# Relevamiento de la NUC (solo lectura)

- Fecha: 2026-11-27
- Acceso: laptop → Deck (Tailscale) → `ciberfisicos1@10.43.94.69`
- Método: solo lectura (`cat`, `grep`, `ls`, `ps`, `systemctl list-units`). No se ejecutó,
  modificó ni reinició nada del equipo. Ningún nodo de ROS estaba corriendo en ese momento.

> Este documento describe lo que **ya existe** y es del equipo. Si algo de aquí cambia,
> hay que revisar el [ICD](interfaz-mqtt.md) antes de usar la teleop.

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

## MQTT (Mosquitto)
- `listener 1883 192.168.50.122` y `listener 8883` (TLS 1.2), ambos con usuario/contraseña y ACL, sin anónimos.
- Es el canal **NUC ⇄ firmware** (`tlaloc/cmd_vel`, `tlaloc/status`, IMU, encoders) y con FactoryTalk Optix.
- La teleop **no** lo usa: publicar ahí se saltaría el gate y requeriría tocar `passwd`/`acl` (ADR-0004).
