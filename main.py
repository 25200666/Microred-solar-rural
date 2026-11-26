# main.py — Microred solar rural con Raspberry Pi Pico 2 W.
#
# Arma el hardware y lanza las tareas concurrentes con asyncio:
#
#   sensores   cada 1 s   lee los 2 INA219 y el BH1750, filtra e integra la energía
#   seguidor   cada 5 s   orienta la bandeja del panel hacia la luz con el servo
#   alertas    cada 2 s   descarga profunda / batería crítica / panel sin tensión
#   red        continua   Wi-Fi + MQTT con Adafruit IO, reconexión y órdenes remotas
#   vigilante  cada 250 ms watchdog, LED de estado y resumen por el monitor serie
#   reto       a pedido   banco de pruebas RISC-V vs Cortex-M33
#
# Cada tarea corre dentro de un supervisor: si una falla por un error inesperado,
# se imprime el error y se relanza a los 5 s, sin tumbar a las demás.

import asyncio
import sys
from machine import I2C, Pin

import config as cfg
from estado import Estado, evento
from ina219 import INA219
from bh1750 import BH1750
from servo import Servo
from sensores import Adquisicion
from seguidor import Seguidor
from alertas import Alertas
from vigilante import Vigilante
from reto import Reto, arquitectura


async def supervisar(nombre, crear_corrutina):
    while True:
        try:
            await crear_corrutina()
        except Exception as e:
            evento("ERROR en la tarea '{}':".format(nombre))
            sys.print_exception(e)
        await asyncio.sleep(5)
        evento("relanzo la tarea '{}'".format(nombre))


def cargar_secretos():
    try:
        import secretos
        return secretos
    except ImportError:
        evento("falta secretos.py (copiar secretos_ejemplo.py): funciono sin nube")
        return None


async def principal():
    est = Estado()
    est.arq = arquitectura()
    evento("Microred solar · núcleos {} · MicroPython {}".format(est.arq, sys.version))

    i2c = I2C(cfg.I2C_ID, sda=Pin(cfg.I2C_SDA), scl=Pin(cfg.I2C_SCL), freq=cfg.I2C_FREQ)
    encontrados = i2c.scan()
    evento("I2C: " + (", ".join(hex(d) for d in encontrados) or "ningún dispositivo"))

    ina_panel = INA219(i2c, cfg.DIR_INA_PANEL, cfg.SHUNT_OHM, cfg.GANANCIA_INA_PANEL)
    ina_bateria = INA219(i2c, cfg.DIR_INA_BATERIA, cfg.SHUNT_OHM, cfg.GANANCIA_INA_BATERIA)
    luz = BH1750(i2c, cfg.DIR_BH1750, cfg.BH1750_MTREG)
    servo = Servo(cfg.SERVO_PIN, cfg.SERVO_PULSO_MIN_US, cfg.SERVO_PULSO_MAX_US,
                  cfg.SERVO_ANGULO_MIN, cfg.SERVO_ANGULO_MAX, cfg.SERVO_INVERTIR)

    adquisicion = Adquisicion(cfg, est, ina_panel, ina_bateria, luz)
    seguidor = Seguidor(cfg, est, servo, luz)
    alertas = Alertas(cfg, est)
    vigilante = Vigilante(cfg, est)
    reto = Reto(cfg, est, adquisicion, servo)

    tareas = [
        asyncio.create_task(supervisar("vigilante", vigilante.tarea)),
        asyncio.create_task(supervisar("sensores", adquisicion.tarea)),
        asyncio.create_task(supervisar("seguidor", seguidor.tarea)),
        asyncio.create_task(supervisar("alertas", alertas.tarea)),
        asyncio.create_task(supervisar("reto", reto.tarea)),
    ]
    secretos = cargar_secretos()
    if secretos:
        try:
            from red import Red
        except ImportError as e:
            # Sin la librería MQTT el resto del sistema sigue funcionando, solo sin nube
            evento("no puedo cargar la red ({}): ¿falta lib/umqtt/simple.py? "
                   "Funciono sin nube".format(e))
        else:
            red = Red(cfg, est, secretos)
            tareas.append(asyncio.create_task(supervisar("red", red.tarea)))
    await asyncio.gather(*tareas)


try:
    asyncio.run(principal())
finally:
    asyncio.new_event_loop()     # deja asyncio limpio si lo detengo desde Thonny
