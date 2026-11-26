# reto.py — reto de arquitectura: núcleos RISC-V Hazard3 frente a Cortex-M33.
#
# El RP2350 trae dos pares de núcleos: dos ARM Cortex-M33 y dos RISC-V Hazard3, y
# arranca con uno u otro según el firmware cargado. Corro ESTE MISMO código con
# los dos firmwares oficiales de MicroPython v1.29.0 y comparo:
#
#   RPI_PICO2_W-20260824-v1.29.0.uf2        → Cortex-M33 (con FPU de precisión simple)
#   RPI_PICO2_W-RISCV-20260824-v1.29.0.uf2  → Hazard3 RV32 (sin FPU: coma flotante por software)
#
# Pruebas (cada una RETO_N veces; media, mínimo, máximo y p95 en µs):
#   vacio            costo de medir (llamar a una función vacía)
#   i2c_ciclo        leer los 2 INA219 y el BH1750, como en cada ciclo real
#   float            el procesamiento del sistema en coma flotante: mediana de 3,
#                    media móvil, potencias, energía, % de batería y decisión del seguidor
#   entero           el mismo procesamiento en punto fijo (solo enteros)
#   float_native     …compilado a código máquina con @micropython.native
#   entero_native
#   entero_viper     …con @micropython.viper (enteros de máquina de 32 bits)
#   json             armar el JSON de la telemetría
#   consumo_*_mA     corriente que saca la placa de la batería, en reposo y calculando
#
# Mi hipótesis: como el Hazard3 no tiene FPU, «float» va a ser bastante más lento en
# RISC-V que en el M33, y pasar a enteros (y a viper) debería cerrar esa brecha. El I2C
# casi no debería cambiar: lo limita el reloj del bus (100 kHz), no el núcleo.
#
# Se dispara con el comando «reto» desde el tablero o con RETO_AL_ARRANCAR = True.
# El resultado sale por el monitor serie en CSV y se guarda en reto_<arq>.csv.

import asyncio
import gc
import json
import machine
import os
import sys
from time import ticks_ms, ticks_us, ticks_diff

from estado import evento
from sensores import CURVA_SOC, mediana3, soc_desde_tension

ALFA = 0.3125          # 5/16: el mismo valor exacto en float y en punto fijo


def arquitectura():
    """'riscv', 'arm' o 'desconocida', según el firmware que está corriendo."""
    pistas = []
    try:
        pistas.append(sys.implementation._build)     # p. ej. 'RPI_PICO2_W-RISCV'
    except AttributeError:
        pass
    try:
        pistas.append(os.uname().machine)
    except AttributeError:
        pass
    if any("RISC" in p.upper() for p in pistas):
        return "riscv"
    try:
        arch = (sys.implementation._mpy >> 10) & 0x0F
        if arch in (11, 12):                         # rv32imc / rv64imc
            return "riscv"
        if 3 <= arch <= 8:                           # familia armv6m … armv7emdp
            return "arm"
    except AttributeError:
        pass
    return "desconocida"


# --- datos de prueba fijos (iguales en los dos firmwares) ---------------------

def generar_datos(n=32):
    """Muestras sintéticas pero realistas, con un generador congruencial propio
    (no uso random para que la secuencia sea idéntica en los dos firmwares)."""
    semilla = 12345
    flotantes, enteros = [], []
    for _ in range(n):
        semilla = (semilla * 1103515245 + 12345) & 0x7FFFFFFF
        r = (semilla >> 8) % 1000                   # 0 … 999
        pv = 5.2 + r / 2000                         # V panel
        pi = 80 + r / 10                            # mA panel
        bv = 3.6 + r / 2500                         # V batería
        bi = -150 + r / 4                           # mA batería (+ carga, − descarga)
        lux = 20000 + r * 40                        # lx
        flotantes.append((pv, pi, bv, bi, lux))
        enteros.append((int(pv * 1000), int(pi * 10), int(bv * 1000), int(bi * 10), int(lux)))
    return flotantes, enteros


# Curva de batería en enteros: (mV, % × 100)
CURVA_SOC_ENT = tuple((int(v * 1000 + 0.5), s * 100) for v, s in CURVA_SOC)


def soc_entero(mv):
    c = CURVA_SOC_ENT
    if mv <= c[0][0]:
        return 0
    for i in range(1, len(c)):
        v1, s1 = c[i]
        if mv <= v1:
            v0, s0 = c[i - 1]
            return s0 + (s1 - s0) * (mv - v0) // (v1 - v0)
    return 10000


def procesar_float(datos):
    h1 = list(datos[0])
    h2 = list(datos[0])
    ema = list(datos[0])
    energia = 0.0
    soc_total = 0.0
    direccion = 1
    lux_prev = ema[4]
    for muestra in datos:
        for k in range(5):
            x = muestra[k]
            m = mediana3(h2[k], h1[k], x)
            h2[k] = h1[k]
            h1[k] = x
            ema[k] += ALFA * (m - ema[k])
        potencia_mw = ema[0] * ema[1]
        energia += potencia_mw / 1000 / 3600         # Wh en 1 s
        soc_total += soc_desde_tension(ema[2])
        if ema[4] < lux_prev * 0.97:
            direccion = -direccion
        lux_prev = ema[4]
    return energia, soc_total, direccion


def procesar_entero(datos):
    # Medias móviles guardadas × 16 (4 bits de fracción): ALFA = 5/16 → (Δ × 5) >> 4
    h1 = list(datos[0])
    h2 = list(datos[0])
    ema = [x << 4 for x in datos[0]]
    energia = 0                                      # en 0,1 µW·s
    soc_total = 0
    direccion = 1
    lux_prev = ema[4] >> 4
    for muestra in datos:
        for k in range(5):
            x = muestra[k]
            m = mediana3(h2[k], h1[k], x)
            h2[k] = h1[k]
            h1[k] = x
            ema[k] += (((m << 4) - ema[k]) * 5) >> 4
        energia += (ema[0] >> 4) * (ema[1] >> 4)     # mV × 0,1 mA
        soc_total += soc_entero(ema[2] >> 4)
        lux = ema[4] >> 4
        if lux * 100 < lux_prev * 97:
            direccion = -direccion
        lux_prev = lux
    return energia, soc_total, direccion


# --- banco de pruebas -----------------------------------------------------------

class Reto:
    def __init__(self, cfg, est, adquisicion, servo):
        self.cfg = cfg
        self.est = est
        self.adq = adquisicion
        self.servo = servo
        self.filas = []

    async def tarea(self):
        if self.cfg.RETO_AL_ARRANCAR:
            await asyncio.sleep(8)          # que arranquen el Wi-Fi y el seguidor
            await self.correr()
        while True:
            if self.est.pedir_reto:
                self.est.pedir_reto = False
                await self.correr()
            await asyncio.sleep(1)

    async def medir(self, nombre, funcion, argumento=None):
        n = self.cfg.RETO_N
        tiempos = [0] * n
        gc.collect()
        try:
            for i in range(n):
                t0 = ticks_us()
                funcion(argumento)
                tiempos[i] = ticks_diff(ticks_us(), t0)
                if i % 20 == 19:
                    await asyncio.sleep_ms(0)   # deja correr al vigilante (watchdog)
        except OSError as e:
            evento("reto: '{}' falló ({}), la salto".format(nombre, e))
            return
        tiempos.sort()
        media = sum(tiempos) / n
        p95 = tiempos[min(n - 1, (n * 95) // 100)]
        self.fila(nombre, n, media, tiempos[0], tiempos[-1], p95)

    async def medir_consumo(self, nombre, calculando, datos):
        """Corriente media que sale de la batería durante RETO_CONSUMO_S."""
        muestras = []
        fin = ticks_ms() + self.cfg.RETO_CONSUMO_S * 1000
        try:
            while ticks_diff(fin, ticks_ms()) > 0:
                if calculando:
                    t = ticks_ms()
                    while ticks_diff(ticks_ms(), t) < 100:
                        procesar_float(datos)
                    await asyncio.sleep_ms(0)
                else:
                    await asyncio.sleep_ms(100)
                # con la calibración y el signo de config; descarga = consumo positivo
                muestras.append(-self.adq.leer_bateria()[1])
        except OSError as e:
            evento("reto: no pude medir consumo ({})".format(e))
            return
        if not muestras:
            return
        muestras.sort()
        media = sum(muestras) / len(muestras)
        self.fila(nombre, len(muestras), media, muestras[0], muestras[-1],
                  muestras[min(len(muestras) - 1, len(muestras) * 95 // 100)])
        if media <= 1:
            evento("reto: la batería no está entregando corriente: ¿USB conectado o "
                   "panel cargando? El consumo solo vale a batería y con el panel tapado")

    def fila(self, nombre, n, media, minimo, maximo, p95):
        linea = "{},{},{},{:.1f},{:.1f},{:.1f},{:.1f}".format(
            self.est.arq, nombre, n, media, minimo, maximo, p95)
        self.filas.append(linea)
        print(linea)

    async def correr(self):
        est = self.est
        evento("=== RETO DE ARQUITECTURA: inicio ===")
        est.pausa = True
        await asyncio.sleep(2)              # que el seguidor termine su movimiento
        self.servo.soltar()
        self.filas = []
        try:
            self.cabecera()
            flotantes, enteros = generar_datos()
            print("arq,prueba,n,media,min,max,p95   (µs; consumo en mA)")
            await self.medir("vacio", lambda _: None)
            await self.medir("i2c_ciclo", lambda _: self.adq.leer_todo())
            await self.medir("float", procesar_float, flotantes)
            await self.medir("entero", procesar_entero, enteros)
            await self.variantes_compiladas(flotantes, enteros)
            muestra = {"panel_v": 5.31, "panel_ma": 112.4, "bat_v": 3.92, "bat_ma": 85.0,
                       "lux": 48210, "angulo": 95, "alerta": 0, "arq": est.arq}
            await self.medir("json", json.dumps, muestra)
            await self.medir_consumo("consumo_reposo_mA", False, flotantes)
            await self.medir_consumo("consumo_calculo_mA", True, flotantes)
            self.guardar()
        finally:
            est.pausa = False
            evento("=== RETO DE ARQUITECTURA: fin ===")

    async def variantes_compiladas(self, flotantes, enteros):
        # En módulos aparte: si el firmware no tiene el emisor de código nativo,
        # el import falla y lo informo, sin romper el resto del reto.
        try:
            import reto_nativo
            await self.medir("float_native", reto_nativo.procesar_float, flotantes)
            await self.medir("entero_native", reto_nativo.procesar_entero, enteros)
        except Exception as e:
            evento("reto: @micropython.native no disponible en este firmware ({})".format(e))
        try:
            import reto_viper
            plano, tabla, trabajo = reto_viper.preparar(enteros, CURVA_SOC_ENT)
            n = len(enteros)
            nt = len(CURVA_SOC_ENT)
            await self.medir("entero_viper",
                             lambda _: reto_viper.procesar(plano, n, tabla, nt, trabajo))
        except Exception as e:
            evento("reto: @micropython.viper no disponible en este firmware ({})".format(e))

    def cabecera(self):
        try:
            build = sys.implementation._build
        except AttributeError:
            build = "?"
        try:
            mpy = sys.implementation._mpy
        except AttributeError:
            mpy = 0
        print("# arquitectura: {}".format(self.est.arq))
        print("# firmware: {} | build {} | mpy arch {}".format(
            sys.version, build, (mpy >> 10) & 0x0F))
        print("# placa: {}".format(os.uname().machine))
        print("# frecuencia: {} MHz | RAM libre: {} bytes".format(
            machine.freq() // 1_000_000, gc.mem_free()))

    def guardar(self):
        if not self.cfg.RETO_GUARDAR_CSV:
            return
        archivo = "reto_{}.csv".format(self.est.arq)
        try:
            with open(archivo, "w") as f:
                f.write("arq,prueba,n,media,min,max,p95\n")
                for linea in self.filas:
                    f.write(linea + "\n")
            evento("reto guardado en " + archivo)
        except OSError as e:
            evento("no pude guardar {} ({})".format(archivo, e))
