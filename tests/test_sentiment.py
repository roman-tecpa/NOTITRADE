from src.config_loader import cargar_configuracion
from src.sentiment.analyzer import analizar_sentimiento, configurar_palabras_clave
from src.sentiment.anomaly import detectar_anomalia
from src.models import Event
from datetime import datetime


def test_texto_negativo_devuelve_score_bajo():
    configurar_palabras_clave(cargar_configuracion()["keywords"])
    puntaje = analizar_sentimiento(
        "Llamados a boicot y despido tras un escándalo de fraude",
        "Ferrero",
    )
    assert puntaje < -0.3


def test_texto_positivo_devuelve_score_alto():
    configurar_palabras_clave(cargar_configuracion()["keywords"])
    puntaje = analizar_sentimiento(
        "Lanzamiento de nuevo producto con expansión y alianza",
        "Meta",
    )
    assert puntaje > 0.2


def test_palabra_clave_de_empresa_baja_el_score():
    configurar_palabras_clave(cargar_configuracion()["keywords"])
    puntaje = analizar_sentimiento("La comunidad habla de DeClaude y doble estándar", "Anthropic")
    assert puntaje < -0.3


def test_anomalia_requiere_volumen_y_sentimiento_negativo():
    ahora = datetime(2026, 12, 28, 12, 0)
    ventana = [
        Event(
            id=f"s{indice}",
            tipo="social",
            empresa="Anthropic",
            titulo="queja",
            descripcion="",
            hora_evento=ahora,
            importancia="alta",
            sentimiento=-0.5,
            fuente="reddit",
            url=None,
        )
        for indice in range(9)
    ]
    assert detectar_anomalia("Anthropic", ventana, promedio_historico=2.0) is True
    assert detectar_anomalia("Anthropic", ventana[:2], promedio_historico=2.0) is False
