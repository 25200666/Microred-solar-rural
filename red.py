# red.py — tarea de comunicación: Wi-Fi, hora por internet y MQTT con Adafruit IO.
#
#   • Conecta el Wi-Fi sin bloquear: consulta el estado y suelta el turno mientras
#     espera, así el seguidor y los sensores siguen funcionando.
#   • Si se cae el Wi-Fi o el broker, reintenta con espera creciente (2, 4, 8 … 60 s).
#   • Publica cada feed en su tema PREFIJO + feed. Adafruit IO actualiza el tablero solo.
#   • Escucha el feed «comando» para las órdenes remotas.
#
# Lo único que bloquea es el connect() de umqtt.simple (DNS + TCP), unos cientos de ms
# con buena señal y como mucho MQTT_TIMEOUT_S. Los envíos también llevan ese límite.
# Si aun así algo se colgara, el watchdog (USAR_WDT) reinicia la placa.

import asyncio
import network
from time import ticks_ms, ticks_diff
from umqtt.simple import MQTTClient

from estado import evento

_ESTADOS_WIFI = {
    network.STAT_WRONG_PASSWORD: "clave incorrecta",
    network.STAT_NO_AP_FOUND: "no encuentro la red",
    network.STAT_CONNECT_FAIL: "falló la conexión",
}

LIMITE_MENSAJES_MIN = 28     # Adafruit IO gratis: 30 por minuto; dejo 2 de margen
REINTENTO_HORA_MIN = 5       # sin hora de internet, reintento NTP cada 5 minutos


class Red:
    def __init__(self, cfg, est, secretos):
        self.cfg = cfg
        self.est = est
        self.secretos = secretos
        self.wlan = network.WLAN(network.STA_IF)
        self.mqtt = None
        self.hora_ok = False
        self.ultimo_intento_hora = ticks_ms()
        self.ultimo_envio = None
        self.ultimo_trafico = ticks_ms()
        self.ventana_desde = ticks_ms()
        self.mensajes_ventana = 0

    def tema(self, feed):
        return (self.cfg.PREFIJO + feed).encode()

    # --- Wi-Fi ------------------------------------------------------------------

    async def conectar_wifi(self):
        try:
            network.country("PE")
            network.hostname("microrred")
        except (AttributeError, ValueError):
            pass
        self.wlan.active(True)
        try:
            self.wlan.config(pm=network.WLAN.PM_NONE)   # sin ahorro de radio: menos cortes
        except (AttributeError, ValueError):
            pass
        evento("conectando a Wi-Fi '{}'...".format(self.secretos.WIFI_SSID))
        self.wlan.connect(self.secretos.WIFI_SSID, self.secretos.WIFI_CLAVE)
        for _ in range(40):                              # hasta 20 s
            estado = self.wlan.status()
            if estado == network.STAT_GOT_IP:
                evento("Wi-Fi conectado, IP {}".format(self.wlan.ifconfig()[0]))
                return True
            if estado in _ESTADOS_WIFI:
                evento("Wi-Fi: " + _ESTADOS_WIFI[estado])
                break
            await asyncio.sleep_ms(500)
        self.wlan.disconnect()
        return False

    def sincronizar_hora(self):
        """Hora UTC por NTP; sirve para reiniciar la energía del día a medianoche."""
        self.ultimo_intento_hora = ticks_ms()
        try:
            import ntptime
            ntptime.settime()
            self.hora_ok = True
            evento("hora sincronizada por internet")
        except Exception as e:
            # Pasa a veces justo al conectar (el DNS del celular aún no responde)
            evento("NTP falló ({}), reintento en {} min".format(e, REINTENTO_HORA_MIN))

    # --- MQTT -------------------------------------------------------------------

    def conectar_mqtt(self):
        c = self.cfg
        conexion = MQTTClient(c.MQTT_ID, c.MQTT_HOST, port=c.MQTT_PUERTO,
                             user=c.MQTT_USUARIO, password=self.secretos.AIO_KEY,
                             keepalive=c.MQTT_KEEPALIVE_S)
        conexion.set_callback(self.al_recibir)
        conexion.connect(timeout=c.MQTT_TIMEOUT_S)
        self.mqtt = conexion
        conexion.subscribe(self.tema(c.FEED_COMANDO))
        # Adafruit IO avisa por estos temas si rechaza algo (feed inexistente, exceso de mensajes)
        conexion.subscribe((c.MQTT_USUARIO + "/errors").encode())
        conexion.subscribe((c.MQTT_USUARIO + "/throttle").encode())
        self.ultimo_trafico = ticks_ms()
        evento("MQTT conectado a {}".format(c.MQTT_HOST))

    def cerrar_mqtt(self):
        if self.mqtt:
            try:
                self.mqtt.sock.close()
            except Exception:
                pass
        self.mqtt = None

    def al_recibir(self, tema, mensaje):
        """Órdenes remotas desde el feed «comando» del tablero."""
        tema = tema.decode()
        texto = mensaje.decode().strip().lower()
        if not tema.endswith("/" + self.cfg.FEED_COMANDO):
            evento("Adafruit IO avisa: " + mensaje.decode())
            return
        est = self.est
        evento("orden recibida: '{}'".format(texto))
        if texto in ("auto", "manual"):
            est.cambiar_modo(texto)
        elif texto == "barrido":
            est.pedir_barrido = True
        elif texto == "reto":
            est.pedir_reto = True
        elif texto == "estado":
            est.publicar_ya = True
        else:
            try:
                angulo = int(float(texto))
            except ValueError:
                evento("orden desconocida: '{}'".format(texto))
                return
            est.angulo_objetivo = max(self.cfg.SERVO_ANGULO_MIN,
                                      min(self.cfg.SERVO_ANGULO_MAX, angulo))
            est.cambiar_modo("manual")

    def _cabe(self, cantidad):
        """Control del límite de mensajes por minuto de Adafruit IO."""
        ahora = ticks_ms()
        if ticks_diff(ahora, self.ventana_desde) >= 60_000:
            self.ventana_desde, self.mensajes_ventana = ahora, 0
        if self.mensajes_ventana + cantidad > LIMITE_MENSAJES_MIN:
            return False
        self.mensajes_ventana += cantidad
        return True

    def _enviar(self, datos):
        if not self._cabe(len(datos)):
            evento("omito un envío para no pasar 30 mensajes/min de Adafruit IO")
            return
        for feed, valor in datos:
            self.mqtt.publish(self.tema(feed), valor.encode())
        self.ultimo_trafico = ticks_ms()

    def publicar_alerta(self):
        self._enviar([(self.cfg.FEED_ALERTA_BATERIA, str(self.est.alerta_bateria))])

    def publicar_todo(self):
        est, c = self.est, self.cfg
        datos = []
        # Un sensor caído no publica: mejor un hueco en la gráfica que un 0 falso
        if est.sensor_ok["panel"] and est.panel_v is not None:
            datos.append((c.FEED_VOLTAJE_PANEL, "{:.3f}".format(est.panel_v)))
            datos.append((c.FEED_CORRIENTE_PANEL, "{:.1f}".format(est.panel_ma)))
            datos.append((c.FEED_POTENCIA_PANEL, "{:.1f}".format(est.panel_mw)))
        if est.sensor_ok["bateria"] and est.bat_v is not None:
            datos.append((c.FEED_VOLTAJE_BATERIA, "{:.3f}".format(est.bat_v)))
            datos.append((c.FEED_CORRIENTE_BATERIA, "{:.1f}".format(est.bat_ma)))
        if est.sensor_ok["luz"] and est.lux is not None:
            datos.append((c.FEED_IRRADIANCIA, "{:.0f}".format(est.lux)))
        datos.append((c.FEED_ALERTA_BATERIA, str(est.alerta_bateria)))
        if c.PUBLICAR_EXTRAS:
            datos.append((c.FEED_ENERGIA, "{:.4f}".format(est.energia_gen_wh)))
            if est.angulo is not None:
                datos.append((c.FEED_ANGULO, str(est.angulo)))
        self._enviar(datos)
        self.ultimo_envio = ticks_ms()

    # --- tarea ------------------------------------------------------------------

    async def tarea(self):
        espera = 2
        while True:
            try:
                if not self.wlan.isconnected():
                    self.est.wifi_ok = self.est.mqtt_ok = False
                    self.cerrar_mqtt()
                    if not await self.conectar_wifi():
                        raise OSError("sin Wi-Fi")
                    self.est.wifi_ok = True
                    if not self.hora_ok:
                        self.sincronizar_hora()
                if self.mqtt is None:
                    self.conectar_mqtt()
                    self.est.mqtt_ok = True
                    self.ultimo_envio = None        # publicar apenas conecta
                espera = 2
                await self.bucle_conectado()
            except OSError as e:
                evento("red: {} — reintento en {} s".format(e, espera))
                self.cerrar_mqtt()
                self.est.mqtt_ok = False
            await asyncio.sleep(espera)
            espera = min(espera * 2, 60)

    async def bucle_conectado(self):
        est, c = self.est, self.cfg
        while self.wlan.isconnected():
            self.mqtt.check_msg()            # no bloquea: procesa órdenes si llegaron
            # check_msg deja el socket sin límite de tiempo: se lo vuelvo a poner para
            # que un envío con la red colgada falle en segundos y no trabe todo
            self.mqtt.sock.settimeout(c.MQTT_TIMEOUT_S)
            if not est.pausa:
                periodo = c.PERIODO_AHORRO_S if est.modo == "ahorro" else c.PERIODO_PUBLICACION_S
                if est.publicar_alerta:
                    est.publicar_alerta = False
                    self.publicar_alerta()
                if est.publicar_ya or self.ultimo_envio is None or \
                        ticks_diff(ticks_ms(), self.ultimo_envio) >= periodo * 1000:
                    est.publicar_ya = False
                    self.publicar_todo()
            if not self.hora_ok and \
                    ticks_diff(ticks_ms(), self.ultimo_intento_hora) >= REINTENTO_HORA_MIN * 60_000:
                self.sincronizar_hora()
            if ticks_diff(ticks_ms(), self.ultimo_trafico) >= c.MQTT_KEEPALIVE_S * 500:
                self.mqtt.ping()             # mantiene viva la sesión con el broker
                self.ultimo_trafico = ticks_ms()
            await asyncio.sleep_ms(200)
        raise OSError("se cayó el Wi-Fi")
