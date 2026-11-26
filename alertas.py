# alertas.py — tarea de alertas y acciones.
#
# Cada condición tiene histéresis (un umbral para entrar y otro más alto para
# salir) y un retardo: tiene que mantenerse unos segundos antes de disparar. Así
# un pico de consumo del servo o una nube no generan falsas alarmas.
#
#   alerta-bateria = 0 normal · 1 descarga profunda · 2 crítica
#   Con 1 o 2 el seguidor pasa a modo «ahorro»: servo estacionado y sin pulso, y
#   publicación cada PERIODO_AHORRO_S.

import asyncio
from time import ticks_ms, ticks_diff

from estado import evento

NOMBRES = ("normal", "DESCARGA PROFUNDA", "BATERÍA CRÍTICA")


class Alertas:
    def __init__(self, cfg, est):
        self.cfg = cfg
        self.est = est
        self.pendiente = None          # nivel candidato que todavía no cumple el retardo
        self.desde = 0
        self.ultimo_aviso_critica = 0
        self.panel_falla = False
        self.panel_desde = None

    def nivel_por_tension(self, v):
        """Nivel al que debería pasar según la tensión y el nivel actual (histéresis)."""
        c = self.cfg
        actual = self.est.alerta_bateria
        if v < c.BATERIA_CRITICA_V:
            return 2
        if actual == 2 and v <= c.BATERIA_CRITICA_SALE_V:
            return 2
        if v < c.BATERIA_BAJA_V:
            return 1
        if actual >= 1 and v <= c.BATERIA_BAJA_SALE_V:
            return 1
        return 0

    def revisar_bateria(self, ahora):
        est, c = self.est, self.cfg
        if est.bat_v is None or not est.sensor_ok["bateria"]:
            return
        nivel = self.nivel_por_tension(est.bat_v)
        if nivel == est.alerta_bateria:
            self.pendiente = None
        elif nivel != self.pendiente:
            self.pendiente, self.desde = nivel, ahora
        elif ticks_diff(ahora, self.desde) >= c.ALERTA_RETARDO_S * 1000:
            self.aplicar(nivel, ahora)
            self.pendiente = None

        # Mientras siga crítica, repito el aviso cada CRITICA_REPETIR_MIN
        if est.alerta_bateria == 2 and \
                ticks_diff(ahora, self.ultimo_aviso_critica) >= c.CRITICA_REPETIR_MIN * 60_000:
            self.ultimo_aviso_critica = ahora
            evento("ALERTA: batería crítica sigue en {:.2f} V".format(est.bat_v))
            est.publicar_alerta = True

    def aplicar(self, nivel, ahora):
        est = self.est
        anterior = est.alerta_bateria
        est.alerta_bateria = nivel
        est.publicar_alerta = True      # la alerta sale a la nube sin esperar el periodo
        evento("ALERTA batería: {} → {} ({:.2f} V)".format(
            NOMBRES[anterior], NOMBRES[nivel], est.bat_v))
        if nivel >= 1:
            est.cambiar_modo("ahorro")
            if nivel == 2:
                self.ultimo_aviso_critica = ahora
        else:
            est.cambiar_modo(est.modo_previo)

    def revisar_panel(self, ahora):
        """Mucha luz y el panel sin tensión = panel desconectado o tapado."""
        est, c = self.est, self.cfg
        if est.lux is None or est.panel_v is None:
            return
        if not self.panel_falla:
            if est.lux > c.PANEL_LUZ_FUERTE_LUX and est.panel_v < c.PANEL_SIN_TENSION_V:
                if self.panel_desde is None:
                    self.panel_desde = ahora
                elif ticks_diff(ahora, self.panel_desde) >= c.PANEL_RETARDO_S * 1000:
                    self.panel_falla = True
                    evento("AVISO: hay {:.0f} lx y el panel da {:.2f} V: "
                           "¿desconectado o tapado?".format(est.lux, est.panel_v))
            else:
                self.panel_desde = None
        elif est.panel_v > c.PANEL_RECUPERADO_V:
            self.panel_falla = False
            self.panel_desde = None
            evento("panel generando otra vez ({:.2f} V)".format(est.panel_v))

    async def tarea(self):
        await asyncio.sleep(3)          # que los filtros de los sensores se asienten
        while True:
            ahora = ticks_ms()
            self.revisar_bateria(ahora)
            self.revisar_panel(ahora)
            await asyncio.sleep(2)
