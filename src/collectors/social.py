import hashlib
import logging
import os
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

import feedparser

from src.collectors import aparece_nombre, limpiar_html, obtener_con_reintentos
from src.models import Event
from src.sentiment.analyzer import analizar_sentimiento, configurar_palabras_clave

registro = logging.getLogger(__name__)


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
        if not empresa.get("monitorear_social", True):
            continue
        for nombre in _nombres_empresa(empresa):
            if aparece_nombre(nombre, texto):
                return empresa
    return None


def _evento_social(
    empresa: dict,
    titulo: str,
    descripcion: str,
    hora_evento: datetime,
    url: Optional[str],
    fuente: str,
    metadata: dict,
) -> Event:
    texto = f"{titulo} {descripcion}"
    sentimiento = analizar_sentimiento(texto, empresa.get("nombre"))
    importancia = "alta" if sentimiento <= -0.3 else "media" if abs(sentimiento) >= 0.2 else "baja"
    identificador = _identificador(f"social|{fuente}|{empresa.get('nombre')}|{titulo}|{url}")
    return Event(
        id=identificador,
        tipo="social",
        empresa=empresa.get("nombre"),
        titulo=titulo[:240],
        descripcion=descripcion[:500],
        hora_evento=hora_evento,
        importancia=importancia,
        sentimiento=sentimiento,
        fuente=fuente,
        url=url,
        metadata=metadata,
    )


def _recolectar_reddit_praw(configuracion: dict, zona: ZoneInfo) -> list[Event]:
    identificador_cliente = os.getenv("REDDIT_CLIENT_ID", "").strip()
    secreto_cliente = os.getenv("REDDIT_CLIENT_SECRET", "").strip()
    if not identificador_cliente or not secreto_cliente:
        return []
    if identificador_cliente.startswith("tu_"):
        return []

    try:
        import praw
    except ImportError:
        registro.warning("PRAW no está instalado; se usará el JSON público de Reddit")
        return []

    reddit_configuracion = configuracion["sources"]["social"].get("reddit") or {}
    empresas = configuracion["watchlist"].get("empresas") or []
    agente = os.getenv("REDDIT_USER_AGENT", "market-alerts/1.0")

    try:
        cliente = praw.Reddit(
            client_id=identificador_cliente,
            client_secret=secreto_cliente,
            user_agent=agente,
        )
        cliente.read_only = True
    except Exception as error:
        registro.warning("No se pudo iniciar PRAW: %s", error)
        return []

    eventos: list[Event] = []
    limite = int(reddit_configuracion.get("limite_posts") or 50)

    for subreddit in reddit_configuracion.get("subreddits") or []:
        try:
            for publicacion in cliente.subreddit(subreddit).new(limit=limite):
                titulo = publicacion.title or ""
                descripcion = publicacion.selftext or ""
                empresa = _empresa_en_texto(f"{titulo} {descripcion}", empresas)
                if empresa is None:
                    continue
                hora_evento = datetime.fromtimestamp(publicacion.created_utc, tz=zona)
                eventos.append(
                    _evento_social(
                        empresa=empresa,
                        titulo=titulo,
                        descripcion=descripcion,
                        hora_evento=hora_evento,
                        url=f"https://www.reddit.com{publicacion.permalink}",
                        fuente="reddit",
                        metadata={"subreddit": subreddit, "puntaje": publicacion.score},
                    )
                )
        except Exception as error:
            registro.warning("Error leyendo r/%s con PRAW: %s", subreddit, error)

    return eventos


def _recolectar_reddit_json(configuracion: dict, zona: ZoneInfo) -> list[Event]:
    reddit_configuracion = configuracion["sources"]["social"].get("reddit") or {}
    empresas = configuracion["watchlist"].get("empresas") or []
    limite = int(reddit_configuracion.get("limite_posts") or 50)
    agente = os.getenv(
        "REDDIT_USER_AGENT",
        "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 market-alerts/1.0",
    )
    eventos: list[Event] = []

    for subreddit in reddit_configuracion.get("subreddits") or []:
        url = f"https://www.reddit.com/r/{subreddit}/new.json?limit={limite}"
        respuesta = obtener_con_reintentos(url, intentos=1, cabeceras={"User-Agent": agente})
        if respuesta is None:
            url_alternativa = f"https://old.reddit.com/r/{subreddit}/new.json?limit={limite}"
            respuesta = obtener_con_reintentos(
                url_alternativa, intentos=1, cabeceras={"User-Agent": agente}
            )
        if respuesta is None:
            continue
        try:
            datos = respuesta.json()
            publicaciones = datos.get("data", {}).get("children") or []
        except ValueError as error:
            registro.warning("Reddit no devolvió JSON para r/%s: %s", subreddit, error)
            continue

        for publicacion in publicaciones:
            try:
                cuerpo = publicacion.get("data") or {}
                titulo = str(cuerpo.get("title") or "")
                descripcion = str(cuerpo.get("selftext") or "")
                empresa = _empresa_en_texto(f"{titulo} {descripcion}", empresas)
                if empresa is None:
                    continue
                creado = cuerpo.get("created_utc")
                hora_evento = datetime.fromtimestamp(float(creado), tz=zona) if creado else datetime.now(zona)
                enlace = cuerpo.get("permalink")
                url_publicacion = f"https://www.reddit.com{enlace}" if enlace else cuerpo.get("url")
                eventos.append(
                    _evento_social(
                        empresa=empresa,
                        titulo=titulo,
                        descripcion=descripcion,
                        hora_evento=hora_evento,
                        url=url_publicacion,
                        fuente="reddit",
                        metadata={"subreddit": subreddit, "puntaje": cuerpo.get("score")},
                    )
                )
            except Exception as error:
                registro.warning("No se pudo normalizar un post de Reddit: %s", error)

    return eventos


def _recolectar_reddit_rss(configuracion: dict, zona: ZoneInfo) -> list[Event]:
    reddit_configuracion = configuracion["sources"]["social"].get("reddit") or {}
    empresas = configuracion["watchlist"].get("empresas") or []
    agente = os.getenv(
        "REDDIT_USER_AGENT",
        "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 market-alerts/1.0",
    )
    eventos: list[Event] = []

    for subreddit in reddit_configuracion.get("subreddits") or []:
        url = f"https://www.reddit.com/r/{subreddit}/new/.rss"
        try:
            resultado = feedparser.parse(url, agent=agente)
            entradas = list(resultado.entries or [])
        except Exception as error:
            registro.warning("No se pudo leer el RSS de r/%s: %s", subreddit, error)
            continue

        if not entradas:
            registro.warning("Reddit RSS vacío o bloqueado para r/%s", subreddit)
            continue

        for entrada in entradas:
            try:
                titulo = limpiar_html(str(entrada.get("title") or ""))
                descripcion = limpiar_html(str(entrada.get("summary") or ""))
                empresa = _empresa_en_texto(f"{titulo} {descripcion}", empresas)
                if empresa is None:
                    continue
                hora_evento = datetime.now(zona)
                if entrada.get("published_parsed"):
                    hora_evento = datetime(*entrada.published_parsed[:6], tzinfo=ZoneInfo("UTC")).astimezone(zona)
                eventos.append(
                    _evento_social(
                        empresa=empresa,
                        titulo=titulo,
                        descripcion=descripcion,
                        hora_evento=hora_evento,
                        url=entrada.get("link"),
                        fuente="reddit",
                        metadata={"subreddit": subreddit},
                    )
                )
            except Exception as error:
                registro.warning("No se pudo normalizar un RSS de Reddit: %s", error)

    return eventos


def recolectar(configuracion: dict) -> list[Event]:
    zona = _zona(configuracion.get("zona_horaria", "America/Mexico_City"))
    configurar_palabras_clave(configuracion.get("keywords") or {})
    social = configuracion["sources"].get("social") or {}

    if social.get("twitter", {}).get("habilitado"):
        registro.info("Twitter está marcado como habilitado, pero no hay collector activo en Termux")
    if social.get("tiktok", {}).get("habilitado"):
        registro.info("TikTok está marcado como habilitado, pero no hay collector activo en Termux")

    try:
        eventos = _recolectar_reddit_praw(configuracion, zona)
        if not eventos:
            eventos = _recolectar_reddit_json(configuracion, zona)
        if not eventos:
            registro.info("Reddit JSON no disponible; se usa el RSS público")
            eventos = _recolectar_reddit_rss(configuracion, zona)
        registro.info("Sentimiento social: %s eventos", len(eventos))
        return eventos
    except Exception as error:
        registro.exception("Error al recolectar sentimiento social: %s", error)
        return []


def collect(configuracion: dict | None = None) -> list[Event]:
    if configuracion is None:
        from src.config_loader import cargar_configuracion

        configuracion = cargar_configuracion()
    return recolectar(configuracion)
