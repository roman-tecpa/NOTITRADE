from typing import Optional

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

analizador_vader = SentimentIntensityAnalyzer()

PALABRAS_NEGATIVAS = [
    "boicot",
    "boicoteo",
    "despido",
    "escándalo",
    "escandalo",
    "polémica",
    "polemica",
    "fraude",
    "demanda",
    "protesta",
    "cancelar",
    "degradar",
    "restringir",
    "limitar",
]
PALABRAS_POSITIVAS = [
    "lanzamiento",
    "nuevo producto",
    "récord",
    "record",
    "expansión",
    "expansion",
    "alianza",
    "inversión",
    "inversion",
    "mejora",
    "reversión",
    "reversion",
]
PALABRAS_POR_EMPRESA: dict = {}


def configurar_palabras_clave(keywords: dict) -> None:
    global PALABRAS_NEGATIVAS, PALABRAS_POSITIVAS, PALABRAS_POR_EMPRESA
    globales = keywords.get("globales") or {}
    if globales.get("negativos"):
        PALABRAS_NEGATIVAS = [str(palabra) for palabra in globales["negativos"]]
    if globales.get("positivos"):
        PALABRAS_POSITIVAS = [str(palabra) for palabra in globales["positivos"]]
    PALABRAS_POR_EMPRESA = keywords.get("por_empresa") or {}


def _ajustar_por_palabras(texto: str, palabras: list[str], delta: float, puntaje: float) -> float:
    texto_minusculas = texto.lower()
    for palabra in palabras:
        if palabra and palabra.lower() in texto_minusculas:
            puntaje += delta
    return puntaje


def analizar_sentimiento(texto: str, empresa: Optional[str] = None) -> float:
    if not texto:
        return 0.0

    puntaje = float(analizador_vader.polarity_scores(texto)["compound"])
    puntaje = _ajustar_por_palabras(texto, PALABRAS_NEGATIVAS, -0.3, puntaje)
    puntaje = _ajustar_por_palabras(texto, PALABRAS_POSITIVAS, 0.3, puntaje)

    if empresa and empresa in PALABRAS_POR_EMPRESA:
        extra = PALABRAS_POR_EMPRESA[empresa]
        puntaje = _ajustar_por_palabras(texto, extra.get("negativos") or [], -0.3, puntaje)
        puntaje = _ajustar_por_palabras(texto, extra.get("positivos") or [], 0.3, puntaje)

    return max(-1.0, min(1.0, puntaje))
