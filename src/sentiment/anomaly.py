from src.models import Event


def detectar_anomalia(
    empresa: str,
    ventana_actual: list[Event],
    promedio_historico: float,
    umbral_volumen: float = 3.0,
    umbral_sentimiento: float = -0.3,
) -> bool:
    menciones = [evento for evento in ventana_actual if evento.empresa == empresa]
    if not menciones:
        return False

    if promedio_historico == 0:
        volumen_anomalo = len(menciones) >= 5
    else:
        volumen_anomalo = (len(menciones) / promedio_historico) >= umbral_volumen

    sentimientos = [evento.sentimiento for evento in menciones if evento.sentimiento is not None]
    if not sentimientos:
        return False

    sentimiento_promedio = sum(sentimientos) / len(sentimientos)
    return volumen_anomalo and sentimiento_promedio <= umbral_sentimiento
