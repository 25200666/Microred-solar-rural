# bh1750.py — driver del sensor de luz BH1750 (bus I2C).
#
# Con la configuración de fábrica (MTreg = 69) el BH1750 se satura en unos
# 54 600 lx, y el sol directo pasa de 100 000 lx. Por eso bajo el MTreg a 31:
# el rango sube a unos 121 000 lx a cambio de perder resolución (de 1 lx a ~2,2 lx),
# que para seguir al sol no importa.

_ENCENDER = 0x01
_CONTINUO_ALTA_RES = 0x10
_MTREG_FABRICA = 69


class BH1750:
    def __init__(self, i2c, direccion=0x23, mtreg=31):
        if not 31 <= mtreg <= 254:
            raise ValueError("MTreg debe estar entre 31 y 254")
        self.i2c = i2c
        self.direccion = direccion
        self.mtreg = mtreg
        # lux = cuentas / 1,2 × (69 / MTreg)   (hoja técnica de Rohm, pág. 11)
        self._factor = _MTREG_FABRICA / (1.2 * mtreg)
        self._buf = bytearray(2)

    def iniciar(self):
        """Enciende el sensor y lo deja midiendo solo. Lanza OSError si no responde."""
        self._comando(_ENCENDER)
        self._comando(0x40 | (self.mtreg >> 5))     # 3 bits altos del MTreg
        self._comando(0x60 | (self.mtreg & 0x1F))   # 5 bits bajos del MTreg
        self._comando(_CONTINUO_ALTA_RES)

    def tiempo_conversion_ms(self):
        """Tiempo máximo de una medición nueva (180 ms con MTreg de fábrica)."""
        return 180 * self.mtreg // _MTREG_FABRICA + 1

    def lux(self):
        self.i2c.readfrom_into(self.direccion, self._buf)
        return ((self._buf[0] << 8) | self._buf[1]) * self._factor

    def _comando(self, byte):
        self.i2c.writeto(self.direccion, bytes((byte,)))
