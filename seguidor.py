# seguidor.py — tarea del seguidor solar de un eje.
#
# El BH1750 va pegado a la bandeja del panel, así que mide la luz que le llega al
# panel en su ángulo actual. Sigo al sol con la luz y no con la potencia del panel
# porque, cuando la batería se llena, el TP4056 deja de cargar y la potencia cae
# aunque el panel esté perfectamente orientado: el seguidor se perdería.
#
# Estrategia:
#   • Cada CHEQUEO_LUZ_S miro la luz. Si cayó de golpe (más de CAMBIO_BRUSCO), hago
#     una BÚSQUEDA LOCAL: reviso solo ±BUSQUEDA_LOCAL_GRADOS alrededor de donde estoy.
#     Así la bandeja no cruza todo el recorrido por una sombra o un movimiento chico.
#       – Si ahí hay una dirección clara de luz, voy directo.
#       – Si el máximo queda en el borde de la ventana, la luz está más allá: barrido
#         completo empezando por ese lado.
#       – Si todo está igual de oscuro (una mano, una sombra), me quedo quieto. Si la
#         luz vuelve, busco local otra vez; si en REINTENTO_SIN_LUZ_S no vuelve, hago un
#         barrido completo (por si movieron la fuente de luz a otro lado). Si tampoco
#         encuentra nada, espero el doble antes del próximo intento.
#   • Un barrido (local o completo) solo mueve la bandeja si el mejor ángulo supera al
#     peor en CONTRASTE_MIN; si no, el «máximo» sería puro ruido.
#   • Escalada para el ajuste fino: pruebo un paso hacia un lado; si hay más luz me
#     quedo, si no vuelvo y la próxima vez pruebo hacia el otro lado. Mientras no
#     mejore, pruebo cada vez menos seguido (de SEGUIDOR_PERIODO_S hasta
#     SEGUIDOR_PERIODO_MAX_S), así el servo no queda temblando en el máximo.
#   • Diferencias menores a LUX_RUIDO no cuentan: con poca luz el sensor varía unos
#     lux solo, y eso haría caminar la bandeja hacia un extremo.
#   • Barrido completo cada BARRIDO_CADA_MIN, por si la escalada se quedó en un
#     máximo falso (una nube, un reflejo).
#   • De noche (oscuridad sostenida NOCHE_RETARDO_S, no una sombra pasajera) me
#     estaciono mirando al este, listo para el amanecer.

import asyncio
from time import ticks_ms, ticks_diff

from estado import evento


class Seguidor:
    def __init__(self, cfg, est, servo, luz):
        self.cfg = cfg
        self.est = est
        self.servo = servo
        self.luz = luz
        self.direccion = 1
        self.ultimo_barrido = ticks_ms()
        self.ultima_escalada = ticks_ms()
        self.espera_escalada = cfg.SEGUIDOR_PERIODO_S
        self.lux_ref = None          # luz medida al dejar la bandeja en su lugar
        self.sin_direccion = False   # la última búsqueda no encontró de dónde viene la luz
        self.sin_direccion_desde = 0
        self.reintento_s = cfg.REINTENTO_SIN_LUZ_S
        self.oscuro_desde = None     # para distinguir la noche de una sombra pasajera

    def umbral(self, lux):
        """Diferencia mínima de luz que tomo como real y no como ruido."""
        return max(lux * self.cfg.SEGUIDOR_BANDA_MUERTA, self.cfg.LUX_RUIDO)

    def rango(self, desde, hasta):
        """Ángulos de `desde` a `hasta` (en cualquier sentido), cada BARRIDO_PASO."""
        paso = self.cfg.BARRIDO_PASO if hasta >= desde else -self.cfg.BARRIDO_PASO
        lista = list(range(desde, hasta, paso))
        lista.append(hasta)
        return lista

    async def medir_luz(self, veces=3):
        """Promedio de lecturas frescas del BH1750 (None si falla).

        Descarto la medición que estaba en curso: pudo empezar con la bandeja
        todavía moviéndose."""
        espera = self.luz.tiempo_conversion_ms()
        total = 0.0
        try:
            await asyncio.sleep_ms(espera)
            for _ in range(veces):
                await asyncio.sleep_ms(espera)
                total += self.luz.lux()
        except OSError:
            return None
        return total / veces

    async def ir_a(self, angulo):
        await self.servo.mover_a(angulo)
        self.est.angulo = self.servo.angulo
        await asyncio.sleep_ms(250)         # que la bandeja deje de oscilar
        if self.cfg.SOLTAR_SERVO:
            self.servo.soltar()

    async def explorar(self, angulos):
        """Una lectura en cada ángulo. Devuelve (mejor ángulo, mejor lux, peor lux)."""
        mejor_angulo, mejor_lux, peor_lux = None, -1.0, None
        for angulo in angulos:
            await self.servo.mover_a(angulo)
            lux = await self.medir_luz(1)
            if lux is None:
                continue
            if lux > mejor_lux:
                mejor_angulo, mejor_lux = angulo, lux
            if peor_lux is None or lux < peor_lux:
                peor_lux = lux
        return mejor_angulo, mejor_lux, peor_lux

    def hay_direccion(self, mejor_angulo, mejor_lux, peor_lux):
        c = self.cfg
        return mejor_angulo is not None and \
            mejor_lux - peor_lux >= max(mejor_lux * c.CONTRASTE_MIN, c.LUX_RUIDO)

    async def ir_al_maximo(self, angulo, lux):
        await self.ir_a(angulo)
        self.lux_ref = lux
        self.sin_direccion = False
        self.reintento_s = self.cfg.REINTENTO_SIN_LUZ_S
        self.espera_escalada = self.cfg.SEGUIDOR_PERIODO_S
        evento("máximo en {}° con {:.0f} lx".format(angulo, lux))

    async def quedarse(self, angulo, peor_lux, mejor_lux):
        """Sombra o luz pareja: vuelvo a donde estaba en vez de ir a un extremo por ruido."""
        await self.ir_a(angulo)
        self.lux_ref = await self.medir_luz(1)
        if not self.sin_direccion:
            self.sin_direccion_desde = ticks_ms()
        self.sin_direccion = True
        if peor_lux is None:
            evento("sin lecturas de luz: me quedo en {}°".format(angulo))
        else:
            evento("sin dirección clara de luz ({:.0f}–{:.0f} lx): me quedo en {}°".format(
                peor_lux, mejor_lux, angulo))

    async def barrido(self, empezar_por=None):
        """Barrido completo (~5 s), empezando por el extremo más cercano a `empezar_por`
        (por defecto, donde está la bandeja) para no cruzar el recorrido de ida."""
        c = self.cfg
        inicial = self.servo.angulo
        if inicial is None:
            inicial = c.ANGULO_AMANECER
        referencia = inicial if empezar_por is None else empezar_por
        if referencia - c.SERVO_ANGULO_MIN <= c.SERVO_ANGULO_MAX - referencia:
            angulos = self.rango(c.SERVO_ANGULO_MIN, c.SERVO_ANGULO_MAX)
        else:
            angulos = self.rango(c.SERVO_ANGULO_MAX, c.SERVO_ANGULO_MIN)
        evento("barrido completo")
        mejor_angulo, mejor_lux, peor_lux = await self.explorar(angulos)
        self.ultimo_barrido = ticks_ms()
        if self.hay_direccion(mejor_angulo, mejor_lux, peor_lux):
            await self.ir_al_maximo(mejor_angulo, mejor_lux)
            return
        await self.quedarse(inicial, peor_lux, mejor_lux)
        # Tampoco hubo luz en todo el recorrido: espero el doble antes de reintentar
        self.reintento_s = min(self.reintento_s * 2, c.BARRIDO_CADA_MIN * 60)

    async def busqueda_local(self):
        """Revisa solo ±BUSQUEDA_LOCAL_GRADOS alrededor de la posición actual."""
        c = self.cfg
        actual = self.servo.angulo
        if actual is None:
            await self.barrido()
            return
        bajo = max(c.SERVO_ANGULO_MIN, actual - c.BUSQUEDA_LOCAL_GRADOS)
        alto = min(c.SERVO_ANGULO_MAX, actual + c.BUSQUEDA_LOCAL_GRADOS)
        # Empiezo por el borde más cercano para no cruzar la ventana de ida
        if actual - bajo <= alto - actual:
            angulos = self.rango(bajo, alto)
        else:
            angulos = self.rango(alto, bajo)
        evento("búsqueda local {}°–{}°".format(bajo, alto))
        mejor_angulo, mejor_lux, peor_lux = await self.explorar(angulos)

        if self.hay_direccion(mejor_angulo, mejor_lux, peor_lux):
            en_borde = (mejor_angulo == bajo and bajo > c.SERVO_ANGULO_MIN) or \
                       (mejor_angulo == alto and alto < c.SERVO_ANGULO_MAX)
            if en_borde:
                evento("la luz sigue más allá de {}°: barrido completo".format(mejor_angulo))
                await self.barrido(empezar_por=mejor_angulo)
            else:
                await self.ir_al_maximo(mejor_angulo, mejor_lux)
            return
        await self.quedarse(actual, peor_lux, mejor_lux)

    async def paso_escalada(self):
        """Prueba un paso; devuelve True si con él hubo claramente más luz."""
        c = self.cfg
        actual = self.servo.angulo
        antes = await self.medir_luz()
        if antes is None:
            return False
        nuevo = actual + self.direccion * c.SEGUIDOR_PASO
        if not c.SERVO_ANGULO_MIN <= nuevo <= c.SERVO_ANGULO_MAX:
            self.direccion = -self.direccion           # llegué al tope: pruebo al otro lado
            nuevo = actual + self.direccion * c.SEGUIDOR_PASO
        await self.servo.mover_a(nuevo)
        despues = await self.medir_luz()
        if despues is None or despues <= antes + self.umbral(antes):
            # No mejoró de verdad (o empeoró): vuelvo y la próxima vez pruebo al otro lado.
            # Así, con luz pareja o sombra, la bandeja no camina sola hacia un extremo.
            self.direccion = -self.direccion
            await self.ir_a(actual)
            self.lux_ref = antes
            return False
        await self.ir_a(nuevo)
        self.lux_ref = despues
        return True

    def es_de_noche(self, lux):
        """Noche = oscuridad sostenida NOCHE_RETARDO_S, no una sombra o una mano encima."""
        c = self.cfg
        if lux >= c.NOCHE_ENTRA_LUX:
            self.oscuro_desde = None
            return False
        if self.oscuro_desde is None:
            self.oscuro_desde = ticks_ms()
        return ticks_diff(ticks_ms(), self.oscuro_desde) >= c.NOCHE_RETARDO_S * 1000

    async def tarea(self):
        c, est = self.cfg, self.est
        await self.ir_a(c.ANGULO_AMANECER)
        await self.barrido()
        while True:
            await asyncio.sleep_ms(int(c.CHEQUEO_LUZ_S * 1000))
            if est.pausa:
                continue

            if est.modo == "ahorro":
                # Batería baja: estacionado y sin pulso, para no gastar en el servo
                if self.servo.angulo != c.ANGULO_AMANECER:
                    await self.ir_a(c.ANGULO_AMANECER)
                continue

            if est.modo == "manual":
                objetivo = est.angulo_objetivo
                if objetivo is not None and objetivo != self.servo.angulo:
                    await self.ir_a(objetivo)
                if est.pedir_barrido:
                    est.pedir_barrido = False
                    await self.barrido()
                continue

            lux = est.lux
            if lux is None:
                continue                # sin sensor de luz no hay a quién seguir

            if est.modo == "noche":
                if lux > c.NOCHE_SALE_LUX:
                    self.oscuro_desde = None
                    est.cambiar_modo("auto")
                    await self.barrido()
                continue

            # modo auto
            if self.es_de_noche(lux):
                est.cambiar_modo("noche")
                await self.ir_a(c.ANGULO_AMANECER)
                continue
            if est.pedir_barrido or \
                    ticks_diff(ticks_ms(), self.ultimo_barrido) > c.BARRIDO_CADA_MIN * 60_000:
                est.pedir_barrido = False
                await self.barrido()
                continue

            ahora_lux = await self.medir_luz(1)
            if ahora_lux is None:
                continue

            if self.sin_direccion:
                if self.lux_ref is not None and \
                        ahora_lux > self.lux_ref * (1 + c.CAMBIO_BRUSCO) and \
                        ahora_lux - self.lux_ref >= c.LUX_RUIDO:
                    evento("volvió la luz ({:.0f} → {:.0f} lx): busco cerca".format(
                        self.lux_ref, ahora_lux))
                    await self.busqueda_local()
                elif ticks_diff(ticks_ms(), self.sin_direccion_desde) >= \
                        self.reintento_s * 1000:
                    evento("sigue sin luz clara tras {} s: barrido completo".format(
                        self.reintento_s))
                    self.sin_direccion_desde = ticks_ms()
                    await self.barrido()
                continue                # en sombra no tiene sentido el ajuste fino

            if self.lux_ref is not None and \
                    ahora_lux < self.lux_ref * (1 - c.CAMBIO_BRUSCO) and \
                    self.lux_ref - ahora_lux >= c.LUX_RUIDO:
                evento("la luz cayó de golpe ({:.0f} → {:.0f} lx): busco cerca".format(
                    self.lux_ref, ahora_lux))
                await self.busqueda_local()
                continue

            if ticks_diff(ticks_ms(), self.ultima_escalada) >= self.espera_escalada * 1000:
                mejoro = await self.paso_escalada()
                self.ultima_escalada = ticks_ms()
                if mejoro:
                    self.espera_escalada = c.SEGUIDOR_PERIODO_S
                else:
                    self.espera_escalada = min(self.espera_escalada * 2,
                                               c.SEGUIDOR_PERIODO_MAX_S)
