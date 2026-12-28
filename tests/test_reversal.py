from datetime import datetime, timedelta

from src.models import Event
from src.rules.engine import configurar_motor, evaluar_reversion
from src.sentiment.reversal import detectar_reversion
from src.config_loader import cargar_configuracion


def _mencion(indice: int, ahora: datetime, sentimiento: float, horas_atras: int, titulo: str = "comentario") -> Event:
    return Event(
        id=f"rev-{indice}",
        tipo="social",
        empresa="Anthropic",
        titulo=titulo,
        descripcion="",
        hora_evento=ahora - timedelta(hours=horas_atras),
        importancia="media",
        sentimiento=sentimiento,
        fuente="reddit",
        url=None,
    )


def _historial_reversion(ahora: datetime, con_evento_negro: bool = False) -> list[Event]:
    historial = []
    for indice in range(8):
        historial.append(_mencion(indice, ahora, -0.55, horas_atras=48 + indice))
    titulo_reciente = "nuevo despido masivo" if con_evento_negro else "el tono empieza a mejorar"
    for indice in range(4):
        historial.append(_mencion(20 + indice, ahora, -0.20, horas_atras=2 + indice, titulo=titulo_reciente))
    return historial


def test_reversion_requiere_mejora_sentimiento():
    ahora = datetime(2026, 12, 28, 18, 0)
    historial = _historial_reversion(ahora)
    assert detectar_reversion("Anthropic", historial, ahora=ahora) is True


def test_reversion_no_ocurre_si_no_hay_caida():
    ahora = datetime(2026, 12, 28, 18, 0)
    historial = [_mencion(indice, ahora, 0.1, horas_atras=10 + indice) for indice in range(12)]
    assert detectar_reversion("Anthropic", historial, ahora=ahora) is False


def test_reversion_no_ocurre_con_evento_negro_reciente():
    ahora = datetime(2026, 12, 28, 18, 0)
    historial = _historial_reversion(ahora, con_evento_negro=True)
    assert detectar_reversion("Anthropic", historial, ahora=ahora, palabras_negativas=["despido"]) is False


def test_regla_reversion_genera_alerta():
    configurar_motor(cargar_configuracion())
    ahora = datetime(2026, 12, 28, 18, 0)
    alerta = evaluar_reversion("Anthropic", _historial_reversion(ahora), ahora)
    assert alerta is not None
    assert "Posible reversión" in alerta.mensaje
    assert "no es señal de compra" in alerta.mensaje
