# ADR-0002: Deadman, ráfaga de paro y silencio en reposo

- Estado: Aceptada (ajustada el 2026-11-27, ver al final)
- Fecha: 2026-11-20

## Contexto
La teleop es opcional y convive con la navegación autónoma. Si la Deck publica
ceros todo el tiempo, un `twist_mux` con prioridad para la teleop bloquearía a Nav2.
Si deja de publicar sin avisar, el robot depende solo del watchdog para detenerse.

## Decisión
- Solo se publica `cmd_vel` mientras el **deadman** está presionado.
- Al soltarlo, la Deck manda **ceros durante `stop_burst_s`** (0.5 s) y luego guarda silencio.
- Al soltar el deadman o con e-stop, la salida va a cero **inmediatamente** (sin rampa de frenado); la rampa solo se aplica al acelerar y en los cambios normales.
- El watchdog de la NUC (ROS-01) es la última protección si se pierde la red.

## Consecuencias
- (+) Paro explícito y rápido; la autonomía vuelve a tener el control cuando vence el timeout del mux.
- (−) Frenar en seco puede ser brusco con carga; revisarlo cuando se conozca la mecánica real.

## Ajuste 2026-11-27 (por ADR-0004)
- Para no tocar la configuración de navegación de la NUC, **no se agrega `twist_mux`**
  por parte de este proyecto. Si la NUC ya tiene uno, el puente publica en una de sus entradas.
- Si no hay mux, la teleop se usa **solo con Nav2 detenido** (que es el caso de mapeo y
  entrenamiento) y publica directo en el topic de velocidad de la base.
- El deadman, la ráfaga de ceros y el silencio en reposo se mantienen sin cambios.
- El watchdog (ROS-01) ahora vive en `bridge.py` y además se activa al cerrarse la sesión SSH.
