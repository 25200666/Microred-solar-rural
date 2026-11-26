# reto_nativo.py — el mismo procesamiento de reto.py compilado a código máquina
# con @micropython.native. Va en un archivo aparte porque, si el firmware no trae
# el emisor nativo para su arquitectura, este import falla y reto.py lo informa
# sin caerse. Las funciones están copiadas a propósito (en vez de reusar las de
# reto.py) para que todo el camino quede compilado.

import micropython

from sensores import CURVA_SOC

ALFA = 0.3125
_CURVA_ENT = tuple((int(v * 1000 + 0.5), s * 100) for v, s in CURVA_SOC)


@micropython.native
def _mediana3(a, b, c):
    if a > b:
        a, b = b, a
    if b > c:
        b = c
    return a if a > b else b


@micropython.native
def _soc_float(v):
    if v <= CURVA_SOC[0][0]:
        return 0.0
    for i in range(1, len(CURVA_SOC)):
        v1, s1 = CURVA_SOC[i]
        if v <= v1:
            v0, s0 = CURVA_SOC[i - 1]
            return s0 + (s1 - s0) * (v - v0) / (v1 - v0)
    return 100.0


@micropython.native
def _soc_entero(mv):
    c = _CURVA_ENT
    if mv <= c[0][0]:
        return 0
    for i in range(1, len(c)):
        v1, s1 = c[i]
        if mv <= v1:
            v0, s0 = c[i - 1]
            return s0 + (s1 - s0) * (mv - v0) // (v1 - v0)
    return 10000


@micropython.native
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
            m = _mediana3(h2[k], h1[k], x)
            h2[k] = h1[k]
            h1[k] = x
            ema[k] += ALFA * (m - ema[k])
        potencia_mw = ema[0] * ema[1]
        energia += potencia_mw / 1000 / 3600
        soc_total += _soc_float(ema[2])
        if ema[4] < lux_prev * 0.97:
            direccion = -direccion
        lux_prev = ema[4]
    return energia, soc_total, direccion


@micropython.native
def procesar_entero(datos):
    h1 = list(datos[0])
    h2 = list(datos[0])
    ema = [x << 4 for x in datos[0]]
    energia = 0
    soc_total = 0
    direccion = 1
    lux_prev = ema[4] >> 4
    for muestra in datos:
        for k in range(5):
            x = muestra[k]
            m = _mediana3(h2[k], h1[k], x)
            h2[k] = h1[k]
            h1[k] = x
            ema[k] += (((m << 4) - ema[k]) * 5) >> 4
        energia += (ema[0] >> 4) * (ema[1] >> 4)
        soc_total += _soc_entero(ema[2] >> 4)
        lux = ema[4] >> 4
        if lux * 100 < lux_prev * 97:
            direccion = -direccion
        lux_prev = lux
    return energia, soc_total, direccion
