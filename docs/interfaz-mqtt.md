# ICD — Interfaz MQTT Steam Deck ⇄ NUC (ROS 2)

| Campo | Valor |
|---|---|
| Versión del documento | 0.1 (BORRADOR — pendiente de acordar con el equipo ROS 2) |
| Versión de esquema (`v`) | 1 |
| Emisor | Steam Deck (`deck-teleop`) |
| Receptor | Puente MQTT→ROS 2 en la NUC (lo desarrolla este mismo equipo, RF-11) |

> Este documento es el **contrato** entre ambos lados. Cualquier cambio en
> topics o payloads se hace primero aquí, se incrementa la versión y después
> se implementa. Cambios incompatibles ⇒ incrementar `v`.

## 1. Broker

- Protocolo MQTT 3.1.1 / 5 (cliente paho-mqtt 2.x).
- Host/puerto configurables (`config/*.toml`, sección `[mqtt]`). Por defecto `1883`.
- Credenciales: usuario en el TOML, contraseña **solo** por variable de entorno
  (`DECK_TELEOP_MQTT_PASSWORD`), nunca en el repositorio.

## 2. Topics

El prefijo es configurable (`mqtt.topic_prefix`, por defecto `amr`).

| Topic | Dirección | QoS | Retain | Frecuencia | Descripción |
|---|---|---|---|---|---|
| `{prefix}/teleop/cmd_vel` | Deck → NUC | 0 | no | `rate_hz` (20 Hz) mientras el deadman está presionado | Comando de velocidad |
| `{prefix}/teleop/estop` | Deck → NUC | 1 | sí | Al cambiar de estado | Paro de emergencia de la teleoperación |
| `{prefix}/teleop/status` | Deck → NUC | 1 | sí | Al conectar / LWT | Presencia del teleoperador |

### Por qué estos QoS
- `cmd_vel` usa QoS 0: un comando de velocidad viejo es peor que uno perdido;
  el siguiente llega en 50 ms. Tampoco se encolan comandos estando desconectado.
- `estop` y `status` usan QoS 1 + retain: el receptor debe conocer el último
  estado aunque se conecte después.

## 3. Payloads (JSON, UTF-8)

Campos comunes:
- `v` (int): versión de esquema.
- `stamp` (float): tiempo UNIX en segundos (reloj de la Deck). **Informativo**;
  no usar para validar frescura sin sincronizar relojes (NTP/chrony).

### 3.1 `cmd_vel`
Estructura espejo de `geometry_msgs/msg/Twist` para que el puente sea directo.

```json
{"v":1,"seq":42,"stamp":1763680000.123,
 "linear":{"x":0.25,"y":0.0,"z":0.0},
 "angular":{"x":0.0,"y":0.0,"z":-0.4}}
```

| Campo | Unidad | Rango | Notas |
|---|---|---|---|
| `seq` | — | entero creciente | Detectar pérdidas/reordenamientos |
| `linear.x` | m/s | ±`max_linear` | + = adelante (REP-103) |
| `angular.z` | rad/s | ±`max_angular` | + = giro antihorario (izquierda) |

### 3.2 `estop`
```json
{"v":1,"stamp":1763680000.123,"active":true}
```

### 3.3 `status`
```json
{"v":1,"stamp":1763680000.123,"state":"online"}
```
LWT (lo publica el broker si la Deck se cae sin despedirse): `{"v":1,"state":"offline"}`.

## 4. Comportamiento temporal

1. Con el deadman presionado se publica `cmd_vel` a `rate_hz`.
2. Al soltar el deadman (o con e-stop o el mando desconectado) se publican ceros
   durante `stop_burst_s` (0.5 s) y **después la Deck deja de publicar**, para
   no bloquear la navegación autónoma.

## 5. Requisitos sobre el lado ROS 2 (NUC)

| ID | Requisito |
|---|---|
| ROS-01 | Watchdog: si no llega `cmd_vel` en **≤ 300 ms** mientras la teleop está activa, publicar velocidad cero. |
| ROS-02 | Prioridad: el comando de teleop debe pasar por un multiplexor (p. ej. `twist_mux`) con prioridad mayor que Nav2. |
| ROS-03 | `estop.active == true` ⇒ detener el robot y bloquear la entrada de teleop hasta recibir `false`. |
| ROS-04 | `status == offline` mientras la teleop estaba activa ⇒ detener el robot. |
| ROS-05 | Rechazar mensajes con `v` desconocido y registrarlos en el log. |
| ROS-06 | Saturar las velocidades a los límites físicos del AMR (lineal ≤ 1 m/s nominal) aunque la Deck ya los limite. |

## 6. Pendientes por acordar
- [ ] **Consultar con el equipo** qué broker se usa, dónde corre y si la NUC ya tiene topics/formato propios. Si ya existen, este ICD se adapta a ellos.
- [ ] Prefijo real de topics que usa la NUC.
- [ ] ¿JSON o otro formato (CBOR/protobuf)? JSON se recomienda en la fase inicial.
- [x] Límites físicos del AMR: 1 m/s nominal; límites de teleop en ADR-0003.
- [ ] Autenticación/TLS del broker.
- [ ] ¿La NUC publica telemetría hacia la Deck (batería, estado)? → topics `{prefix}/robot/...`.

## Historial
| Versión | Fecha | Cambio |
|---|---|---|
| 0.1 | 2026-11-20 | Borrador inicial |
