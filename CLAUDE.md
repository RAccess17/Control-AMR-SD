# Contexto del proyecto para Claude Code

Teleoperación **opcional** del AMR del reto (Ciberfísicos) desde una Steam Deck,
pensada para **entrenamiento y mapeo** (el modo normal del AMR es el autónomo).
Es un proyecto secundario: **tocar lo mínimo la NUC**, que usan los compañeros
para el proyecto principal. La Deck abre una sesión **SSH** a la NUC y manda
comandos JSON por stdin a un script `bridge.py` (en `~/deck_teleop/`) que los
publica en `/cmd_vel` con `rclpy` (ADR-0004). El proyecto está en etapa temprana
y va a pasar por varias iteraciones: se trabaja como proyecto de ingeniería
(primero planear y documentar, después programar).

## Estado actual
- **Fase 0 — Definición** (ver `docs/plan.md`). Todavía **no hay código**.
- El usuario pidió explícitamente **planear antes de programar**: no escribir
  código de `deck/` ni `nuc_bridge/` hasta que el ICD llegue a v1.0 y el usuario lo apruebe.
- ICD en **v0.2** (transporte SSH). MQTT descartado: no hay broker que configurar.

## Pendientes inmediatos
1. Con la **NUC encendida**, revisar por SSH en modo solo lectura: versión de ROS 2,
   `ROS_DOMAIN_ID`, si ya hay `twist_mux`, topic real de velocidad y `Twist` vs
   `TwistStamped`. Adaptar el ICD a lo que exista (no al revés). El 2026-11-27 estaba apagada.
2. Definir en qué red coinciden la Deck y la NUC durante el uso.
3. Llave SSH de la Deck → que el equipo autorice agregarla a `authorized_keys`.
4. Acordar con el equipo cómo se detiene Nav2 durante mapeo/entrenamiento.
5. **Ancho de vía** del AMR → fijar `max_angular` (ADR-0003).
6. Revisar el ICD con el equipo → v1.0 → pasar a la Fase 1 (prueba de concepto).

## Datos y decisiones ya tomados
- AMR: velocidad nominal **1 m/s**; sin aceleración máxima especificada
  ("segura para personas y para el AMR") → límites propuestos en ADR-0003
  (teleop 0.5 m/s, pruebas 0.2 m/s, 0.5 m/s²).
- Controles: stick izq. Y = lineal, stick der. X = angular, **LB** = deadman,
  **B** = e-stop enclavado, **Start** = reset (con LB y B sueltos).
- Stack de la Deck: Python 3.11+, pygame-ce y el cliente `ssh` del sistema; sin ROS en la Deck (ADR-0001, transporte en ADR-0004).
- NUC: `ciberfisicos1@10.43.94.69` (WiFi del Tec) o `ciberfisicos1@192.168.50.122` (router del robot);
  alias `nuc` / `nuc-tec` en `~/.ssh/config`. Acceso de desarrollo: laptop → Deck (Tailscale, `deck@steamdeck`) → NUC.
- Se **permiten cambios en la NUC**, pero **sin interferir PARA NADA** con lo del equipo:
  todo dentro de `~/deck_teleop/` + la llave en `authorized_keys`; no tocar archivos, workspaces,
  launch, parámetros, servicios, `~/.bashrc`, variables globales ni paquetes del sistema/ROS del equipo;
  no reiniciar ni detener sus nodos. Revisar primero en solo lectura; todo cambio debe ser reversible
  borrando `~/deck_teleop/` (ver ICD §1.3).
- Solo se publica mientras el deadman está presionado; ráfaga de ceros de 0.5 s y luego
  silencio para no bloquear Nav2 (ADR-0002). Sin `twist_mux` propio: si la NUC no lo tiene,
  la teleop se usa con Nav2 detenido.
- Monorepo previsto: `docs/`, `deck/`, `nuc_bridge/`, `tools/` (ver `docs/arquitectura.md`).

## Convenciones
- Documentación y comentarios en **español**; identificadores de código en inglés.
- Commits en estilo Conventional Commits (`docs:`, `feat:`, `fix:`…).
- Cambio de interfaz ⇒ primero `docs/interfaz-mqtt.md` (subir versión), luego código.
  (El nombre del archivo se mantiene aunque el transporte sea SSH.)
- Decisión relevante ⇒ nueva ADR en `docs/decisiones/NNNN-titulo.md`.
- Cambios notables ⇒ `CHANGELOG.md`.
- Fines de línea LF (`.gitattributes`): el repo se usa en Windows, SteamOS y Linux.
- Remoto: `github.com/RAccess17/Control-AMR-SD` (privado).
