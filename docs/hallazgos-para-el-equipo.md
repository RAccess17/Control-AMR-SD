# Hallazgos para el equipo (sistema del AMR, no de la teleop)

Problemas del sistema del equipo que vimos mientras probábamos la teleop. **No se modificó nada del
equipo**: todo se revisó en solo lectura (registros, topics y código). Cada hallazgo dice qué se vio,
la evidencia y qué conviene revisar.

| # | Fecha | Hallazgo | Estado |
|---|---|---|---|
| H-01 | 2026-11-29 | El MCU reporta la batería como inválida (`batt_ok: false`, `batt_mV: 0`) | **Por confirmar**: el 2026-12-01 volvió a leer 23.60 V |
| H-02 | 2026-11-27 | Cortes breves del enlace MCU ⇄ MQTT (IMU y estado del paro) que dejan el gate en FAULT | Abierto |

---

## H-01 — El MCU reporta la batería como inválida

### Qué se ve
- En la Deck: «AMR: sin dato».
- En la NUC: `/tlaloc/battery` publica `voltage = NaN`, `present = False`, y `/tlaloc/battery_level`
  publica `SIN_DATO`.

### Evidencia (2026-11-29 ~19:35, robot alimentado por la **pila**)
El MCU sí envía su estado (8 mensajes en 8 s en `/tlaloc/status`), con todo lo demás en orden, pero la
batería viene marcada como inválida:
```json
{"online":true,"motors_enabled":true,"motor_mode":"real","motor_active":false,"motor_fault":false,
 "motor_wait_zero":false,"estop":false,"estop_changes":6,"batt_ok":false,"batt_mV":0,
 "boot_id":3390940968,"uptime_ms":3974943}
```
El 2026-11-27, con la misma base (`robot.launch.py`), sí había lectura:
```
battery_monitor: Bateria OK: 24.98 V (4.16 V/celda)
```

### Qué **no** es
- **No es la teleop ni la Deck:** la Deck solo muestra lo que publica `battery_monitor`.
- **No es `battery_monitor`:** solo acepta el voltaje si `batt_ok` es `true` y `batt_mV > 0`
  (documentado para el firmware v23). Con lo que manda el MCU, publicar `SIN_DATO` es lo correcto.
- **No es la red ni MQTT:** el resto del estado llega bien y `eno1` tiene enlace (`192.168.50.122`).

### Causa probable y qué revisar (en este orden)
1. **Cableado del INA226** (sensor de voltaje de la placa) o de su bus I²C. Entre el 27 y el 29 se **montó
   el brazo**; es posible que se haya movido o desconectado algo.
2. **Versión del firmware del S32K344:** `battery_monitor` espera los campos del firmware **v23**; si se
   cargó otra versión, puede haber cambiado la lectura del INA226.
3. **INA226 sin alimentación o dañado.**

Prueba sugerida: desde el firmware, comprobar si el INA226 responde por I²C y qué valor crudo entrega.

### Actualización 2026-12-01
Al lanzar `robot.launch.py` a las 13:57, `battery_monitor` leyó `Bateria OK: 23.60 V (3.93 V/celda)
[antes SIN_DATO]`. No sabemos si el equipo cambió algo (cableado o firmware). Conviene confirmarlo
antes de cerrar el hallazgo.

### Impacto
- Sin dato de batería, `battery_monitor` nunca pasa a `BAJA`/`CRITICA`: **no habrá aviso de batería baja**
  (ni en Optix ni en Nav2, que usa `/tlaloc/battery` en `IsBatteryLow`, ni en la Deck).
- Mientras no se corrija, conviene medir la pila a mano antes y durante las pruebas.

---

## H-02 — Cortes breves del enlace MCU ⇄ MQTT

Detalle completo en [pruebas/2026-11-27-fase3.md](pruebas/2026-11-27-fase3.md#observación-fault-por-la-imu-del-equipo-no-causado-por-la-teleop).

- **2026-11-27 21:44:18:** `imu_bridge: STALE` (≈ 0.6 s sin IMU) ⇒ `LOCALIZACION INVALIDA` ⇒
  `motion_safety_gate: FAULT` con el robot en movimiento.
- **21:45:20:** `FAULT: paro de emergencia activo o sin estado del paro` a la vez que
  `Bateria SIN_DATO` (~3 s sin `tlaloc/status`).
- La IMU llega a ~10 Hz y el supervisor la invalida con 0.35 s sin datos (unas 3 muestras perdidas).
- En logs anteriores de la NUC hay **124** avisos `STALE` de IMU en 32 sesiones: es previo a la teleop.

Qué revisar: el log de Mosquitto en esos instantes (reconexiones del MCU), la calidad del enlace del MCU,
subir la frecuencia de la IMU y valorar si un corte breve de localización debe solo detener en lugar de
dejar el gate en FAULT.
