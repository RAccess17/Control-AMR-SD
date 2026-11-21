# ADR-0002: Deadman, ráfaga de paro y silencio en reposo

- Estado: Aceptada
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
