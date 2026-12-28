from datetime import datetime, timedelta

from src.config_loader import cargar_configuracion
from src.models import Event
from src.rules.engine import (
    configurar_motor,
    debe_enviar,
    en_ventana_silencio,
    evaluar_anomalia_social,
    evaluar_empresa,
    evaluar_evento_negro,
    evaluar_macro,
)
from src.storage.dedup import DedupDB


def _configurar():
    configurar_motor(cargar_configuracion())


def _evento(**cambios) -> Event:
    base = dict(
        id="evt-1",
        tipo="macro",
        empresa=None,
        titulo="Reunión Fed",
        descripcion="Decisión de tasas",
        hora_evento=datetime(2026, 12, 28, 14, 0),
        importancia="alta",
        sentimiento=None,
        fuente="investing.com",
        url="https://www.investing.com",
        metadata={},
    )
    base.update(cambios)
    return Event(**base)


def test_regla_macro_dispara_30_min_antes():
    _configurar()
    ahora = datetime(2026, 12, 28, 13, 30)
    alerta = evaluar_macro(_evento(), ahora)
    assert alerta is not None
    assert alerta.prioridad == "alta"
    assert "30 min" in alerta.mensaje


def test_regla_macro_no_dispara_fuera_de_ventana():
    _configurar()
    ahora = datetime(2026, 12, 28, 12, 0)
    assert evaluar_macro(_evento(), ahora) is None


def test_regla_empresa_dispara_un_dia_antes():
    _configurar()
    ahora = datetime(2026, 12, 27, 10, 0)
    evento = _evento(
        tipo="empresa",
        empresa="Meta",
        titulo="Lanzamiento de nuevo dispositivo",
        hora_evento=datetime(2026, 12, 28, 10, 0),
        importancia="media",
        fuente="rss",
    )
    alerta = evaluar_empresa(evento, ahora)
    assert alerta is not None
    assert alerta.prioridad == "media"
    assert "Meta" in alerta.mensaje


def test_regla_empresa_no_dispara_fuera_de_ventana():
    _configurar()
    ahora = datetime(2026, 12, 28, 9, 0)
    evento = _evento(
        tipo="empresa",
        empresa="Meta",
        titulo="Lanzamiento de nuevo dispositivo",
        hora_evento=datetime(2026, 12, 28, 10, 0),
        importancia="media",
    )
    assert evaluar_empresa(evento, ahora) is None


def test_regla_evento_negro_dispara_inmediato():
    _configurar()
    evento = _evento(
        tipo="empresa",
        empresa="Ferrero",
        titulo="Llamados a boicot tras despido de empleada",
        descripcion="La empleada de Farmacias Guadalajara publicó el caso",
        importancia="alta",
        fuente="rss",
    )
    alerta = evaluar_evento_negro(evento)
    assert alerta is not None
    assert alerta.prioridad == "alta"
    assert "Ferrero" in alerta.mensaje


def test_regla_evento_negro_ignora_noticia_neutral():
    _configurar()
    evento = _evento(
        tipo="empresa",
        empresa="Meta",
        titulo="Meta actualiza su aplicación de fotos",
        descripcion="Cambio menor de interfaz",
        importancia="baja",
    )
    assert evaluar_evento_negro(evento) is None


def test_regla_anomalia_social_dispara_con_volumen_y_sentimiento_negativo():
    _configurar()
    ahora = datetime(2026, 12, 28, 16, 0)
    historial = []
    for indice in range(8):
        historial.append(
            _evento(
                id=f"soc-{indice}",
                tipo="social",
                empresa="Anthropic",
                titulo="Time to declaude",
                descripcion="restricción de uso",
                hora_evento=ahora - timedelta(minutes=10),
                importancia="alta",
                sentimiento=-0.6,
                fuente="reddit",
            )
        )
    alerta = evaluar_anomalia_social(historial[-1], historial, ahora, promedio_historico=1.0)
    assert alerta is not None
    assert alerta.prioridad == "alta"
    assert "Anthropic" in alerta.mensaje


def test_regla_anomalia_social_no_dispara_con_poco_volumen():
    _configurar()
    ahora = datetime(2026, 12, 28, 16, 0)
    evento = _evento(
        id="soc-1",
        tipo="social",
        empresa="Anthropic",
        titulo="Comentario aislado",
        hora_evento=ahora,
        sentimiento=-0.8,
        fuente="reddit",
    )
    assert evaluar_anomalia_social(evento, [evento], ahora, promedio_historico=10.0) is None


def test_deduplicacion_bloquea_repetidos(tmp_path):
    _configurar()
    base = DedupDB(tmp_path / "dedup.db")
    evento = _evento()
    alerta = evaluar_macro(evento, datetime(2026, 12, 28, 13, 30))
    assert alerta is not None
    assert debe_enviar(evento, base, datetime(2026, 12, 28, 13, 30), alerta) is True
    base.registrar(alerta.identificador)
    assert debe_enviar(evento, base, datetime(2026, 12, 28, 13, 30), alerta) is False
    base.cerrar()


def test_silencio_nocturno_deja_pasar_prioridad_alta(tmp_path):
    _configurar()
    ahora = datetime(2026, 12, 28, 23, 30)
    assert en_ventana_silencio(ahora) is True
    base = DedupDB(tmp_path / "dedup.db")
    evento_alto = _evento()
    alerta_alta = evaluar_macro(evento_alto, datetime(2026, 12, 28, 13, 30))
    assert alerta_alta is not None
    assert debe_enviar(evento_alto, base, ahora, alerta_alta) is True

    evento_medio = _evento(tipo="empresa", empresa="Meta", importancia="media")
    alerta_media = evaluar_empresa(
        _evento(
            tipo="empresa",
            empresa="Meta",
            titulo="Lanzamiento",
            hora_evento=datetime(2026, 12, 29, 23, 30),
            importancia="media",
        ),
        datetime(2026, 12, 28, 23, 30),
    )
    assert alerta_media is not None
    assert debe_enviar(evento_medio, base, ahora, alerta_media) is False
    base.cerrar()
