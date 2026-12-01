# Prueba ICD v1.8 y v1.9 sin robot (dominio 99): cámara y gemelo del cobot, 2026-12-01

**Objetivo:** comprobar con ROS 2 real (DDS de la NUC) dos cosas:
- la cámara bajo demanda (ROS-17, [ADR-0008](../decisiones/0008-camara-del-brazo-en-la-deck.md));
- las tres vistas con el gemelo del cobot (ROS-18, [ADR-0009](../decisiones/0009-vistas-tematicas-y-gemelo-del-cobot.md)).

**Montaje:**
- **Dónde:** NUC `nuc-tec`, `ROS_DOMAIN_ID=99`. No se tocó el dominio 37 del equipo.
- **Simuladores:** `tools/camara_falsa.py` (CompressedImage 1280×720 a 30 fps, sin abrir ningún dispositivo) y `tools/rutina_brazo_falsos.py --auto` (`/cobot/joint_states` a 10 Hz, moviéndose despacio alrededor de la pose de transporte).
- **Archivos temporales:** copiados a `/tmp/deck_teleop_v18/` y `/tmp/deck_teleop_v19/`, borrados al terminar.
- **Puente:** el v1.9 se desplegó en `~/deck_teleop/bridge.py`. El v1.8 quedó en `respaldo/`.

## Cámara (`tools/prueba_camara.py`): 12 de 12 OK
- **Sin la cámara del equipo:**
  - `available: false`;
  - pedirla no manda cuadros.
- **Con la cámara falsa:**
  - `available: true`;
  - sin pedirla no se envían cuadros.
- **Al pedirla:**
  - llega a unos 3 fps;
  - los cuadros llegan reducidos a 320×180;
  - cada cuadro pesa 30 KB o menos en base64;
  - la edad es menor a 300 ms;
  - `state.camera` marca `on` y `resized`.
- **En vivo:** se puede cambiar a 5 fps.
- **Al soltarla:** dejan de llegar cuadros y el puente cierra la suscripción.
- **Costo:** unos 15 KB/s en miniatura (2 fps) y unos 23 KB/s en grande (3 fps).

## Gemelo y vistas
- **Cinemática de la Deck** (`deck_teleop/cobot.py`): comparada con el `fk_cobot`/`puntos_plano` del equipo en cuatro poses. La diferencia es menor a 1 mm (`deck/tests/test_logic.py`).
- **`cobot_joints`:**
  - a 5 Hz o menos mientras el brazo se mueve;
  - a 1 Hz si está quieto (pruebas del puente).
- **Capturas en la Deck de las tres vistas** (General, AMR y Cobot) con la cámara y el brazo falsos. Se ajustó:
  - la flecha «→», que la fuente de la Deck no tiene;
  - la altura de la franja de modo;
  - el recorte del gemelo.
- **Revisión del usuario en la Deck:** «Se ve bien». Pidió quitar el apagado de pantalla de la app y dejar que la Deck la duerma sola. Hecho con `[ui] keep_awake_s`.

## Pendiente en vivo (dominio 37, con el equipo)
- Cámara con el `camera.launch.py` del equipo; medir la latencia de los comandos con la cámara activa.
- Gemelo con `brazo_nxp` real.
- Comprobar que la pantalla se duerme sola y que no se apaga mientras se maneja.
