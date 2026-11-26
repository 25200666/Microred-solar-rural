# reto_viper.py — el procesamiento en punto fijo con @micropython.viper.
#
# Viper trabaja con enteros de máquina de 32 bits y punteros a memoria, casi como C.
# Por eso los datos van en arreglos planos (array 'i') y no en listas de tuplas:
#   plano   = [pv_mV, pi_0,1mA, bv_mV, bi_0,1mA, lux] × n muestras
#   tabla   = curva de batería en tríos (mV, % × 100, pendiente × 1024)
#   trabajo = 15 enteros: historial h1[5], h2[5] y medias móviles ema[5] (× 16)
# La pendiente se calcula antes en Python, así el bucle no divide: solo multiplica
# y desplaza bits.
# Si el firmware no trae viper para su arquitectura, el import falla y reto.py lo informa.

import micropython
from array import array


def preparar(enteros, curva):
    plano = array("i", [v for muestra in enteros for v in muestra])
    tabla = array("i")
    for i in range(len(curva)):
        v0, s0 = curva[i]
        if i + 1 < len(curva):
            v1, s1 = curva[i + 1]
            pendiente = (s1 - s0) * 1024 // (v1 - v0)
        else:
            pendiente = 0
        tabla.extend((v0, s0, pendiente))
    return plano, tabla, array("i", [0] * 15)


@micropython.viper
def procesar(d: ptr32, n: int, t: ptr32, nt: int, w: ptr32) -> int:
    k = 0
    while k < 5:
        w[k] = d[k]                  # h1
        w[5 + k] = d[k]              # h2
        w[10 + k] = d[k] << 4        # ema × 16
        k += 1
    energia = 0
    soc_total = 0
    direccion = 1
    lux_prev = w[14] >> 4
    i = 0
    while i < n:
        base = i * 5
        k = 0
        while k < 5:
            x = d[base + k]
            a = w[5 + k]
            b = w[k]
            # mediana de 3 (a, b, x)
            if a > b:
                tmp = a
                a = b
                b = tmp
            if b > x:
                b = x
            m = a if a > b else b
            w[5 + k] = w[k]
            w[k] = x
            e = w[10 + k]
            w[10 + k] = e + ((((m << 4) - e) * 5) >> 4)
            k += 1
        energia += (w[10] >> 4) * (w[11] >> 4)
        # % de batería por tramos, sin dividir
        mv = w[12] >> 4
        if mv <= t[0]:
            soc = 0
        else:
            soc = 10000
            j = 1
            while j < nt:
                if mv <= t[3 * j]:
                    soc = t[3 * j - 2] + (((mv - t[3 * j - 3]) * t[3 * j - 1]) >> 10)
                    break
                j += 1
        soc_total += soc
        lux = w[14] >> 4
        if lux * 100 < lux_prev * 97:
            direccion = 0 - direccion
        lux_prev = lux
        i += 1
    return energia + soc_total + direccion
