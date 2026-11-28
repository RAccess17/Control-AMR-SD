# ADR-0001: Python + pygame-ce + paho-mqtt, sin ROS 2 en la Deck

- Estado: Aceptada; **transporte sustituido por [ADR-0004](0004-transporte-ssh.md)** (2026-11-27). Lo de Python + pygame-ce sigue vigente.
- Fecha: 2026-11-20

## Contexto
La Steam Deck corre SteamOS (Arch, sistema de archivos raíz de solo lectura).
El AMR se controla con ROS 2 en una NUC, que ya recibe comandos por MQTT.

## Opciones
1. **Instalar ROS 2 en la Deck** (distrobox/contenedor) y publicar `/cmd_vel` por DDS.
2. **Cliente MQTT ligero en Python** que lee el mando y publica JSON.
3. App en C++/Rust.

## Decisión
Opción 2:
- Python 3.11+ viene en SteamOS y se trabaja en un `venv` del usuario.
- `pygame-ce` (fork mantenido de pygame, mismo `import pygame`) lee el mando vía SDL2 en Linux y Windows.
- `paho-mqtt` 2.x es el cliente MQTT de referencia.

## Consecuencias
- (+) Sin dependencia de DDS, de la distro de ROS ni de multicast en el WiFi.
- (+) Reutiliza el canal MQTT que ya existe en la NUC.
- (−) Hace falta un puente MQTT→ROS 2 en la NUC con un contrato acordado ([ICD](../interfaz-teleop.md)).
- (−) Los índices de ejes/botones dependen del SO y de Steam Input → se configuran en el TOML y se descubren con `--probe`.
