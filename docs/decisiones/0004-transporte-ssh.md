# ADR-0004: Transporte por SSH en lugar de MQTT

- Estado: Aceptada
- Fecha: 2026-11-27
- Sustituye: la parte de **transporte** de [ADR-0001](0001-python-pygame-mqtt.md)

## Contexto
- La teleop es un **proyecto secundario** del reto: sirve sobre todo para
  **entrenamiento y mapeo**. El modo normal del AMR es el autónomo.
- La NUC la usan también los compañeros para el proyecto principal. Se permiten
  cambios en ella, pero **sin interferir en nada** con su trabajo: nada de instalar
  un broker ni paquetes del sistema, servicios de systemd, cambios en su workspace
  de ROS 2, en Nav2, en `~/.bashrc` ni en variables globales (regla completa en el ICD §1.3).
- Ya hay acceso SSH a la NUC (`ciberfisicos1@10.43.94.69` en la red del Tec,
  `ciberfisicos1@192.168.50.122` en la red del robot). El ICD v0.1 suponía un
  broker MQTT en la NUC que nunca se confirmó.
- **Actualización 2026-11-27 (relevamiento):** la NUC sí tiene Mosquitto, con usuario, ACL y TLS,
  pero es el canal **NUC ⇄ firmware** (`tlaloc/cmd_vel`) que queda *después* del
  `motion_safety_gate`. Publicar ahí desde la Deck se saltaría el gate del equipo y requeriría
  tocar `passwd`/`acl`. Esto **refuerza** la decisión: la teleop entra por ROS 2 (`/cmd_vel_nav`).

## Opciones
1. **MQTT** (ICD v0.1): broker en la NUC más un nodo puente. Hay que instalar o
   configurar un broker y dejar un nodo corriendo.
2. **SSH + script en `$HOME`**: la Deck abre una sesión SSH, lanza un script
   Python con `rclpy` y le manda comandos por stdin. El script vive solo mientras
   dura la sesión.
3. **ROS 2 en la Deck** (DDS directo): descartada en ADR-0001.

## Decisión
Opción 2:
- La Deck ejecuta `ssh` (cliente del sistema, sin dependencias nuevas) y lanza
  `bridge.py` en `~/deck_teleop/` de `ciberfisicos1`.
- El protocolo son líneas JSON por stdin/stdout ([ICD v0.2](../interfaz-mqtt.md)).
- El watchdog, el e-stop y la saturación de velocidades viven en `bridge.py`.
- La autenticación es con llave SSH. Lo que se agrega en la NUC vive en
  `~/deck_teleop/` (más una línea en `~/.ssh/authorized_keys`) y se quita borrándolo.

## Consecuencias
- (+) No se instala nada a nivel de sistema en la NUC. Se borra la carpeta y no queda rastro.
- (+) Sin broker: un componente menos que configurar y mantener.
- (+) Si se cae la sesión (WiFi, Deck), el script recibe EOF y se detiene: equivale al LWT de MQTT.
- (+) Cifrado y autenticación los da SSH.
- (−) SSH va sobre TCP: con pérdidas en el WiFi los comandos llegan **tarde y en
  ráfaga** en vez de perderse. Mitigación: el script lee todo lo pendiente y aplica
  solo el último `seq`, y el watchdog corta si hay un hueco. Se mide en la Fase 1.
- (−) Arrancar la sesión tarda 1–2 s (handshake + `source` de ROS 2). Es aceptable para el uso previsto.
- (−) Sin `twist_mux` no hay prioridad sobre Nav2 → ver ADR-0002 (ajuste del 2026-11-27).
- La Deck sigue en Python + pygame-ce (ADR-0001). Se quita `paho-mqtt`.
