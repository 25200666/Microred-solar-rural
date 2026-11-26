# config.py — todo lo que se puede ajustar sin tocar la lógica del programa.
#
# Las claves (Wi-Fi y Adafruit IO) NO van aquí: van en secretos.py, que no se
# sube al repositorio. Ver secretos_ejemplo.py.

# ---------------------------------------------------------------- nube (MQTT)
MQTT_HOST = "io.adafruit.com"
MQTT_PUERTO = 1883
MQTT_USUARIO = "Paul_Horna_Esan"
MQTT_ID = "microrred-pico2w"
MQTT_KEEPALIVE_S = 120
MQTT_TIMEOUT_S = 5               # límite para conectar y enviar
PREFIJO = MQTT_USUARIO + "/feeds/"     # tema = PREFIJO + nombre del feed

# El plan gratis de Adafruit IO acepta 30 mensajes por minuto. Con 9 feeds cada
# 30 s son 18 por minuto: queda margen para las alertas. No bajar de 30.
PERIODO_PUBLICACION_S = 30
PERIODO_AHORRO_S = 60            # cuando la batería está baja, publico menos seguido

# Feeds del tablero «Microred Solar Rural» (los 7 primeros ya están creados)
FEED_VOLTAJE_PANEL = "voltaje-panel"
FEED_CORRIENTE_PANEL = "corriente-panel"
FEED_POTENCIA_PANEL = "potencia-panel"
FEED_VOLTAJE_BATERIA = "voltaje-bateria"
FEED_CORRIENTE_BATERIA = "corriente-bateria"
FEED_IRRADIANCIA = "irradiancia-lux"
FEED_ALERTA_BATERIA = "alerta-bateria"
# Extras: ocupan 2 de los 3 cupos que quedan en el plan gratis (máximo 10 feeds).
# Poner False si esos cupos se usan para otra cosa.
PUBLICAR_EXTRAS = True
FEED_ENERGIA = "energia-generada"
FEED_ANGULO = "angulo-servo"
# Órdenes remotas (cupo 10): auto, manual, barrido, reto, estado, o un ángulo 0–180
FEED_COMANDO = "comando"

ZONA_HORARIA_H = -5              # Lima: para reiniciar la energía del día a medianoche

# ---------------------------------------------------------------- pines y bus I2C
I2C_ID = 0
I2C_SDA = 4                      # GP4, pin físico 6
I2C_SCL = 5                      # GP5, pin físico 7
I2C_FREQ = 100_000               # 100 kHz: aguanta bien los jumpers largos del protoboard
SERVO_PIN = 15                   # GP15, pin físico 20

# ---------------------------------------------------------------- sensores
DIR_INA_PANEL = 0x41             # puente A0 soldado
DIR_INA_BATERIA = 0x40           # dirección de fábrica
DIR_BH1750 = 0x23                # pin ADDR a GND o al aire

SHUNT_OHM = 0.1                  # resistencia R100 de los módulos INA219
# Panel de 10 × 6 cm: unos 6 V y menos de 200 mA → ganancia /1 (±40 mV = ±400 mA)
GANANCIA_INA_PANEL = 1
# Batería: el TP4056 carga hasta 1 A y el servo pica unos 650 mA → /8 (±3,2 A)
GANANCIA_INA_BATERIA = 8
# Si al cargar la corriente de batería sale negativa, el INA219 quedó al revés: poner True.
INVERTIR_CORRIENTE_BATERIA = False

# Corrección contra un multímetro: valor_real = valor_leído × factor + offset
FACTOR_V_PANEL, OFFSET_V_PANEL = 1.0, 0.0
FACTOR_MA_PANEL, OFFSET_MA_PANEL = 1.0, 0.0
FACTOR_V_BATERIA, OFFSET_V_BATERIA = 1.0, 0.0
FACTOR_MA_BATERIA, OFFSET_MA_BATERIA = 1.0, 0.0
FACTOR_LUX = 1.0

BH1750_MTREG = 31                # rango hasta ~121 000 lx (sol directo)

PERIODO_SENSORES_MS = 1000
ALFA_SUAVIZADO = 0.3             # media móvil: 0 = no cambia nunca, 1 = sin suavizar
FALLOS_PARA_AVISAR = 3           # lecturas fallidas seguidas antes de dar el sensor por caído

# ---------------------------------------------------------------- servo y seguidor
SERVO_PULSO_MIN_US = 500
SERVO_PULSO_MAX_US = 2400
SERVO_ANGULO_MIN = 0
SERVO_ANGULO_MAX = 180
SERVO_INVERTIR = False           # True si 0° queda al oeste en vez de al este
SOLTAR_SERVO = True              # cortar el pulso al llegar (ahorra batería, no zumba)

ANGULO_AMANECER = 30             # dónde espera la bandeja de noche (mirando al este)
CHEQUEO_LUZ_S = 1                # cada cuánto miro si la luz cambió de golpe
CAMBIO_BRUSCO = 0.40             # caída de luz que dispara un barrido inmediato (40 %)
BUSQUEDA_LOCAL_GRADOS = 40       # al caer la luz, busco solo ±40° alrededor
REINTENTO_SIN_LUZ_S = 10         # si sigue sin luz clara, barrido completo a los 10 s
SEGUIDOR_PERIODO_S = 5           # ajuste fino: prueba un paso cada 5 s...
SEGUIDOR_PERIODO_MAX_S = 30      # ...y si no mejora, cada vez menos seguido, hasta 30 s
SEGUIDOR_PASO = 5                # grados por paso de búsqueda
SEGUIDOR_BANDA_MUERTA = 0.03     # cambio de luz menor al 3 % = ruido, no se reacciona
LUX_RUIDO = 15                   # diferencias menores a 15 lx son ruido, no se reacciona
CONTRASTE_MIN = 0.25             # el barrido se mueve solo si el mejor ángulo supera al peor en 25 %
BARRIDO_CADA_MIN = 15            # barrido completo para no quedarse en un máximo falso
BARRIDO_PASO = 10
NOCHE_ENTRA_LUX = 50             # bajo esto es de noche...
NOCHE_SALE_LUX = 80              # ...y sobre esto amaneció (histéresis)
NOCHE_RETARDO_S = 120            # oscuridad sostenida para pasar a noche (no una sombra)

# ---------------------------------------------------------------- alertas
BATERIA_BAJA_V = 3.30            # descarga profunda de una 18650
BATERIA_BAJA_SALE_V = 3.50
BATERIA_CRITICA_V = 3.00
BATERIA_CRITICA_SALE_V = 3.40
ALERTA_RETARDO_S = 10            # la condición tiene que durar esto para disparar
CRITICA_REPETIR_MIN = 5

PANEL_LUZ_FUERTE_LUX = 10_000
PANEL_SIN_TENSION_V = 2.0
PANEL_RECUPERADO_V = 3.0
PANEL_RETARDO_S = 30

# ---------------------------------------------------------------- reto de arquitectura
RETO_AL_ARRANCAR = False
RETO_N = 200                     # repeticiones por prueba
RETO_CONSUMO_S = 10              # segundos de medición de corriente en reposo y en cálculo
RETO_GUARDAR_CSV = True          # además de imprimirlo, lo guarda en reto_<arq>.csv

# ---------------------------------------------------------------- vigilante
# El watchdog reinicia la placa si el programa se cuelga más de WDT_MS. Una vez
# encendido NO se puede apagar: si se detiene el programa desde Thonny, la placa
# se reinicia sola a los 8 s. Dejarlo en False mientras se programa y ponerlo en
# True para la demo y el uso en campo.
USAR_WDT = False
WDT_MS = 8000
