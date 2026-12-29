from datetime import datetime, timedelta

import pytest

from src import main
from src.config_loader import cargar_configuracion
from src.models import Event
from src.notifier.resumen import LIMITE_CARACTERES, construir_resumen, horario_pendiente, inicio_del_dia
from src.rules.engine import configurar_motor
from src.storage.history import HistoryDB
from src.storage.resumen import AlertaGuardada, AlmacenResumen


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    configuracion = cargar_configuracion()
    configuracion["zona_horaria"] = "America/Mexico_City"
    configurar_motor(configuracion)
    almacen = AlmacenResumen(tmp_path / "resumen.db")
    historico = HistoryDB(tmp_path / "history.db")
    estado = {"ahora": datetime(2026, 12, 28, 10, 0), "eventos": [], "enviados": [], "fallar": False}

    def enviar(mensaje, silenciar=False, modo_simulacion=False):
        if estado["fallar"]:
            return False
        estado["enviados"].append(mensaje)
        return True

    monkeypatch.setattr(main, "ahora_local", lambda nombre_zona: estado["ahora"])
    monkeypatch.setattr(main.calendar, "recolectar", lambda configuracion: [])
    monkeypatch.setattr(main.company_news, "recolectar", lambda configuracion: list(estado["eventos"]))
    monkeypatch.setattr(main.social, "recolectar", lambda configuracion: [])
    monkeypatch.setattr(main, "enviar_telegram", enviar)
    estado.update(configuracion=configuracion, almacen=almacen, historico=historico)
    yield estado
    almacen.cerrar()
    historico.cerrar()


def _noticia(momento: datetime, identificador: str = "noticia-1") -> Event:
    return Event(
        id=identificador,
        tipo="empresa",
        empresa="Ferrero",
        titulo="Llamados a boicot tras despido de empleada",
        descripcion="La empleada publicó el caso",
        hora_evento=momento,
        importancia="alta",
        sentimiento=-0.7,
        fuente="rss",
        url=None,
    )


def _ejecutar(entorno, ahora: datetime) -> None:
    entorno["ahora"] = ahora
    main.ciclo(entorno["configuracion"], entorno["almacen"], entorno["historico"], False)


@pytest.mark.parametrize("hora", [7, 15, 19])
def test_horario_pendiente_en_los_tres_horarios(entorno, hora):
    ajustes = entorno["configuracion"]["rules"]["resumen"]
    ahora = datetime(2026, 12, 28, hora, 4)
    assert horario_pendiente(ahora, ajustes, entorno["almacen"]) == datetime(2026, 12, 28, hora, 0)


@pytest.mark.parametrize("hora", [3, 6, 8, 12, 14, 17, 21])
def test_sin_horario_pendiente_fuera_de_horario(entorno, hora):
    ajustes = entorno["configuracion"]["rules"]["resumen"]
    assert horario_pendiente(datetime(2026, 12, 28, hora, 30), ajustes, entorno["almacen"]) is None


def test_el_dia_empieza_en_el_ultimo_resumen_anterior(entorno):
    ajustes = entorno["configuracion"]["rules"]["resumen"]
    assert inicio_del_dia(datetime(2026, 12, 28, 7, 0), ajustes) == datetime(2026, 12, 27, 19, 0)


def test_ciclo_guarda_y_envia_un_solo_resumen(entorno):
    entorno["eventos"] = [_noticia(datetime(2026, 12, 28, 9, 30))]
    _ejecutar(entorno, datetime(2026, 12, 28, 10, 0))
    assert entorno["enviados"] == []

    _ejecutar(entorno, datetime(2026, 12, 28, 15, 2))
    _ejecutar(entorno, datetime(2026, 12, 28, 15, 7))
    assert len(entorno["enviados"]) == 1
    assert "Ferrero" in entorno["enviados"][0]
    assert "Señales detectadas: 1" in entorno["enviados"][0]

    _ejecutar(entorno, datetime(2026, 12, 28, 19, 1))
    assert len(entorno["enviados"]) == 2
    assert "Ferrero" in entorno["enviados"][1]


def test_alertas_nocturnas_entran_al_resumen_de_la_manana(entorno):
    entorno["eventos"] = [_noticia(datetime(2026, 12, 28, 2, 0))]
    _ejecutar(entorno, datetime(2026, 12, 28, 2, 5))
    entorno["eventos"] = []
    _ejecutar(entorno, datetime(2026, 12, 28, 7, 0))
    assert len(entorno["enviados"]) == 1
    assert "Eventos negativos" in entorno["enviados"][0]


def test_reintenta_si_falla_el_envio(entorno):
    entorno["fallar"] = True
    _ejecutar(entorno, datetime(2026, 12, 28, 15, 0))
    entorno["fallar"] = False
    _ejecutar(entorno, datetime(2026, 12, 28, 15, 5))
    assert len(entorno["enviados"]) == 1


def test_usa_hora_de_mexico_aunque_cambie_la_zona_del_sistema(entorno):
    entorno["configuracion"]["zona_horaria"] = "UTC"
    _ejecutar(entorno, datetime(2026, 12, 28, 15, 0))
    assert entorno["enviados"] == []
    _ejecutar(entorno, datetime(2026, 12, 28, 21, 0))
    assert len(entorno["enviados"]) == 1
    assert "15:00 (hora Ciudad de México)" in entorno["enviados"][0]


def test_resumen_cabe_en_un_mensaje(entorno):
    ahora = datetime(2026, 12, 28, 19, 0)
    for indice in range(200):
        for categoria in ("negro", "positivo", "anomalia", "reversion"):
            entorno["almacen"].guardar_alerta(
                AlertaGuardada(
                    identificador=f"{categoria}:{indice}",
                    categoria=categoria,
                    empresa=f"Empresa {indice % 30}",
                    titulo="Titular & largo " * 20,
                    detalle="Detalle " * 30,
                    prioridad="alta",
                    momento=ahora - timedelta(minutes=indice),
                )
            )
    mensaje = construir_resumen(entorno["configuracion"], entorno["almacen"], entorno["historico"], ahora)
    assert len(mensaje) <= LIMITE_CARACTERES
    assert "más" in mensaje


def test_simulacion_no_modifica_el_almacen(entorno, tmp_path):
    copia = AlmacenResumen(tmp_path / "resumen.db", solo_en_memoria=True)
    programado = datetime(2026, 12, 28, 15, 0)
    copia.registrar_envio(programado, programado)
    copia.cerrar()
    assert not entorno["almacen"].fue_enviado(programado)
