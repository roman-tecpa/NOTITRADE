import logging
import re
import time
from html import unescape
from typing import Optional

import requests
from bs4 import BeautifulSoup

registro = logging.getLogger(__name__)

CABECERAS_HTTP = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36 market-alerts/1.0",
    "Accept": "text/html,application/json,application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-MX,es;q=0.9,en;q=0.8",
}


def limpiar_html(texto: str) -> str:
    if not texto:
        return ""
    sin_etiquetas = BeautifulSoup(texto, "lxml").get_text(" ", strip=True)
    return unescape(sin_etiquetas)


def aparece_nombre(nombre: str, texto: str) -> bool:
    if not nombre or not texto:
        return False
    patron = r"(?<!\w)" + re.escape(nombre) + r"(?!\w)"
    flags = 0 if len(nombre) <= 4 else re.IGNORECASE
    return re.search(patron, texto, flags) is not None


def obtener_con_reintentos(
    url: str,
    intentos: int = 3,
    tiempo_espera: int = 15,
    cabeceras: Optional[dict] = None,
) -> Optional[requests.Response]:
    espera = 1
    cabeceras_finales = dict(CABECERAS_HTTP)
    if cabeceras:
        cabeceras_finales.update(cabeceras)

    for intento in range(1, intentos + 1):
        try:
            respuesta = requests.get(url, headers=cabeceras_finales, timeout=tiempo_espera)
            respuesta.raise_for_status()
            return respuesta
        except requests.RequestException as error:
            registro.warning("Fallo al pedir %s (intento %s/%s): %s", url, intento, intentos, error)
            if intento == intentos:
                return None
            time.sleep(espera)
            espera *= 2
    return None
