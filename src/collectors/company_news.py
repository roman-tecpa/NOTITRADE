import hashlib
import logging
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Optional
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import feedparser

from src.collectors import aparece_nombre, limpiar_html
from src.models import Event
from src.sentiment.analyzer import analizar_sentimiento, configurar_palabras_clave

registro = logging.getLogger(__name__)
CABECERA_FEED = "Mozilla/5.0 (compatible; market-alerts/1.0)"


def _identificador(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:24]


def _zona(nombre_zona: str) -> ZoneInfo:
    try:
        return ZoneInfo(nombre_zona)
    except Exception:
        return ZoneInfo("America/Mexico_City")


def _nombres_empresa(empresa: dict) -> list[str]:
    nombres = [empresa.get("nombre") or ""]
    nombres.extend(empresa.get("aliases") or [])
    ticker = str(empresa.get("ticker") or "")
    if ticker and len(ticker) >= 3 and "." not in ticker:
        nombres.append(ticker)
    return [nombre for nombre in nombres if nombre]


def _empresa_en_texto(texto: str, empresas: list[dict]) -> Optional[dict]:
    for empresa in empresas:
        if not empresa.get("monitorear_noticias", True):
            continue
        for nombre in _nombres_empresa(empresa):
            if aparece_nombre(nombre, texto):
                return empresa
    return None


def _hora_entrada(entrada, zona: ZoneInfo) -> datetime:
    for campo in ("published", "updated"):
        valor = entrada.get(campo)
        if not valor:
            continue
        try:
            fecha = parsedate_to_datetime(valor)
            if fecha.tzinfo is None:
                return fecha.replace(tzinfo=zona)
            return fecha.astimezone(zona)
        except (TypeError, ValueError, OverflowError):
            continue
    if entrada.get("published_parsed"):
        try:
            return datetime(*entrada.published_parsed[:6], tzinfo=ZoneInfo("UTC")).astimezone(zona)
        except Exception:
            pass
    return datetime.now(zona)


def _importancia(texto: str, sentimiento: Optional[float], palabras_negativas: list[str]) -> str:
    texto_minusculas = texto.lower()
    if any(palabra.lower() in texto_minusculas for palabra in palabras_negativas):
        return "alta"
    if sentimiento is not None and sentimiento <= -0.3:
        return "alta"
    if sentimiento is not None and abs(sentimiento) >= 0.2:
        return "media"
    return "baja"


def _feeds_empresa(empresa: dict) -> list[str]:
    feeds = []
    ticker = empresa.get("ticker")
    if ticker:
        feeds.append(
            f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={quote_plus(str(ticker))}&region=US&lang=en-US"
        )
    consulta = quote_plus(f"\"{empresa.get('nombre') or ''}\"")
    if empresa.get("nombre"):
        feeds.append(f"https://news.google.com/rss/search?q={consulta}&hl=es-419&gl=MX&ceid=MX:es-419")
    return feeds


def _leer_feed(url: str) -> list:
    try:
        resultado = feedparser.parse(url, agent=CABECERA_FEED)
        if getattr(resultado, "bozo", False) and not resultado.entries:
            registro.warning("Feed con error: %s", url)
        return list(resultado.entries or [])[:20]
    except Exception as error:
        registro.warning("No se pudo leer el feed %s: %s", url, error)
        return []


def recolectar(configuracion: dict) -> list[Event]:
    zona = _zona(configuracion.get("zona_horaria", "America/Mexico_City"))
    empresas = configuracion["watchlist"].get("empresas") or []
    configurar_palabras_clave(configuracion.get("keywords") or {})
    palabras_negativas = list((configuracion.get("keywords") or {}).get("globales", {}).get("negativos") or [])
    for extra in ((configuracion.get("keywords") or {}).get("por_empresa") or {}).values():
        palabras_negativas.extend(extra.get("negativos") or [])

    urls = list(configuracion["sources"].get("noticias", {}).get("feeds_rss") or [])
    for empresa in empresas:
        if empresa.get("monitorear_noticias", True):
            urls.extend(_feeds_empresa(empresa))

    vistos: set[str] = set()
    eventos: list[Event] = []
    ahora = datetime.now(zona)
    limite_reciente = ahora - timedelta(hours=48)

    for url in urls:
        for entrada in _leer_feed(url):
            try:
                titulo = limpiar_html(str(entrada.get("title") or "")).strip()
                descripcion = limpiar_html(str(entrada.get("summary") or entrada.get("description") or "")).strip()
                enlace = entrada.get("link")
                if not titulo:
                    continue
                texto = f"{titulo} {descripcion}"
                empresa = _empresa_en_texto(texto, empresas)
                if empresa is None:
                    continue

                hora_evento = _hora_entrada(entrada, zona)
                if hora_evento < limite_reciente:
                    continue
                sentimiento = analizar_sentimiento(texto, empresa.get("nombre"))
                identificador = _identificador(f"empresa|{empresa.get('nombre')}|{titulo}|{enlace}")
                if identificador in vistos:
                    continue
                vistos.add(identificador)

                eventos.append(
                    Event(
                        id=identificador,
                        tipo="empresa",
                        empresa=empresa.get("nombre"),
                        titulo=titulo,
                        descripcion=descripcion[:500],
                        hora_evento=hora_evento,
                        importancia=_importancia(texto, sentimiento, palabras_negativas),
                        sentimiento=sentimiento,
                        fuente="rss",
                        url=enlace,
                        metadata={"feed": url},
                    )
                )
            except Exception as error:
                registro.warning("No se pudo normalizar una noticia: %s", error)

    registro.info("Noticias de empresas: %s eventos", len(eventos))
    return eventos


def collect(configuracion: dict | None = None) -> list[Event]:
    if configuracion is None:
        from src.config_loader import cargar_configuracion

        configuracion = cargar_configuracion()
    return recolectar(configuracion)
