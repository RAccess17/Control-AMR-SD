"""Diagnóstico del mando de la Deck con la API GameController de SDL (nombres estándar) + IMU.

Uso en la Deck: ~/deck-teleop-venv/bin/python probe_mando.py [segundos]
El giroscopio solo da datos con Steam cerrado (ver docs/pruebas/2026-11-27-mando-deck.md).

Registra durante N segundos:
- cada botón presionado (por nombre SDL),
- cada eje que cruza ±60 % (por nombre y signo),
- giroscopio y acelerómetro (SDL vía ctypes sobre el SDL que trae pygame-ce).
No publica nada ni se conecta a la NUC.
"""
import ctypes
import json
import os
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402
from pygame._sdl2 import controller  # noqa: E402

DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 90.0


def emit(**kw):
    kw["t"] = round(time.monotonic() - T0, 2)
    print(json.dumps(kw, ensure_ascii=False), flush=True)


pygame.init()
controller.init()
T0 = time.monotonic()
if pygame.joystick.get_count() == 0 or not controller.is_controller(0):
    emit(error="sin GameController")
    sys.exit(1)
pad = controller.Controller(0)
emit(info="abierto", nombre=pad.name, mapping=pad.get_mapping())

BOTONES = {15: "misc1", 16: "paddle1", 17: "paddle2", 18: "paddle3", 19: "paddle4"}
BOTONES |= {getattr(pygame, n): n.replace("CONTROLLER_BUTTON_", "").lower()
           for n in dir(pygame) if n.startswith("CONTROLLER_BUTTON_") and n != "CONTROLLER_BUTTON_MAX"}
EJES = {getattr(pygame, n): n.replace("CONTROLLER_AXIS_", "").lower()
        for n in dir(pygame) if n.startswith("CONTROLLER_AXIS_") and n != "CONTROLLER_AXIS_MAX"}

# --- Sensores vía ctypes, sobre la misma libSDL2 que cargó pygame ---
sdl = None
for linea in open("/proc/self/maps"):
    if "libSDL2-2" in linea and linea.strip().endswith(".so.0.3200.10"):
        sdl = ctypes.CDLL(linea.split()[-1])
        break
sensores = {}
gc = None
if sdl:
    sdl.SDL_GameControllerOpen.restype = ctypes.c_void_p
    sdl.SDL_GameControllerOpen.argtypes = [ctypes.c_int]
    gc = sdl.SDL_GameControllerOpen(0)
    for f in ("SDL_GameControllerHasSensor", "SDL_GameControllerSetSensorEnabled",
              "SDL_GameControllerGetSensorData"):
        getattr(sdl, f).argtypes = [ctypes.c_void_p, ctypes.c_int] + (
            [ctypes.c_int] if f.endswith("Enabled") else
            [ctypes.POINTER(ctypes.c_float), ctypes.c_int] if f.endswith("Data") else [])
    sdl.SDL_GameControllerGetSensorDataRate.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sdl.SDL_GameControllerGetSensorDataRate.restype = ctypes.c_float
    for nombre, tipo in (("accel", 1), ("gyro", 2)):  # SDL_SENSOR_ACCEL=1, SDL_SENSOR_GYRO=2
        if sdl.SDL_GameControllerHasSensor(gc, tipo):
            ok = sdl.SDL_GameControllerSetSensorEnabled(gc, tipo, 1) == 0
            sensores[nombre] = tipo
            emit(info="sensor", sensor=nombre, habilitado=ok,
                 hz=round(sdl.SDL_GameControllerGetSensorDataRate(gc, tipo), 1))
        else:
            emit(info="sensor", sensor=nombre, disponible=False)
else:
    emit(error="no encontré libSDL2 de pygame para los sensores")

buf = (ctypes.c_float * 3)()
estado_eje = {}
gyro_max = [0.0, 0.0, 0.0]
gyro_muestras = 0
accel_ultimo = None
ultimo_reporte = time.monotonic()
mov = [0.0, 0.0, 0.0]

while time.monotonic() - T0 < DUR:
    for ev in pygame.event.get():
        if ev.type == pygame.CONTROLLERBUTTONDOWN:
            emit(boton=BOTONES.get(ev.button, ev.button))
        elif ev.type == pygame.CONTROLLERAXISMOTION:
            v = ev.value / 32767.0
            nombre = EJES.get(ev.axis, ev.axis)
            zona = 1 if v > 0.6 else -1 if v < -0.6 else 0
            if zona != estado_eje.get(nombre, 0):
                estado_eje[nombre] = zona
                if zona:
                    emit(eje=nombre, signo=zona, valor=round(v, 2))
    if "gyro" in sensores:
        if sdl.SDL_GameControllerGetSensorData(gc, 2, buf, 3) == 0:
            g = list(buf)
            gyro_muestras += 1
            for i in range(3):
                gyro_max[i] = max(gyro_max[i], abs(g[i]))
                mov[i] = max(mov[i], abs(g[i]))
    if "accel" in sensores and sdl.SDL_GameControllerGetSensorData(gc, 1, buf, 3) == 0:
        accel_ultimo = [round(x, 2) for x in buf]
    if time.monotonic() - ultimo_reporte >= 1.0:
        if max(mov) > 0.5:  # rad/s: solo reportar cuando se mueve la Deck
            eje_dom = "xyz"[mov.index(max(mov))]
            emit(gyro_pico_rad_s=[round(x, 2) for x in mov], eje_dominante=eje_dom, accel=accel_ultimo)
        mov = [0.0, 0.0, 0.0]
        ultimo_reporte = time.monotonic()
    time.sleep(0.01)

emit(fin=True, gyro_muestras=gyro_muestras, gyro_max_rad_s=[round(x, 2) for x in gyro_max],
     accel_reposo=accel_ultimo)
