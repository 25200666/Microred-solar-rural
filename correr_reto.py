# correr_reto.py — corre solo el reto de arquitectura, sin Wi-Fi, seguidor ni nube.
#
# Así las mediciones no se mezclan con el resto del sistema. Abrir en Thonny y
# ejecutar (F5) con cada firmware:
#   RPI_PICO2_W-20260824-v1.29.0.uf2        → guarda reto_arm.csv
#   RPI_PICO2_W-RISCV-20260824-v1.29.0.uf2  → guarda reto_riscv.csv
# Para la medición de consumo: alimentar solo con la batería (sin USB) y el panel
# tapado; con USB, las pruebas de tiempo valen igual pero el consumo no.
# (Dentro del sistema completo, el reto también se dispara con «reto» en el feed comando.)

import asyncio
from machine import I2C, Pin

import config as cfg
from estado import Estado
from ina219 import INA219
from bh1750 import BH1750
from servo import Servo
from sensores import Adquisicion
from reto import Reto, arquitectura

est = Estado()
est.arq = arquitectura()
i2c = I2C(cfg.I2C_ID, sda=Pin(cfg.I2C_SDA), scl=Pin(cfg.I2C_SCL), freq=cfg.I2C_FREQ)
adquisicion = Adquisicion(
    cfg, est,
    INA219(i2c, cfg.DIR_INA_PANEL, cfg.SHUNT_OHM, cfg.GANANCIA_INA_PANEL),
    INA219(i2c, cfg.DIR_INA_BATERIA, cfg.SHUNT_OHM, cfg.GANANCIA_INA_BATERIA),
    BH1750(i2c, cfg.DIR_BH1750, cfg.BH1750_MTREG))
adquisicion.iniciar_sensores()
servo = Servo(cfg.SERVO_PIN, cfg.SERVO_PULSO_MIN_US, cfg.SERVO_PULSO_MAX_US,
              cfg.SERVO_ANGULO_MIN, cfg.SERVO_ANGULO_MAX, cfg.SERVO_INVERTIR)

asyncio.run(Reto(cfg, est, adquisicion, servo).correr())
