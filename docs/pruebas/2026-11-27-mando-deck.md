# Prueba inicial: mando y giroscopio de la Steam Deck (Fase 1)

- Fecha: 2026-11-27
- Objetivo: confirmar que `pygame-ce` lee el mando integrado de la Deck, documentar los
  controles del esquema de mando y ver si el giroscopio es utilizable.
- Herramienta: [`tools/probe_mando.py`](../../tools/probe_mando.py) (no publica nada ni se conecta a la NUC).
- Adelantada a pedido del usuario, antes de cerrar la Fase 0 (ICD v1.0).

## Entorno
| Elemento | Valor |
|---|---|
| SteamOS | 3.9.5 (build 20261023.100), **modo escritorio** (Plasma) |
| Python | 3.14.6, `venv` en `~/deck-teleop-venv` (sin tocar el sistema, RNF-02) |
| pygame-ce | 2.5.8 (SDL 2.32.10) |
| Dispositivo SDL | `Steam Deck`, GUID `0300f617de2800000512000000036800` (USB 28de:1205), 6 ejes, 20 botones |

SDL abre el **mando físico** con su driver HIDAPI de la Steam Deck, no el gamepad virtual de
Steam (`Microsoft X-Box 360 pad 0`). Por eso funciona con Steam abierto o cerrado.

## Método
1. **Intento 1 (descartado):** captura guiada por índices crudos de `pygame.joystick`. Dio
   resultados inconsistentes (índices repetidos, signos cruzados) por eventos residuales entre pasos.
2. **Intento 2 (válido):** API **GameController** de SDL (`pygame._sdl2.controller`), que entrega
   nombres estándar (`a`, `leftshoulder`, `lefty`…). Se registró cada botón presionado y cada eje
   que cruzó ±60 %.
3. **IMU:** sensores de SDL (`SDL_GameControllerSetSensorEnabled` / `GetSensorData`) vía `ctypes`
   sobre la misma `libSDL2` que trae pygame-ce.

## Resultados: controles (Steam abierto)

| Control físico | Nombre SDL | Índice crudo | Valor observado | Uso en el esquema |
|---|---|---|---|---|
| A / B / X / Y | `a` / `b` / `x` / `y` | b0 / b1 / b2 / b3 | ✔ | **B** = e-stop |
| LB / RB | `leftshoulder` / `rightshoulder` | b9 / b10 | ✔ | **LB** = deadman |
| View (⧉) | `back` | b4 | ✔ | — |
| Menu (☰) | `start` | b6 | ✔ | **Start** = reset + armar |
| Stick izq. arriba | `lefty` | a1 | **−0.63** | `linear.x = −lefty` |
| Stick izq. derecha | `leftx` | a0 | +0.61 | `linear.y = −leftx` (REP-103: +y = izquierda) |
| Stick der. derecha | `rightx` | a2 | +0.69 | `angular.z = −rightx` (+z = antihorario) |
| Stick der. arriba | `righty` | a3 | −0.64 | — |
| LT / RT | `lefttrigger` / `righttrigger` | a4 / a5 | 0 → +1.0 | — |
| Trasero (al sujetar la Deck) | `paddle2` | b17 | se presionó **sin querer** | No usar |

Mapping SDL completo: `a:b0 b:b1 x:b2 y:b3 back:b4 guide:b5 start:b6 leftstick:b7 rightstick:b8
leftshoulder:b9 rightshoulder:b10 dpup:b11 dpdown:b12 dpleft:b13 dpright:b14 misc1:b15
paddle1:b16 paddle2:b17 paddle3:b18 paddle4:b19 leftx:a0 lefty:a1 rightx:a2 righty:a3
lefttrigger:a4 righttrigger:a5`.

## Resultados: giroscopio y acelerómetro

| Condición | Resultado |
|---|---|
| Steam **abierto** | Sensores reportados a 250 Hz, pero **todas las lecturas en 0** (11 546 muestras, moviendo la Deck). Steam deja la IMU apagada porque su configuración de escritorio no la usa. |
| Steam **cerrado** | **Funciona.** Acelerómetro en reposo ≈ (−0.1, 9.8, −3.9) m/s²; giroscopio hasta 11 rad/s. |

Ejes del giroscopio (marco de SDL: X a la derecha, **Y perpendicular a la pantalla**, Z hacia quien sostiene la Deck):

| Movimiento | Eje dominante | Pico observado |
|---|---|---|
| Volante (girar a izquierda/derecha como un volante) | **Y** | ≈ 6–7 rad/s |
| Cabeceo (inclinar la parte de arriba hacia ti/hacia afuera) | **X** | ≈ 7–11 rad/s |
| Guiñada sobre la mesa (Deck plana) | **Y** (mismo eje que el volante) | ≈ 3–5 rad/s |
| Alabeo (bajar un costado) | Z | no se probó por separado |

## Conclusiones
- **El esquema de mando acordado funciona tal cual** con la API GameController: no hace falta mapa
  de índices en el TOML (el `--probe` queda como diagnóstico). Steam Input activo no estorba la lectura.
- **Signos:** los dos sticks dan negativo hacia arriba y positivo hacia la derecha; hay que
  invertirlos como indica la tabla para cumplir REP-103.
- **Botones traseros (`paddle1-4`):** se presionan al sujetar la Deck. No usarlos para el deadman,
  el e-stop ni nada de seguridad.
- **Giroscopio:** utilizable, pero **solo con Steam cerrado**. El gesto natural de volante cae en
  el eje **Y**. Para dirigir con inclinación convendría usar el **ángulo** (acelerómetro o
  integración con corrección), no la velocidad angular cruda.

## Pendiente / no verificado
- Signo del eje Y del giroscopio (se registró solo el valor absoluto del pico).
- Ruido del giroscopio en reposo (el registro solo reporta movimientos > 0.5 rad/s).
- Con Steam cerrado, si el mando sigue moviendo el mouse (modo "lizard") mientras la app lo tiene
  abierto. Tampoco se probaron los botones con Steam cerrado.
- Decidir si el giroscopio entra al esquema de control (sería una ADR nueva). Hoy no está en los requisitos.
