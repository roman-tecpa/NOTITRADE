import re
from datetime import datetime, time, timedelta
from html import escape
from typing import Optional

from src.models import Alerta, Event
from src.sentiment.anomaly import detectar_anomalia
from src.sentiment.reversal import detectar_reversion
from src.storage.dedup import DedupDB

PALABRAS_NEGATIVAS: list[str] = []
PALABRAS_POSITIVAS: list[str] = []
PALABRAS_POR_EMPRESA: dict = {}
CONFIGURACION_REGLAS: dict = {}


def configurar_motor(configuracion: dict) -> None:
    global PALABRAS_NEGATIVAS, PALABRAS_POSITIVAS, PALABRAS_POR_EMPRESA, CONFIGURACION_REGLAS
    keywords = configuracion.get("keywords") or {}
    globales = keywords.get("globales") or {}
    PALABRAS_NEGATIVAS = [str(palabra) for palabra in (globales.get("negativos") or [])]
    PALABRAS_POSITIVAS = [str(palabra) for palabra in (globales.get("positivos") or [])]
    PALABRAS_POR_EMPRESA = keywords.get("por_empresa") or {}
    CONFIGURACION_REGLAS = configuracion.get("rules") or {}


def _palabras_negativas(empresa: Optional[str] = None) -> list[str]:
    palabras = list(PALABRAS_NEGATIVAS)
    if empresa and empresa in PALABRAS_POR_EMPRESA:
        palabras.extend(PALABRAS_POR_EMPRESA[empresa].get("negativos") or [])
    return palabras


def _palabras_positivas(empresa: Optional[str] = None) -> list[str]:
    palabras = list(PALABRAS_POSITIVAS)
    if empresa and empresa in PALABRAS_POR_EMPRESA:
        palabras.extend(PALABRAS_POR_EMPRESA[empresa].get("positivos") or [])
    return palabras


def _contiene_palabra(texto: str, palabras: list[str]) -> bool:
    for palabra in palabras:
        if not palabra:
            continue
        patron = r"(?<!\w)" + re.escape(palabra) + r"(?!\w)"
        if re.search(patron, texto, re.IGNORECASE):
            return True
    return False


def _hora_comparable(fecha: datetime) -> datetime:
    if fecha.tzinfo is not None:
        return fecha.replace(tzinfo=None)
    return fecha


def evaluar_macro(event: Event, ahora: datetime) -> Optional[Alerta]:
    if event.tipo != "macro" or event.importancia != "alta":
        return None

    reglas = (CONFIGURACION_REGLAS.get("reglas") or {}).get("macro_alta_importancia") or {}
    minutos = int(reglas.get("aviso_antes_minutos") or 30)
    diferencia = _hora_comparable(event.hora_evento) - _hora_comparable(ahora)
    if timedelta(minutes=minutos - 5) < diferencia < timedelta(minutes=minutos + 5):
        return Alerta(
            prioridad=reglas.get("prioridad") or "alta",
            mensaje=(
                f"⚠️ <b>{escape(event.titulo)}</b> en {minutos} min\n"
                f"Hora: {event.hora_evento:%H:%M}\n"
                f"Fuente: {escape(event.fuente)}"
            ),
            silenciar=bool(reglas.get("silenciar", False)),
            identificador=f"macro:{event.id}",
            tipo="macro",
        )
    return None


def evaluar_empresa(event: Event, ahora: datetime) -> Optional[Alerta]:
    if event.tipo != "empresa":
        return None

    reglas = (CONFIGURACION_REGLAS.get("reglas") or {}).get("evento_empresa") or {}
    dias = int(reglas.get("aviso_antes_dias") or 1)
    diferencia = _hora_comparable(event.hora_evento) - _hora_comparable(ahora)
    horas_centro = dias * 24
    if timedelta(hours=horas_centro - 4) < diferencia < timedelta(hours=horas_centro + 4):
        empresa = escape(event.empresa or "Empresa")
        return Alerta(
            prioridad=reglas.get("prioridad") or "media",
            mensaje=(
                f"📅 <b>{empresa}</b>: {escape(event.titulo)}\n"
                f"Fecha: {event.hora_evento:%Y-%m-%d %H:%M}\n"
                f"{escape(event.descripcion[:200])}"
            ),
            silenciar=bool(reglas.get("silenciar", True)),
            identificador=f"empresa:{event.id}",
            empresa=event.empresa,
            tipo="empresa",
        )
    return None


def evaluar_evento_negro(event: Event) -> Optional[Alerta]:
    if event.tipo != "empresa":
        return None

    texto = f"{event.titulo} {event.descripcion}"
    if not _contiene_palabra(texto, _palabras_negativas(event.empresa)):
        return None

    reglas = (CONFIGURACION_REGLAS.get("reglas") or {}).get("evento_negro") or {}
    empresa = escape(event.empresa or "Empresa")
    fuente = escape(event.url or event.fuente)
    return Alerta(
        prioridad=reglas.get("prioridad") or "alta",
        mensaje=(
            f"🚨 <b>Evento negativo: {empresa}</b>\n"
            f"{escape(event.titulo)}\n"
            f"{escape(event.descripcion[:300])}\n"
            f"Fuente: {fuente}\n"
            f"Riesgo: posible caída a corto plazo"
        ),
        silenciar=bool(reglas.get("silenciar", False)),
        identificador=f"negro:{event.id}",
        empresa=event.empresa,
        tipo="empresa",
    )


def evaluar_catalizador_positivo(event: Event) -> Optional[Alerta]:
    if event.tipo != "empresa":
        return None
    texto = f"{event.titulo} {event.descripcion}"
    if _contiene_palabra(texto, _palabras_negativas(event.empresa)):
        return None
    tiene_positivo_global = _contiene_palabra(texto, PALABRAS_POSITIVAS)
    tiene_positivo_empresa = False
    if event.empresa and event.empresa in PALABRAS_POR_EMPRESA:
        tiene_positivo_empresa = _contiene_palabra(
            texto, PALABRAS_POR_EMPRESA[event.empresa].get("positivos") or []
        )
    if not tiene_positivo_global and not tiene_positivo_empresa:
        return None
    if not tiene_positivo_global and (event.sentimiento is None or event.sentimiento < 0.25):
        return None
    if event.sentimiento is not None and event.sentimiento < 0.15:
        return None

    empresa = escape(event.empresa or "Empresa")
    return Alerta(
        prioridad="media",
        mensaje=(
            f"📈 <b>Catalizador positivo: {empresa}</b>\n"
            f"{escape(event.titulo)}\n"
            f"{escape(event.descripcion[:250])}\n"
            f"Fuente: {escape(event.url or event.fuente)}\n"
            f"Lectura: hay catalizador positivo, no es señal de compra"
        ),
        silenciar=True,
        identificador=f"positivo:{event.id}",
        empresa=event.empresa,
        tipo="empresa",
    )


def evaluar_anomalia_social(
    event: Event,
    historial: list[Event],
    ahora: Optional[datetime] = None,
    promedio_historico: float = 0.0,
) -> Optional[Alerta]:
    if event.tipo != "social" or not event.empresa:
        return None

    ahora = ahora or datetime.now()
    reglas = (CONFIGURACION_REGLAS.get("reglas") or {}).get("anomalia_social") or {}
    ventana_minutos = int(reglas.get("ventana_minutos") or 60)
    umbral_volumen = float(reglas.get("umbral_volumen") or 3.0)
    umbral_sentimiento = float(reglas.get("umbral_sentimiento") or -0.3)

    ventana = [
        elemento
        for elemento in historial
        if elemento.empresa == event.empresa
        and elemento.tipo == "social"
        and _hora_comparable(elemento.hora_evento) > _hora_comparable(ahora) - timedelta(minutes=ventana_minutos)
    ]
    if event.id not in {elemento.id for elemento in ventana}:
        ventana.append(event)

    promedio_ventana = promedio_historico * (ventana_minutos / 60) if promedio_historico else 0.0
    if not detectar_anomalia(
        event.empresa,
        ventana,
        promedio_ventana,
        umbral_volumen=umbral_volumen,
        umbral_sentimiento=umbral_sentimiento,
    ):
        return None

    sentimientos = [elemento.sentimiento for elemento in ventana if elemento.sentimiento is not None]
    sentimiento_promedio = sum(sentimientos) / len(sentimientos) if sentimientos else 0.0
    empresa = escape(event.empresa)
    marca_hora = _hora_comparable(ahora).strftime("%Y%m%d%H")
    return Alerta(
        prioridad=reglas.get("prioridad") or "alta",
        mensaje=(
            f"⚠️ <b>Alerta de sentimiento social: {empresa}</b>\n"
            f"Volumen de discusión: {len(ventana)} menciones\n"
            f"Sentimiento promedio: {sentimiento_promedio:.2f}\n"
            f"Ejemplo: {escape(event.titulo)}\n"
            f"Riesgo: posible volatilidad a corto plazo"
        ),
        silenciar=bool(reglas.get("silenciar", False)),
        identificador=f"anomalia:{event.empresa}:{marca_hora}",
        empresa=event.empresa,
        tipo="social",
    )


def evaluar_reversion(
    empresa: str,
    historial: list[Event],
    ahora: Optional[datetime] = None,
) -> Optional[Alerta]:
    ahora = ahora or datetime.now()
    reglas = (CONFIGURACION_REGLAS.get("reglas") or {}).get("posible_reversion") or {}
    mejora = float(reglas.get("mejora_sentimiento_minima") or 0.15)

    if not detectar_reversion(
        empresa,
        historial,
        ahora=ahora,
        palabras_negativas=_palabras_negativas(empresa),
        mejora_minima=mejora,
    ):
        return None

    ventana_7d = [
        evento
        for evento in historial
        if evento.empresa == empresa
        and evento.sentimiento is not None
        and _hora_comparable(evento.hora_evento) > _hora_comparable(ahora) - timedelta(days=7)
    ]
    ventana_24h = [
        evento
        for evento in ventana_7d
        if _hora_comparable(evento.hora_evento) > _hora_comparable(ahora) - timedelta(hours=24)
    ]
    sentimiento_7d = sum(evento.sentimiento for evento in ventana_7d) / len(ventana_7d)
    sentimiento_24h = sum(evento.sentimiento for evento in ventana_24h) / len(ventana_24h)
    marca_dia = _hora_comparable(ahora).strftime("%Y%m%d")

    return Alerta(
        prioridad=reglas.get("prioridad") or "media",
        mensaje=(
            f"🔄 <b>Posible reversión: {escape(empresa)}</b>\n"
            f"Sentimiento 7d: {sentimiento_7d:.2f} → 24h: {sentimiento_24h:.2f}\n"
            f"Señal: desaceleración de sentimiento negativo\n"
            f"Riesgo: especulativo, no es señal de compra"
        ),
        silenciar=bool(reglas.get("silenciar", True)),
        identificador=f"reversion:{empresa}:{marca_dia}",
        empresa=empresa,
        tipo="social",
    )


def _parsear_hora(valor: str) -> time:
    horas, minutos = valor.split(":")
    return time(int(horas), int(minutos))


def en_ventana_silencio(ahora: datetime, configuracion_reglas: Optional[dict] = None) -> bool:
    reglas = configuracion_reglas or CONFIGURACION_REGLAS
    silencio = reglas.get("silencio_nocturno") or {}
    if not silencio.get("activo", True):
        return False

    inicio = _parsear_hora(str(silencio.get("inicio") or "23:00"))
    fin = _parsear_hora(str(silencio.get("fin") or "07:00"))
    hora_actual = _hora_comparable(ahora).time()

    if inicio <= fin:
        return inicio <= hora_actual < fin
    return hora_actual >= inicio or hora_actual < fin


def debe_enviar(
    event: Event,
    db: DedupDB,
    ahora: Optional[datetime] = None,
    alerta: Optional[Alerta] = None,
    ventana_horas: int = 24,
) -> bool:
    ahora = ahora or datetime.now()
    identificador = alerta.identificador if alerta and alerta.identificador else event.id
    if db.existe(identificador, ventana_horas=ventana_horas):
        return False

    prioridad = alerta.prioridad if alerta else event.importancia
    silencio = CONFIGURACION_REGLAS.get("silencio_nocturno") or {}
    if en_ventana_silencio(ahora) and prioridad != "alta":
        if not silencio.get("excepcion_prioridad_alta", True) or prioridad != "alta":
            return False
    return True


def detectar_alertas(
    evento: Event,
    ahora: datetime,
    historial: list[Event],
    promedio_historico: float = 0.0,
) -> list[Alerta]:
    candidatas: list[Optional[Alerta]] = [
        evaluar_macro(evento, ahora),
        evaluar_empresa(evento, ahora),
        evaluar_evento_negro(evento),
        evaluar_catalizador_positivo(evento),
        evaluar_anomalia_social(evento, historial, ahora, promedio_historico),
    ]
    return [alerta for alerta in candidatas if alerta]


def evaluar_todas(
    event: Event,
    ahora: datetime,
    db: DedupDB,
    historial: list[Event],
    promedio_historico: float = 0.0,
) -> list[Alerta]:
    ventana_horas = int((CONFIGURACION_REGLAS.get("deduplicacion") or {}).get("ventana_horas") or 24)
    return [
        alerta
        for alerta in detectar_alertas(event, ahora, historial, promedio_historico)
        if debe_enviar(event, db, ahora, alerta, ventana_horas)
    ]
