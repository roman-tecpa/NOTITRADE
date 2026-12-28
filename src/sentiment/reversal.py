import re
from datetime import datetime, timedelta
from typing import Optional

from src.models import Event

PALABRAS_NEGATIVAS = [
    "boicot",
    "despido",
    "escándalo",
    "fraude",
    "demanda",
    "protesta",
]


def configurar_palabras_negativas(palabras: list[str]) -> None:
    global PALABRAS_NEGATIVAS
    if palabras:
        PALABRAS_NEGATIVAS = [str(palabra) for palabra in palabras]


def _sentimientos(eventos: list[Event]) -> list[float]:
    return [evento.sentimiento for evento in eventos if evento.sentimiento is not None]


def _tiene_evento_negro(eventos: list[Event], palabras: list[str]) -> bool:
    for evento in eventos:
        texto = f"{evento.titulo} {evento.descripcion}"
        for palabra in palabras:
            if not palabra:
                continue
            patron = r"(?<!\w)" + re.escape(palabra) + r"(?!\w)"
            if re.search(patron, texto, re.IGNORECASE):
                return True
    return False


def detectar_reversion(
    empresa: str,
    historial: list[Event],
    ahora: Optional[datetime] = None,
    palabras_negativas: Optional[list[str]] = None,
    mejora_minima: float = 0.15,
    sentimiento_caida: float = -0.2,
) -> bool:
    ahora = ahora or datetime.now()
    palabras = palabras_negativas or PALABRAS_NEGATIVAS

    ventana_7d = [
        evento
        for evento in historial
        if evento.empresa == empresa and evento.hora_evento > ahora - timedelta(days=7)
    ]
    ventana_24h = [
        evento
        for evento in ventana_7d
        if evento.hora_evento > ahora - timedelta(hours=24)
    ]

    sentimientos_7d = _sentimientos(ventana_7d)
    sentimientos_24h = _sentimientos(ventana_24h)
    if len(sentimientos_7d) < 10 or len(sentimientos_24h) < 3:
        return False

    sentimiento_7d = sum(sentimientos_7d) / len(sentimientos_7d)
    sentimiento_24h = sum(sentimientos_24h) / len(sentimientos_24h)

    if sentimiento_7d > sentimiento_caida:
        return False
    if sentimiento_24h - sentimiento_7d < mejora_minima:
        return False
    if _tiene_evento_negro(ventana_24h, palabras):
        return False
    return True
