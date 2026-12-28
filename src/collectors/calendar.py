import hashlib
import logging
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from src.collectors import obtener_con_reintentos
from src.models import Event

registro = logging.getLogger(__name__)

MAPA_PAISES = {
    "united states": "US",
    "usa": "US",
    "us": "US",
    "usd": "US",
    "mexico": "MX",
    "méxico": "MX",
    "mx": "MX",
    "mxn": "MX",
    "euro zone": "EU",
    "eurozone": "EU",
    "european union": "EU",
    "eu": "EU",
    "eur": "EU",
    "germany": "EU",
    "france": "EU",
}

MAPA_IMPORTANCIA = {
    "high": "alta",
    "3": "alta",
    "holiday": "baja",
    "medium": "media",
    "moderate": "media",
    "2": "media",
    "low": "baja",
    "1": "baja",
}


def _identificador(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:24]


def _zona(nombre_zona: str) -> ZoneInfo:
    try:
        return ZoneInfo(nombre_zona)
    except Exception:
        return ZoneInfo("America/Mexico_City")


def _normalizar_pais(valor: str) -> Optional[str]:
    return MAPA_PAISES.get(valor.strip().lower())


def _normalizar_importancia(valor: Any) -> str:
    if valor is None:
        return "baja"
    if isinstance(valor, (int, float)):
        if valor >= 3:
            return "alta"
        if valor >= 2:
            return "media"
        return "baja"
    return MAPA_IMPORTANCIA.get(str(valor).strip().lower(), "baja")


def _importancia_suficiente(importancia: str, minima: str) -> bool:
    orden = {"baja": 1, "media": 2, "alta": 3}
    return orden.get(importancia, 0) >= orden.get(minima, 3)


def _parsear_fecha(valor: str, zona: ZoneInfo) -> Optional[datetime]:
    if not valor:
        return None
    texto = valor.strip().replace("Z", "+00:00")
    try:
        fecha = datetime.fromisoformat(texto)
        if fecha.tzinfo is None:
            return fecha.replace(tzinfo=zona)
        return fecha.astimezone(zona)
    except ValueError:
        pass

    for formato in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%b %d, %Y %H:%M"):
        try:
            return datetime.strptime(texto, formato).replace(tzinfo=zona)
        except ValueError:
            continue
    return None


def _evento_macro(
    titulo: str,
    descripcion: str,
    hora_evento: datetime,
    importancia: str,
    fuente: str,
    url: Optional[str],
    pais: str,
) -> Event:
    clave = f"macro|{fuente}|{pais}|{titulo}|{hora_evento.isoformat()}"
    return Event(
        id=_identificador(clave),
        tipo="macro",
        empresa=None,
        titulo=titulo,
        descripcion=descripcion,
        hora_evento=hora_evento,
        importancia=importancia,
        sentimiento=None,
        fuente=fuente,
        url=url,
        metadata={"pais": pais},
    )


def _recolectar_investing(configuracion: dict, zona: ZoneInfo) -> list[Event]:
    fuentes = configuracion["sources"]["calendario"]
    url = fuentes.get("url", "https://www.investing.com/economic-calendar/")
    paises = set(fuentes.get("paises") or configuracion["watchlist"].get("macro", {}).get("paises") or [])
    minima = configuracion["watchlist"].get("macro", {}).get("importancia_minima", "alta")

    respuesta = obtener_con_reintentos(url, cabeceras={"Referer": "https://www.investing.com/"})
    if respuesta is None:
        return []

    sopa = BeautifulSoup(respuesta.text, "lxml")
    filas = sopa.select("tr.js-event-item, tr[id^=eventRowId_]")
    eventos: list[Event] = []

    for fila in filas:
        try:
            titulo_nodo = fila.select_one(".event, .left.event a, td.event")
            titulo = titulo_nodo.get_text(" ", strip=True) if titulo_nodo else ""
            if not titulo:
                continue

            pais_nodo = fila.select_one(".flagCur, .left.flagCur, td.flagCur")
            pais_texto = ""
            if pais_nodo:
                pais_texto = pais_nodo.get("title") or pais_nodo.get_text(" ", strip=True)
            pais = _normalizar_pais(pais_texto) or _normalizar_pais(fila.get("data-country", "") or "")
            if paises and pais not in paises:
                continue

            sentimiento_nodo = fila.select_one(".sentiment, td.sentiment")
            importancia_bruta = fila.get("data-importance")
            if sentimiento_nodo and not importancia_bruta:
                toros = sentimiento_nodo.select("i.grayFullBullishIcon, i.orangeFullBullishIcon")
                importancia_bruta = len(toros)
            importancia = _normalizar_importancia(importancia_bruta)
            if not _importancia_suficiente(importancia, minima):
                continue

            hora_texto = fila.get("data-event-datetime") or ""
            if not hora_texto:
                hora_nodo = fila.select_one(".time, td.time")
                hora_texto = hora_nodo.get_text(" ", strip=True) if hora_nodo else ""
            hora_evento = _parsear_fecha(hora_texto, zona)
            if hora_evento is None:
                continue

            enlace = url
            if titulo_nodo and titulo_nodo.get("href"):
                enlace = "https://www.investing.com" + titulo_nodo.get("href")

            eventos.append(
                _evento_macro(
                    titulo=titulo,
                    descripcion=f"Evento macro de {pais}",
                    hora_evento=hora_evento,
                    importancia=importancia,
                    fuente="investing.com",
                    url=enlace,
                    pais=pais or "",
                )
            )
        except Exception as error:
            registro.warning("No se pudo leer una fila del calendario: %s", error)

    return eventos


def _recolectar_respaldo(configuracion: dict, zona: ZoneInfo) -> list[Event]:
    fuentes = configuracion["sources"]["calendario"]
    url = fuentes.get("url_respaldo", "https://nfs.faireconomy.media/ff_calendar_thisweek.json")
    paises = set(fuentes.get("paises") or configuracion["watchlist"].get("macro", {}).get("paises") or [])
    minima = configuracion["watchlist"].get("macro", {}).get("importancia_minima", "alta")

    respuesta = obtener_con_reintentos(url)
    if respuesta is None:
        return []

    try:
        datos = respuesta.json()
    except ValueError as error:
        registro.warning("El calendario de respaldo no devolvió JSON: %s", error)
        return []

    if not isinstance(datos, list):
        return []

    eventos: list[Event] = []
    ahora = datetime.now(zona)
    limite = ahora + timedelta(days=8)

    for elemento in datos:
        try:
            pais = _normalizar_pais(str(elemento.get("country", "")))
            if paises and pais not in paises:
                continue
            importancia = _normalizar_importancia(elemento.get("impact"))
            if not _importancia_suficiente(importancia, minima):
                continue
            hora_evento = _parsear_fecha(str(elemento.get("date", "")), zona)
            if hora_evento is None or hora_evento > limite:
                continue
            titulo = str(elemento.get("title") or "Evento macro")
            descripcion = (
                f"País: {pais}. Pronóstico: {elemento.get('forecast') or 'n/d'}. "
                f"Previo: {elemento.get('previous') or 'n/d'}."
            )
            eventos.append(
                _evento_macro(
                    titulo=titulo,
                    descripcion=descripcion,
                    hora_evento=hora_evento,
                    importancia=importancia,
                    fuente="forexfactory",
                    url="https://www.forexfactory.com/calendar",
                    pais=pais or "",
                )
            )
        except Exception as error:
            registro.warning("No se pudo leer un evento de respaldo: %s", error)

    return eventos


def recolectar(configuracion: dict) -> list[Event]:
    zona = _zona(configuracion.get("zona_horaria", "America/Mexico_City"))
    try:
        eventos = _recolectar_investing(configuracion, zona)
        if eventos:
            registro.info("Calendario investing.com: %s eventos", len(eventos))
            return eventos
        registro.info("Investing.com no devolvió eventos; se usa el calendario de respaldo")
        eventos = _recolectar_respaldo(configuracion, zona)
        registro.info("Calendario de respaldo: %s eventos", len(eventos))
        return eventos
    except Exception as error:
        registro.exception("Error al recolectar el calendario económico: %s", error)
        return []


def collect(configuracion: dict | None = None) -> list[Event]:
    if configuracion is None:
        from src.config_loader import cargar_configuracion

        configuracion = cargar_configuracion()
    return recolectar(configuracion)
