# servo.py — manejo del servo SG90 por PWM a 50 Hz.
#
# El servo va alimentado directo de la batería (3,0–4,2 V). Si salta de golpe
# 90°, el pico de corriente baja la tensión y puede reiniciar la Pico. Por eso lo
# muevo por pasos chicos y, al llegar, puedo cortarle el pulso ("soltar"): el SG90
# deja de forzar, no zumba y no gasta batería mientras la bandeja está quieta.

import asyncio
from machine import Pin, PWM


class Servo:
    def __init__(self, pin, pulso_min_us=500, pulso_max_us=2400,
                 angulo_min=0, angulo_max=180, invertir=False):
        self.pwm = PWM(Pin(pin))
        self.pwm.freq(50)
        self.pwm.duty_u16(0)          # arranca sin pulso: no se mueve hasta que yo lo pida
        self.pulso_min_us = pulso_min_us
        self.pulso_max_us = pulso_max_us
        self.angulo_min = angulo_min
        self.angulo_max = angulo_max
        self.invertir = invertir
        self.angulo = None            # None = todavía no sé dónde está
        self.suelto = True

    def limitar(self, angulo):
        return max(self.angulo_min, min(self.angulo_max, angulo))

    def escribir(self, angulo):
        """Va al ángulo de un salto (sin rampa)."""
        angulo = self.limitar(angulo)
        fraccion = angulo / 180
        if self.invertir:
            fraccion = 1 - fraccion
        pulso_us = self.pulso_min_us + (self.pulso_max_us - self.pulso_min_us) * fraccion
        self.pwm.duty_ns(int(pulso_us * 1000))
        self.angulo = angulo
        self.suelto = False

    def soltar(self):
        self.pwm.duty_u16(0)
        self.suelto = True

    async def mover_a(self, destino, paso=2, pausa_ms=15):
        """Va al destino de a `paso` grados, cediendo el turno a las otras tareas."""
        destino = self.limitar(destino)
        if self.angulo is None:
            self.escribir(destino)
            await asyncio.sleep_ms(400)
            return
        actual = self.angulo
        while actual != destino:
            if actual < destino:
                actual = min(actual + paso, destino)
            else:
                actual = max(actual - paso, destino)
            self.escribir(actual)
            await asyncio.sleep_ms(pausa_ms)
