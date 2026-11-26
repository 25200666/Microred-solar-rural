# prueba_hardware.py — prueba del cableado, ANTES de usar main.py.
#
# Abrir este archivo en Thonny y ejecutarlo (F5). Revisa, en orden:
#   1. que el bus I2C vea las tres direcciones (0x40, 0x41, 0x23)
#   2. 5 lecturas de cada sensor
#   3. el servo: 0° → 180° → 90°, despacio
# No usa la nube ni asyncio: solo el hardware.

import time
from machine import I2C, Pin

import config as cfg
from ina219 import INA219
from bh1750 import BH1750
from servo import Servo

ESPERADOS = {
    cfg.DIR_INA_PANEL: "INA219 panel",
    cfg.DIR_INA_BATERIA: "INA219 batería",
    cfg.DIR_BH1750: "BH1750 luz",
}

print("\n=== 1. Bus I2C (SDA GP{}, SCL GP{}) ===".format(cfg.I2C_SDA, cfg.I2C_SCL))
i2c = I2C(cfg.I2C_ID, sda=Pin(cfg.I2C_SDA), scl=Pin(cfg.I2C_SCL), freq=cfg.I2C_FREQ)
encontrados = i2c.scan()
for direccion, nombre in ESPERADOS.items():
    print("  {} {:<28} {}".format(hex(direccion), nombre,
                                  "OK" if direccion in encontrados else "NO ESTÁ"))
otros = [hex(d) for d in encontrados if d not in ESPERADOS]
if otros:
    print("  otras direcciones:", ", ".join(otros))
if 0x40 in encontrados and 0x41 not in encontrados:
    print("  → Si solo aparece 0x40: los dos INA219 están en la misma dirección; falta el puente A0 en uno")
if not encontrados:
    print("  → Nada en el bus: revisar SDA/SCL (¿cruzados?), 3V3 y GND de los módulos")


def probar(nombre, crear, leer, formato):
    print("\n=== 2. {} ===".format(nombre))
    try:
        sensor = crear()
        sensor.iniciar()
        time.sleep_ms(300)
        for _ in range(5):
            print("  " + formato(leer(sensor)))
            time.sleep_ms(500)
    except OSError as e:
        print("  no responde:", e)


probar("INA219 panel",
       lambda: INA219(i2c, cfg.DIR_INA_PANEL, cfg.SHUNT_OHM, cfg.GANANCIA_INA_PANEL),
       lambda s: s.leer(),
       lambda r: "bus {:.3f} V  shunt {:+.2f} mV  corriente {:+.1f} mA".format(*r))
probar("INA219 batería",
       lambda: INA219(i2c, cfg.DIR_INA_BATERIA, cfg.SHUNT_OHM, cfg.GANANCIA_INA_BATERIA),
       lambda s: s.leer(),
       lambda r: "bus {:.3f} V  shunt {:+.2f} mV  corriente {:+.1f} mA "
                 "(+ carga, − descarga)".format(*r))
probar("BH1750",
       lambda: BH1750(i2c, cfg.DIR_BH1750, cfg.BH1750_MTREG),
       lambda s: s.lux(),
       lambda lux: "{:.0f} lx   (taparlo con la mano debe bajar a casi 0)".format(lux))

print("\n=== 3. Servo en GP{} ===".format(cfg.SERVO_PIN))
servo = Servo(cfg.SERVO_PIN, cfg.SERVO_PULSO_MIN_US, cfg.SERVO_PULSO_MAX_US,
              cfg.SERVO_ANGULO_MIN, cfg.SERVO_ANGULO_MAX, cfg.SERVO_INVERTIR)
for destino in (0, 180, 90):
    print("  →", destino, "°")
    servo.escribir(servo.angulo if servo.angulo is not None else 90)
    actual = servo.angulo
    paso = 2 if destino > actual else -2
    for a in range(actual, destino + paso, paso):
        servo.escribir(a)
        time.sleep_ms(20)
    time.sleep_ms(800)
servo.soltar()
print("  Si la Pico se reinició mientras se movía el servo: falta el condensador")
print("  de 470–1000 µF en la alimentación del servo, o la batería está baja.")
print("\nPrueba terminada.")
