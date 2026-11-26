# sensores.py — tarea de adquisición: lee los 2 INA219 y el BH1750, filtra,
# calcula potencias, integra la energía del día y estima la carga de la batería.

import asyncio
import time
from time import ticks_ms, ticks_us, ticks_diff

from estado import evento

# Curva tensión → % de carga de una celda Li-ion 18650 en reposo (valores típicos).
# Bajo carga o mientras se carga la tensión se desplaza unos 0,1 V, así que el %
# es una estimación y no un medidor exacto.
CURVA_SOC = (
    (3.00, 0), (3.30, 5), (3.50, 10), (3.60, 20), (3.70, 40),
    (3.80, 60), (3.90, 75), (4.00, 85), (4.10, 95), (4.20, 100),
)


def soc_desde_tension(v):
    """Interpolación lineal en CURVA_SOC."""
    if v <= CURVA_SOC[0][0]:
        return 0.0
    for i in range(1, len(CURVA_SOC)):
        v1, s1 = CURVA_SOC[i]
        if v <= v1:
            v0, s0 = CURVA_SOC[i - 1]
            return s0 + (s1 - s0) * (v - v0) / (v1 - v0)
    return 100.0


def mediana3(a, b, c):
    if a > b:
        a, b = b, a
    if b > c:
        b = c
    return a if a > b else b


class Suavizado:
    """Mediana de las 3 últimas lecturas (quita picos sueltos) + media móvil exponencial."""

    def __init__(self, alfa):
        self.alfa = alfa
        self.ventana = []
        self.valor = None

    def actualizar(self, x):
        self.ventana.append(x)
        if len(self.ventana) > 3:
            self.ventana.pop(0)
        m = mediana3(*self.ventana) if len(self.ventana) == 3 else x
        if self.valor is None:
            self.valor = m
        else:
            self.valor += self.alfa * (m - self.valor)
        return self.valor


class Adquisicion:
    def __init__(self, cfg, est, ina_panel, ina_bateria, luz):
        self.cfg = cfg
        self.est = est
        self.sensores = {"panel": ina_panel, "bateria": ina_bateria, "luz": luz}
        self.fallos = {"panel": 0, "bateria": 0, "luz": 0}
        a = cfg.ALFA_SUAVIZADO
        self.f_panel_v, self.f_panel_ma = Suavizado(a), Suavizado(a)
        self.f_bat_v, self.f_bat_ma = Suavizado(a), Suavizado(a)
        self.f_lux = Suavizado(a)
        self.dia = None
        self.ciclos = 0

    # --- lectura cruda (también la usa el reto de arquitectura) ---------------

    def leer_panel(self):
        c = self.cfg
        bus_v, shunt_mv, ma = self.sensores["panel"].leer()
        # El INA219 mide el bus en VIN−; la tensión del panel es la de VIN+ (bus + shunt)
        v = (bus_v + shunt_mv / 1000) * c.FACTOR_V_PANEL + c.OFFSET_V_PANEL
        ma = ma * c.FACTOR_MA_PANEL + c.OFFSET_MA_PANEL
        return v, max(ma, 0.0)     # el panel no consume: negativo = ruido

    def leer_bateria(self):
        c = self.cfg
        bus_v, _, ma = self.sensores["bateria"].leer()
        # VIN− va al + de la 18650: el bus es justo la tensión de la batería
        v = bus_v * c.FACTOR_V_BATERIA + c.OFFSET_V_BATERIA
        if c.INVERTIR_CORRIENTE_BATERIA:
            ma = -ma
        return v, ma * c.FACTOR_MA_BATERIA + c.OFFSET_MA_BATERIA

    def leer_luz(self):
        return self.sensores["luz"].lux() * self.cfg.FACTOR_LUX

    def leer_todo(self):
        return self.leer_panel(), self.leer_bateria(), self.leer_luz()

    # --- tarea ----------------------------------------------------------------

    def iniciar_sensores(self):
        for nombre, sensor in self.sensores.items():
            try:
                sensor.iniciar()
                self.est.sensor_ok[nombre] = True
            except OSError:
                self.est.sensor_ok[nombre] = False
                evento("sensor '{}' no responde al iniciar".format(nombre))

    async def tarea(self):
        self.iniciar_sensores()
        anterior = ticks_ms()
        while True:
            inicio = ticks_us()
            self._ciclo()
            ahora = ticks_ms()
            self._integrar_energia(ticks_diff(ahora, anterior) / 1000)
            anterior = ahora
            self._reinicio_diario()
            self.est.lat_ms = ticks_diff(ticks_us(), inicio) / 1000
            espera = self.cfg.PERIODO_SENSORES_MS - int(self.est.lat_ms)
            await asyncio.sleep_ms(max(espera, 10))

    def _ciclo(self):
        est = self.est
        r = self._intentar("panel", self.leer_panel)
        if r:
            est.panel_v = self.f_panel_v.actualizar(r[0])
            est.panel_ma = self.f_panel_ma.actualizar(r[1])
            est.panel_mw = est.panel_v * est.panel_ma
        r = self._intentar("bateria", self.leer_bateria)
        if r:
            est.bat_v = self.f_bat_v.actualizar(r[0])
            est.bat_ma = self.f_bat_ma.actualizar(r[1])
            est.bat_mw = est.bat_v * est.bat_ma
            est.soc = soc_desde_tension(est.bat_v)
        r = self._intentar("luz", self.leer_luz)
        if r is not None:
            est.lux = self.f_lux.actualizar(r)

        # Cada minuto reviso que los INA219 no se hayan reiniciado por una caída de tensión
        self.ciclos += 1
        if self.ciclos % 60 == 0:
            for nombre in ("panel", "bateria"):
                if self.est.sensor_ok[nombre]:
                    try:
                        s = self.sensores[nombre]
                        if not s.configuracion_ok():
                            s.iniciar()
                            evento("INA219 '{}' se había reiniciado: reconfigurado".format(nombre))
                    except OSError:
                        pass

    def _intentar(self, nombre, lectura):
        """Lee un sensor; cuenta los fallos y avisa al caerse o recuperarse."""
        try:
            valor = lectura()
        except OSError:
            self.fallos[nombre] += 1
            if self.fallos[nombre] == self.cfg.FALLOS_PARA_AVISAR:
                self.est.sensor_ok[nombre] = False
                evento("sensor '{}' sin respuesta".format(nombre))
            if self.fallos[nombre] % 10 == 0:
                try:
                    self.sensores[nombre].iniciar()   # por si volvió (cable flojo)
                except OSError:
                    pass
            return None
        if not self.est.sensor_ok[nombre]:
            evento("sensor '{}' responde otra vez".format(nombre))
        self.est.sensor_ok[nombre] = True
        self.fallos[nombre] = 0
        return valor

    def _integrar_energia(self, dt_s):
        est = self.est
        h = dt_s / 3600
        if est.sensor_ok["panel"] and est.panel_mw is not None:
            est.energia_gen_wh += est.panel_mw / 1000 * h
        if est.sensor_ok["bateria"] and est.bat_mw is not None:
            if est.bat_mw >= 0:
                est.energia_carga_wh += est.bat_mw / 1000 * h
            else:
                est.energia_desc_wh -= est.bat_mw / 1000 * h

    def _reinicio_diario(self):
        """A medianoche (hora local) la energía del día vuelve a 0."""
        t = time.localtime(time.time() + self.cfg.ZONA_HORARIA_H * 3600)
        if t[0] < 2025:
            return              # sin hora de internet todavía: no sé qué día es
        hoy = t[2]
        if self.dia is None:
            self.dia = hoy
        elif hoy != self.dia:
            self.dia = hoy
            est = self.est
            evento("día nuevo: generados {:.3f} Wh, cargados {:.3f}, descargados {:.3f}".format(
                est.energia_gen_wh, est.energia_carga_wh, est.energia_desc_wh))
            est.energia_gen_wh = est.energia_carga_wh = est.energia_desc_wh = 0.0
