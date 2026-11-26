# ina219.py — driver del sensor de tensión y corriente INA219 (bus I2C).
#
# La corriente la calculo yo a partir de la tensión del shunt (I = V / R) en vez de
# usar el registro de calibración del chip. Así, si el módulo se reinicia por una
# caída de tensión, la lectura sigue siendo correcta: el registro de calibración se
# borra con el reinicio y el de corriente pasaría a leer 0 sin avisar.

# Registros del INA219 (hoja técnica de TI, sección 8.6)
_REG_CONFIG = 0x00
_REG_SHUNT = 0x01   # tensión del shunt, con signo, 10 µV por cuenta
_REG_BUS = 0x02     # tensión del bus, bits 15..3, 4 mV por cuenta

# Ganancia del amplificador (PGA) → código de los bits 12-11 del registro de
# configuración. Rango del shunt: /1 = ±40 mV, /2 = ±80 mV, /4 = ±160 mV, /8 = ±320 mV.
_PGA = {1: 0, 2: 1, 4: 2, 8: 3}

# 12 bits con promedio de 128 muestras (68 ms por conversión): filtra el ruido
# que mete el PWM del servo en las líneas de alimentación.
_ADC_128_MUESTRAS = 0b1111
_MODO_CONTINUO = 0b111   # shunt y bus, conversión continua


class INA219:
    def __init__(self, i2c, direccion=0x40, shunt_ohm=0.1, ganancia=8, bus_32v=False):
        self.i2c = i2c
        self.direccion = direccion
        self.shunt_ohm = shunt_ohm
        self._config = ((1 if bus_32v else 0) << 13) \
            | (_PGA[ganancia] << 11) \
            | (_ADC_128_MUESTRAS << 7) \
            | (_ADC_128_MUESTRAS << 3) \
            | _MODO_CONTINUO
        self._buf = bytearray(2)   # reservado una vez: leer no crea objetos nuevos

    def iniciar(self):
        """Escribe la configuración. Lanza OSError si el módulo no responde."""
        self._escribir(_REG_CONFIG, self._config)

    def configuracion_ok(self):
        """False si el chip se reinició (volvió a su configuración de fábrica)."""
        return self._leer(_REG_CONFIG) == self._config

    def tension_bus_v(self):
        crudo = self._leer(_REG_BUS)
        return (crudo >> 3) * 0.004

    def tension_shunt_mv(self):
        crudo = self._leer(_REG_SHUNT)
        if crudo & 0x8000:          # complemento a dos
            crudo -= 0x10000
        return crudo * 0.01

    def leer(self):
        """Devuelve (tensión del bus en V, tensión del shunt en mV, corriente en mA)."""
        bus_v = self.tension_bus_v()
        shunt_mv = self.tension_shunt_mv()
        return bus_v, shunt_mv, shunt_mv / self.shunt_ohm   # mV / Ω = mA

    def _leer(self, registro):
        self.i2c.readfrom_mem_into(self.direccion, registro, self._buf)
        return (self._buf[0] << 8) | self._buf[1]

    def _escribir(self, registro, valor):
        self.i2c.writeto_mem(self.direccion, registro,
                             bytes(((valor >> 8) & 0xFF, valor & 0xFF)))
