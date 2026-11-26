# estado.py — datos que comparten las tareas.
#
# Con asyncio solo corre una tarea a la vez y cada una suelta el turno en sus
# `await`, así que no hacen falta candados: nadie ve un dato a medio escribir.

import time

MODOS = ("auto", "manual", "noche", "ahorro")


class Estado:
    def __init__(self):
        # Lecturas ya filtradas (None = sensor sin dato)
        self.panel_v = None
        self.panel_ma = None
        self.panel_mw = None
        self.bat_v = None
        self.bat_ma = None       # + carga, − descarga
        self.bat_mw = None
        self.lux = None
        self.soc = None          # % estimado por tensión

        # Energía acumulada en el día (Wh)
        self.energia_gen_wh = 0.0
        self.energia_carga_wh = 0.0
        self.energia_desc_wh = 0.0

        self.sensor_ok = {"panel": False, "bateria": False, "luz": False}
        self.lat_ms = 0.0        # duración del último ciclo de lectura

        # Seguidor
        self.modo = "auto"
        self.modo_previo = "auto"   # a dónde volver cuando se va el ahorro
        self.angulo = None
        self.angulo_objetivo = None
        self.pedir_barrido = False

        # Alertas: 0 normal · 1 descarga profunda · 2 crítica
        self.alerta_bateria = 0

        # Red
        self.wifi_ok = False
        self.mqtt_ok = False
        self.publicar_ya = False       # publicar todos los feeds sin esperar el periodo
        self.publicar_alerta = False   # publicar solo alerta-bateria, al instante

        # Reto de arquitectura
        self.arq = "?"
        self.pedir_reto = False
        self.pausa = False          # mientras corre el reto: sin servo ni publicación

    def cambiar_modo(self, modo):
        """Cambia el modo del seguidor respetando el ahorro por batería baja."""
        if modo not in MODOS or modo == self.modo:
            return
        if self.modo == "ahorro" and modo != "ahorro":
            if self.alerta_bateria:
                # Con la batería baja no salgo del ahorro: anoto a dónde volver
                self.modo_previo = modo
                return
        if modo == "ahorro":
            self.modo_previo = self.modo
        self.modo = modo
        evento("modo del seguidor: " + modo)


    def resumen(self):
        """Una línea con todo; incluye lo que no tiene feed en Adafruit IO (%, modo, arq)."""
        def f(x, formato):
            return "-" if x is None else formato.format(x)

        return ("panel {} V {} mA | bat {} V {} mA {} % | {} lx | {}° {} | alerta {} | "
                "{:.4f} Wh | red {} | {} {:.1f} ms").format(
            f(self.panel_v, "{:.2f}"), f(self.panel_ma, "{:.0f}"),
            f(self.bat_v, "{:.2f}"), f(self.bat_ma, "{:.0f}"), f(self.soc, "{:.0f}"),
            f(self.lux, "{:.0f}"), f(self.angulo, "{}"), self.modo,
            self.alerta_bateria, self.energia_gen_wh,
            "ok" if self.mqtt_ok else ("wifi" if self.wifi_ok else "no"),
            self.arq, self.lat_ms)


def hora():
    t = time.localtime()
    return "{:02d}:{:02d}:{:02d}".format(t[3], t[4], t[5])


def evento(texto):
    """Aviso por el monitor serie (los eventos no tienen feed propio en Adafruit IO)."""
    print("[{}] {}".format(hora(), texto))
