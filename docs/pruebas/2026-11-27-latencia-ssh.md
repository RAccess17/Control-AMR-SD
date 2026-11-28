# Prueba preliminar: conexión y latencia SSH Deck → NUC

- Fecha: 2026-11-27
- Objetivo: validar la red de uso y la llave de la Deck, y tener una primera medida
  de la latencia del canal SSH (adelanto de la Fase 1, RNF-01).
- Herramienta: [`tools/prueba_latencia_ssh.py`](../../tools/prueba_latencia_ssh.py).
- Alcance: **no se publicó nada en ROS** y no se dejaron archivos en la NUC. El lado NUC
  fue un eco de Python lanzado por la propia sesión (`python3 -u -c ...`), que terminó al cerrarla.

## Configuración
| Elemento | Valor |
|---|---|
| Deck | WiFi del Tec, 5220 MHz, −56 dBm, 573.5 Mbit/s (HE), power save **off** |
| NUC | `nuc-tec` → `10.43.94.69` (WiFi del Tec), alimentada por corriente |
| Llave | `~/.ssh/id_ed25519_nuc` de la Deck |
| Opciones SSH | `-T -o BatchMode=yes -o ServerAliveInterval=1 -o ServerAliveCountMax=3` |
| Carga | Una línea JSON tipo `cmd` cada 50 ms (20 Hz) durante 60 s; se mide ida y vuelta del eco |

## Resultados

| Medida | Resultado |
|---|---|
| Conexión por la red Tec (`nuc-tec`) | **OK** con la llave de la Deck |
| Conexión por Tailscale (`nuc-ts`, 100.89.36.8) | **Falla** (timeout): la NUC está en otra tailnet |
| Arranque de sesión (ssh + `source` Jazzy + `import rclpy`, …) | 2343 / 1007 / 1060 ms (la primera, en frío) |
| Ping ICMP (20 paquetes) | min 8.1 / prom 59.5 / máx 115.2 ms |
| Eco por stdin, 1200 mensajes | min 4.6 / **p50 7.2** / p95 16.2 / p99 106.2 / máx 340.9 ms |
| Mensajes con ida y vuelta > 100 ms | 26 de 1200 (2.2 %) |
| Mensajes con ida y vuelta > 300 ms (umbral del watchdog) | 1 de 1200 |

Una primera corrida de 15 s, antes de que se reiniciara la NUC, dio p50 7.6 ms, p95 10.4 ms y máx 426.8 ms.

## Interpretación
- **RNF-01 (< 100 ms):** se cumple en el 97.8 % de los mensajes. La latencia típica (≈ 7 ms) es muy
  buena; el problema son **picos aislados** de 100–400 ms, típicos del WiFi compartido.
- El ping es mucho peor que el eco por SSH (59 ms de promedio contra 7 ms); probablemente ICMP
  tiene menor prioridad en la red del Tec o en la NUC. Para la teleop vale la medida del eco.
- Un pico > 300 ms dispara el watchdog de `bridge.py` (ROS-01): el robot **se detiene** un
  instante pero el gate **no** entra en FAULT, porque el último comando que ve es cero. Con lo medido
  esto pasaría ≈ 1 vez por minuto. Es seguro, pero puede notarse como un tirón.
- El arranque de 1–2.3 s es aceptable: solo pasa al abrir la sesión.

## Pendiente / siguiente
- Repetir con la NUC sobre el robot en movimiento y en distintos puntos del laboratorio.
- Si los tirones molestan, evaluar subir el watchdog a ~400 ms (sigue por debajo de los 500 ms
  del gate) en vez de 300 ms. **No se cambia todavía**: primero más datos.
- Tailscale: **descartado** por decisión del usuario (2026-11-27); se usa solo la red Tec.
