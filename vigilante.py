# vigilante.py — watchdog, LED de estado y resumen por el monitor serie.
#
# LED de la placa:
#   • destello corto cada 2 s → todo bien, conectado a Adafruit IO
#   • parpadeo lento (1 s)    → funcionando, pero sin nube
#   • parpadeo rápido         → alerta de batería activa

import asyncio
from machine import Pin, WDT

from estado import evento


class Vigilante:
    def __init__(self, cfg, est):
        self.cfg = cfg
        self.est = est
        self.led = Pin("LED", Pin.OUT)
        self.wdt = None
        if cfg.USAR_WDT:
            self.wdt = WDT(timeout=cfg.WDT_MS)
            evento("watchdog activo ({} ms)".format(cfg.WDT_MS))

    async def tarea(self):
        tic = 0                          # un tic = 250 ms
        cada_resumen = self.cfg.PERIODO_PUBLICACION_S * 4
        while True:
            if self.wdt:
                self.wdt.feed()
            est = self.est
            if est.alerta_bateria:
                self.led.toggle()
            elif est.mqtt_ok:
                self.led.value(tic % 8 == 0)
            else:
                self.led.value((tic // 4) % 2)
            if tic % cada_resumen == 0 and not est.pausa:
                evento(est.resumen())
            tic += 1
            await asyncio.sleep_ms(250)
