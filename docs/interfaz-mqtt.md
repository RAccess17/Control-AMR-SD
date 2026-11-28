# ICD — Interfaz de teleoperación Steam Deck ⇄ NUC (ROS 2)

| Campo | Valor |
|---|---|
| Versión del documento | 0.2 (BORRADOR — transporte SSH; pendiente revisar con el equipo y probar con la NUC encendida) |
| Versión de esquema (`v`) | 2 |
| Emisor | Steam Deck (`deck-teleop`) |
| Receptor | `bridge.py` en la NUC, lanzado por la propia sesión SSH (RF-11) |
| Transporte | SSH (stdin/stdout), ver [ADR-0004](decisiones/0004-transporte-ssh.md). El archivo conserva el nombre `interfaz-mqtt.md` para no romper enlaces. |

> Este documento es el **contrato** entre ambos lados. Cualquier cambio en el
> canal o en los mensajes se hace primero aquí, se incrementa la versión y después
> se implementa. Cambios incompatibles ⇒ incrementar `v`.

> **Uso previsto:** entrenamiento y mapeo. El modo normal del AMR es el autónomo;
> la teleop no debe ser necesaria para operarlo ni dejar cambios en la NUC.

## 1. Conexión

### 1.1 Hosts
| Equipo | Dirección | Usuario | Red |
|---|---|---|---|
| NUC (robot) | `10.43.94.69` | `ciberfisicos1` | WiFi del Tec |
| NUC (robot) | `192.168.50.122` | `ciberfisicos1` | Router del robot |
| Steam Deck | `steamdeck` (Tailscale) / DHCP en el WiFi del Tec | `deck` | — |

- **Ruta de operación:** Deck → NUC por SSH directo. Ambos tienen que estar en la misma red (pendiente §6).
- **Ruta de desarrollo/administración:** laptop → Deck (Tailscale) → NUC, con `ssh -J`.
- En la Deck, `~/.ssh/config` define los alias `nuc` y `nuc-tec` (igual que en la laptop), así la IP no queda en el código.

### 1.2 Comando de sesión
La Deck lanza (valores configurables en `config/*.toml`, sección `[ssh]`):

```bash
ssh -T -o BatchMode=yes -o ConnectTimeout=5 \
    -o ServerAliveInterval=1 -o ServerAliveCountMax=3 \
    nuc 'bash -lc "source /opt/ros/{ros_distro}/setup.bash && exec python3 -u ~/deck_teleop/bridge.py --topic {topic}"'
```

`{ros_distro}` y `{topic}` salen del TOML (`ssh.ros_distro`, `ssh.topic`); no se usa
`$ROS_DISTRO` porque esa variable no existe hasta hacer el `source`.

- `-T`: sin TTY, para que stdin/stdout sean un canal limpio de bytes.
- `BatchMode=yes`: solo llave, nunca pide contraseña (si falla, la Deck lo reporta y no se queda colgada).
- `ServerAlive*`: detecta en ≈ 3 s una conexión muerta que TCP todavía no reporta.
- `python3 -u`: sin búfer en stdout.

### 1.3 Autenticación y huella en la NUC
- Llave ed25519 de la Deck agregada a `~/.ssh/authorized_keys` de `ciberfisicos1`. Opcional:
  restringirla con `command=` y `restrict` para que solo pueda lanzar el puente.
- **Regla de no interferencia en la NUC:** se permiten cambios en la NUC, siempre que
  **no afecten en nada** el trabajo del equipo. En la práctica:
  - Todo lo de este proyecto vive en `~/deck_teleop/` (o en un `venv` propio dentro de esa carpeta).
  - **No** se modifican archivos, workspaces, launch files, parámetros ni servicios del equipo,
    ni el `~/.bashrc` ni variables de entorno globales (`ROS_DOMAIN_ID`, `RMW_*`…).
  - **No** se instalan ni actualizan paquetes del sistema (`apt`) ni de ROS que el equipo use.
  - **No** se reinician ni detienen nodos o servicios del equipo; detener Nav2 lo decide el equipo.
  - Antes de cualquier cambio se revisa qué existe (solo lectura) y se documenta en el ICD
    qué se agregó y cómo quitarlo. Borrar `~/deck_teleop/` y la línea de `authorized_keys`
    debe dejar la NUC exactamente como estaba.
- Ninguna contraseña ni llave privada en el repositorio.

## 2. Canal

| Flujo | Dirección | Formato | Uso |
|---|---|---|---|
| stdin de `bridge.py` | Deck → NUC | JSON por línea (`\n`), UTF-8 | Comandos |
| stdout de `bridge.py` | NUC → Deck | JSON por línea | Estado del puente |
| stderr de `bridge.py` | NUC → Deck | Texto libre | Log (la Deck lo muestra/guarda, no lo interpreta) |

Cada mensaje lleva un campo `t` (tipo). Un mensaje con `t` o `v` desconocidos se descarta y se registra (ROS-05).

## 3. Mensajes (JSON, UTF-8, una línea cada uno)

Campos comunes:
- `v` (int): versión de esquema (`2`).
- `t` (str): tipo de mensaje.
- `stamp` (float): tiempo UNIX en segundos del emisor. **Informativo**; no se usa
  para validar frescura (los relojes no están sincronizados).

### 3.1 Deck → NUC: `cmd`
Estructura espejo de `geometry_msgs/msg/Twist`.

```json
{"v":2,"t":"cmd","seq":42,"stamp":1763680000.123,"linear":{"x":0.25,"y":0.0,"z":0.0},"angular":{"x":0.0,"y":0.0,"z":-0.4}}
```

| Campo | Unidad | Rango | Notas |
|---|---|---|---|
| `seq` | — | entero creciente por sesión | Detectar pérdidas/atrasos; empieza en 0 en cada sesión |
| `linear.x` | m/s | ±`max_linear` | + = adelante (REP-103) |
| `angular.z` | rad/s | ±`max_angular` | + = giro antihorario (izquierda) |

### 3.2 Deck → NUC: `estop`
```json
{"v":2,"t":"estop","stamp":1763680000.123,"active":true}
```
Se envía al cambiar de estado y **una vez al inicio de cada sesión** (tras `ready`), para que el puente conozca el estado actual.

### 3.3 NUC → Deck: `ready`
```json
{"v":2,"t":"ready","ros_distro":"humble","topic":"/cmd_vel","msg_type":"geometry_msgs/msg/Twist"}
```
`bridge.py` lo emite cuando ya creó el publicador. **La Deck no envía `cmd` antes de recibirlo**
y muestra en pantalla el topic y el tipo, para que quien opera vea a dónde va el comando.

### 3.4 NUC → Deck: `state` (opcional, 1 Hz)
```json
{"v":2,"t":"state","last_seq":42,"estop":false,"watchdog":false,"dropped":3}
```
`dropped` = comandos atrasados descartados (§4, punto 4). Sirve para diagnosticar el WiFi.

## 4. Comportamiento temporal

1. La Deck abre la sesión y espera `ready` (timeout configurable, p. ej. 10 s).
2. Con el deadman presionado, la Deck envía `cmd` a `rate_hz` (20 Hz).
3. Al soltar el deadman (o con e-stop o el mando desconectado), la Deck envía ceros
   durante `stop_burst_s` (0.5 s) y **después deja de enviar** (ADR-0002).
4. **Anti-atraso (TCP):** en cada ciclo `bridge.py` lee *todas* las líneas disponibles
   en stdin y aplica solo la de mayor `seq`; las demás cuentan en `dropped`. Así una
   ráfaga que llega tarde tras una pérdida en el WiFi no se ejecuta como movimientos viejos.
5. Cerrar la sesión (salir de la app, caída del WiFi, apagado de la Deck) ⇒ EOF en
   stdin ⇒ `bridge.py` publica cero y termina.

## 5. Requisitos sobre el lado NUC (`bridge.py`)

| ID | Requisito |
|---|---|
| ROS-01 | Watchdog: si no llega `cmd` en **≤ 300 ms** mientras la teleop está activa (el último `cmd` no fue cero), publicar velocidad cero. |
| ROS-02 | Convivencia con Nav2: si la NUC ya tiene `twist_mux`, publicar en una entrada de teleop con prioridad mayor que Nav2. Si no, publicar directo en el topic de la base **y usar la teleop solo con Nav2 detenido** (mapeo/entrenamiento). Este proyecto no instala ni configura el mux. |
| ROS-03 | `estop.active == true` ⇒ publicar cero e ignorar `cmd` hasta recibir `false`. |
| ROS-04 | EOF en stdin o error de lectura ⇒ publicar cero (varias veces, p. ej. 0.3 s) y salir con código ≠ 0 si fue un error. |
| ROS-05 | Descartar mensajes con `v` o `t` desconocidos, o JSON inválido, y registrarlos en stderr. |
| ROS-06 | Saturar las velocidades a los límites físicos del AMR (lineal ≤ 1 m/s nominal) aunque la Deck ya los limite. |
| ROS-07 | Solo dependencias que ya traiga ROS 2 (`rclpy`, `geometry_msgs`) y la biblioteca estándar de Python. Nada de `pip install` en la NUC. |
| ROS-08 | Topic y tipo de mensaje configurables por argumentos (`--topic`, `--stamped` para `TwistStamped`), sin modificar el script. |

## 6. Pendientes por acordar
- [x] ~~Qué broker se usa y dónde corre.~~ Ya no aplica: se descarta MQTT y no hace falta broker (ADR-0004).
- [x] ~~Prefijo real de topics MQTT.~~ Ya no aplica.
- [x] Formato: JSON por línea (se mantiene la recomendación de la v0.1).
- [x] Autenticación/cifrado: los da SSH con llave (§1.3).
- [x] Límites físicos del AMR: 1 m/s nominal; límites de teleop en ADR-0003.
- [ ] **Encender la NUC** y revisar (solo lectura): versión de ROS 2 (para `ssh.ros_distro`), `ROS_DOMAIN_ID`, si existe `twist_mux`, nombre real del topic de velocidad de la base y si usa `Twist` o `TwistStamped`. (El 2026-11-27 no respondió porque estaba apagada.)
- [ ] En qué red van a coincidir la Deck y la NUC durante el uso (WiFi del Tec o router del robot `192.168.50.x`).
- [ ] Generar la llave de la Deck y que el equipo autorice agregarla a `authorized_keys` de `ciberfisicos1`.
- [ ] Acordar con el equipo cómo se detiene Nav2 durante el mapeo/entrenamiento (o confirmar que el mux ya existe).
- [ ] Medir en la Fase 1 la latencia y los atrasos por TCP en el WiFi (RNF-01).
- [ ] ¿La NUC envía telemetría a la Deck (batería, estado)? → ampliar `state` (RF-10).
- [ ] Renombrar el archivo a `interfaz-teleop.md` cuando se apruebe la v1.0.

## Historial
| Versión | Fecha | Cambio |
|---|---|---|
| 0.1 | 2026-11-20 | Borrador inicial (MQTT) |
| 0.2 | 2026-11-27 | Regla de no interferencia en la NUC (§1.3): se permiten cambios aislados en `~/deck_teleop/`, nunca sobre lo del equipo. Transporte cambia de MQTT a SSH stdin/stdout (ADR-0004). Esquema `v` = 2 con campo `t` y mensajes `ready`/`state`. Hosts de la NUC, comando de sesión, anti-atraso por TCP, ROS-02/04 reescritos, ROS-07/08 nuevos. Uso previsto: entrenamiento y mapeo. Pendientes de broker cerrados. |
