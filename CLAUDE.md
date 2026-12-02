# Contexto del proyecto para Claude Code

Teleoperación **opcional** del AMR del reto (Ciberfísicos) desde una Steam Deck,
pensada para **entrenamiento y mapeo** (el modo normal del AMR es el autónomo).
Es un proyecto secundario: **tocar lo mínimo la NUC**, que usan los compañeros
para el proyecto principal. La Deck abre una sesión **SSH** a la NUC y manda
comandos JSON por stdin a un script `bridge.py` (en `~/deck_teleop/`) que los
publica en `/cmd_vel_nav` con `rclpy`, pasando por el `motion_safety_gate` del equipo (ADR-0004). El proyecto está en etapa temprana
y va a pasar por varias iteraciones: se trabaja como proyecto de ingeniería
(primero planear y documentar, después programar).

## Estado actual
- **Fase 0 cerrada** (2026-11-27): ICD **v1.0** aprobado por el equipo (`docs/interfaz-teleop.md`). Fase 1 casi cerrada.
- **Fase 2 (MVP de la base) en curso:** `deck/` y `nuc_bridge/bridge.py` escritos, 45 pruebas pytest y
  pruebas integradas sin robot en el dominio 99 (`docs/pruebas/2026-11-27-mvp-dominio99.md`), incluido el
  corte de sesión simulado (watchdog, anti-atraso y cero al morir la sesión).
  Probar SIEMPRE primero con `--domain 99` + `tools/gate_falso.py`; el dominio 37 solo con el equipo de acuerdo.
- El usuario pidió **planear antes de programar**: el código de `deck/` y `nuc_bridge/` empieza
  con el ICD v1.0 (Fase 2, MVP de la base). Todo cambio de mensajes ⇒ primero el ICD (subir versión).
- ICD en **v1.10** (transporte SSH; 1.1 = ROS-10; 1.2 = telemetría `odom`/`scan`, ROS-11; 1.3 = `scan` a 1°; 1.4 = mapa, pose y batería, ROS-12; 1.5 = meta de Nav2, ROS-13; 1.6 = enviar metas, ROS-14; 1.7 = ROS-02 por actividad, rutina, paro del brazo ROS-15/16; 1.8 = cámara bajo demanda, ROS-17; 1.9 = vistas General/AMR/Cobot y gemelo, ROS-18; 1.10 = control seguro del cobot, mensajes `cobot_*`, ROS-19).
- ADR-0008/0009 **aceptadas**: el puente solo se suscribe a la cámara comprimida del equipo (nunca `/dev/video*`); la Deck calcula el gemelo con la DH del equipo copiada en `deck_teleop/cobot.py` (mantenerla al día). La app no apaga la pantalla: la duerme el sistema (`keep_awake_s`).
- ADR-0006 **aceptada**: la Deck ve y envía metas a Nav2, pero **el equipo tiene prioridad**: con Optix/RViz u otro cliente conectado, la **rutina ocupada** o una meta ajena activa, la Deck no envía ni cancela nada (solo el paro B desarma el gate y congela el brazo). La rutina inactiva no bloquea (v1.7). Probar con `tools/nav2_falso.py` en el dominio 99.
- ADR-0005 rev. 2 (control seguro del cobot) y ADR-0010 (gemelo 3D por software) **aceptadas por el usuario** el 2026-12-02.
  - **Modo BRAZO:** View 1 s, LB = deadman (`cobot_hold`), A = ir al fantasma, cruceta = pasos, pinza, rearme y puntos.
  - **En el puente:** lista blanca (solo `xyz %.1f %.1f %.1f` a `/cobot/cmd`) y la misma cinemática `cobot.py`, que debe ser una copia exacta en `nuc_bridge/`.
  - **Dominio 99:** probado con `tools/prueba_v110.py` y `tools/brazo_nxp_falso.py`, 23/23.
  - **Equipo:** dio su acuerdo el 2026-12-02 y el puente v1.10 está instalado en `~/deck_teleop/` (junto con `cobot.py`).
  - **⚠ NO mover el brazo** desde la Deck hasta que el usuario lo indique: el equipo sigue con pruebas de recoger piezas.
- Mapa del equipo: `~/mapas/celda_v1.yaml` (241 × 223 a 5 cm, origen = zona INICIO) y `~/mapas/zonas.yaml`; solo se leen.
- En la Deck hay iconos «Teleop AMR» (dominio 37) y «Teleop AMR (prueba, dominio 99)» (`deck/launcher/`); la app es de una sola instancia. Al desplegar código nuevo en la Deck no borrar `~/deck-teleop` con la app abierta. Lo que ya existe en la NUC está en `docs/nuc-relevamiento.md`.
- Red de uso: **WiFi del Tec** (`nuc-tec`). La Deck tiene su llave `~/.ssh/id_ed25519_nuc` (ya en `authorized_keys`)
  y alias `nuc-tec` / `nuc`. **Tailscale descartado** para la Deck → NUC (la NUC está en otra tailnet);
  Tailscale solo se usa para llegar de la laptop a la Deck.
- Latencia preliminar (`docs/pruebas/2026-11-27-latencia-ssh.md`): p50 7 ms, p99 106 ms, picos aislados hasta ~400 ms.

## Pendientes inmediatos
1. **Prioridad actual: control de la base (AMR)** → cerrar la Fase 2 (verificar en vivo lo pendiente del
   informe) y pasar a la Fase 3 (banco con el robot real, con el equipo). El brazo (ADR-0005, propuesta) queda en pausa; para su parte experimental se
   eligió la variante C (solo IMU).
2. Avisar al equipo que se agregó la llave de la Deck a `authorized_keys` (ICD §1.3) y compartirles
   `docs/hallazgos-para-el-equipo.md` (H-01 batería sin lectura en el MCU, H-02 cortes del enlace MCU ⇄ MQTT).
3. Fase 1 pendiente: latencia con el robot en movimiento. Decidir si la dirección por inclinación entra al esquema (ADR nueva).

## Datos y decisiones ya tomados
- ⚠ **El brazo ya está montado sobre el AMR** (2026-11-29). Si se **suelta/desbloquea**, el brazo **cae sobre el
  LiDAR**. Desde el 2026-12-01 ([ADR-0007](docs/decisiones/0007-paro-congela-brazo.md)) el paro B de la Deck
  llama a **`/cobot/detener`** (congela y sostiene) y, con la rutina ocupada, a `/rutina/detener`.
- **Control del brazo desde la Deck** (ADR-0005 rev. 2, ICD v1.10, ROS-19):
  - **Qué se permite:** solo en modo BRAZO y con deadman, el puente publica `xyz` validado en `/cobot/cmd` y llama
    `pinza_*`, `trabajo` y `rearmar`.
  - **Qué nunca:** `inicializar`, `homing`, `soltar`, `perfil`, `gravedad`, `paralelo`, texto libre, publicar en
    `/tlaloc/estop`, ni lanzar/detener `brazo_nxp`/`rutina`.
  - **Dominio 37:** ya hay acuerdo del equipo (2026-12-02), pero **no se mueve el brazo hasta que el usuario lo diga**.
  - Ante cualquier otra acción que pueda soltar o mover el brazo, preguntar antes.
- AMR **Tlaloc**, base **mecanum** (x, y, giro), nominal 1 m/s. NUC: Ubuntu 24.04, **ROS 2 Jazzy**,
  **`ROS_DOMAIN_ID=37`**, sin `twist_mux`. Cadena: `/cmd_vel_nav` → `motion_safety_gate` →
  `/tlaloc/cmd_vel_safe` → MQTT → firmware S32K344 (ver `docs/nuc-relevamiento.md`).
- El gate arranca BLOQUEADO, se arma con `/tlaloc/arm_motion` y entra en **FAULT** con > 0.40 m/s,
  > 0.70 rad/s o 0.5 s sin comando en movimiento. Límites de teleop (ADR-0003 rev.): 0.20 m/s y
  0.50 rad/s por defecto, techo 0.35 m/s y 0.60 rad/s.
- Controles: stick izq. Y = lineal X, stick izq. X = lateral Y, stick der. X = angular, **LB** = deadman,
  **B** = e-stop enclavado + desarmar gate, **Start** = reset + armar gate (con LB y B sueltos).
- Stack de la Deck: Python 3.11+, pygame-ce, numpy (z-buffer del gemelo 3D, ADR-0010; opcional) y el cliente `ssh` del sistema; sin ROS en la Deck (ADR-0001, transporte en ADR-0004).
- NUC: `ciberfisicos1@10.43.94.69` (WiFi del Tec) o `ciberfisicos1@192.168.50.122` (router del robot);
  alias `nuc` / `nuc-tec` en `~/.ssh/config`. Acceso de desarrollo: laptop → Deck (Tailscale, `deck@steamdeck`) → NUC.
- Se **permiten cambios en la NUC**, pero **sin interferir PARA NADA** con lo del equipo:
  todo dentro de `~/deck_teleop/` + la llave en `authorized_keys`; no tocar archivos, workspaces,
  launch, parámetros, servicios, `~/.bashrc`, variables globales ni paquetes del sistema/ROS del equipo;
  no reiniciar ni detener sus nodos. Revisar primero en solo lectura; todo cambio debe ser reversible
  borrando `~/deck_teleop/` (ver ICD §1.3).
- Solo se publica mientras el deadman está presionado; ráfaga de ceros de 0.5 s y luego
  silencio para no bloquear Nav2 (ADR-0002). Sin `twist_mux` propio: `bridge.py` no publica si otro
  nodo publicó en `/cmd_vel_nav` en el último segundo o la rutina está ocupada (ROS-02 rev. v1.7;
  `ajuste_mesa` y `rutina` siempre tienen publicador). Nunca publicar en topics de otros nodos ni en el MQTT del equipo.
- Mando: leer con la API **GameController** de SDL (`pygame._sdl2.controller`), no con índices crudos.
  Signos: `linear.x = −lefty`, `linear.y = −leftx`, `angular.z = −rightx`. No usar los botones traseros
  (`paddle1-4`): se presionan al sujetar la Deck. IMU solo con Steam cerrado. Volante por inclinación:
  `atan2(ax, √(ay²+az²))`, + = izquierda ⇒ `angular.z` sin invertir (eje Z en el giroscopio).
  En la Deck: `~/deck-teleop-venv` con pygame-ce 2.5.8 (Python 3.14, SteamOS 3.9).
- La Deck es **OLED** (Galileo): todo lo que se muestre en su pantalla va con fondo negro, texto gris,
  contenido que se desplaza y cierre automático (ver `tools/visor_pruebas.py`). Las pruebas se hacen
  **visibles en la Deck** (ventana Wayland lanzada por SSH: `XDG_RUNTIME_DIR=/run/user/1000
  WAYLAND_DISPLAY=wayland-0 SDL_VIDEODRIVER=wayland`), no solo por consola.
- Monorepo previsto: `docs/`, `deck/`, `nuc_bridge/`, `tools/` (ver `docs/arquitectura.md`).

## Convenciones
- Documentación y comentarios en **español**; identificadores de código en inglés.
- Commits en estilo Conventional Commits (`docs:`, `feat:`, `fix:`…).
- Cambio de interfaz ⇒ primero `docs/interfaz-teleop.md` (subir versión), luego código.
- Decisión relevante ⇒ nueva ADR en `docs/decisiones/NNNN-titulo.md`.
- Cambios notables ⇒ `CHANGELOG.md`.
- Fines de línea LF (`.gitattributes`): el repo se usa en Windows, SteamOS y Linux.
- Remoto: `github.com/RAccess17/Control-AMR-SD` (privado).
