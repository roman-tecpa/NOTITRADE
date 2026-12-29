import argparse
import logging
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import schedule
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from src.collectors import calendar, company_news, social
from src.config_loader import cargar_configuracion
from src.models import Alerta, Event
from src.notifier.resumen import (
    ZONA_MEXICO,
    configuracion_resumen,
    construir_resumen,
    convertir_hora,
    horario_pendiente,
    preparar_alerta,
    zona_horaria,
)
from src.notifier.telegram import enviar_telegram
from src.rules.engine import (
    configurar_motor,
    detectar_alertas,
    evaluar_catalizador_positivo,
    evaluar_evento_negro,
    evaluar_reversion,
)
from src.sentiment.analyzer import configurar_palabras_clave
from src.storage.history import HistoryDB
from src.storage.resumen import AlmacenResumen

registro = logging.getLogger(__name__)


def ahora_local(nombre_zona: str) -> datetime:
    return datetime.now(zona_horaria(nombre_zona)).replace(tzinfo=None)


def _sin_zona(evento: Event) -> Event:
    if evento.hora_evento.tzinfo is not None:
        evento.hora_evento = evento.hora_evento.replace(tzinfo=None)
    return evento


def configurar_logs(raiz: Path, nivel: str) -> None:
    directorio_logs = raiz / "logs"
    directorio_logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=getattr(logging, nivel.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(directorio_logs / "system.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


def _guardar_alerta(almacen: AlmacenResumen, alerta: Alerta, evento: Event | None, ahora: datetime) -> int:
    guardada = preparar_alerta(alerta, evento, ahora)
    if guardada is None:
        return 0
    return int(almacen.guardar_alerta(guardada))


def enviar_resumen(
    configuracion: dict,
    almacen: AlmacenResumen,
    historico: HistoryDB,
    modo_simulacion: bool,
    inmediato: bool = False,
) -> bool:
    ajustes = configuracion_resumen(configuracion)
    nombre_zona = configuracion.get("zona_horaria", ZONA_MEXICO)
    ahora = ahora_local(nombre_zona)
    ahora_resumen = convertir_hora(ahora, zona_horaria(nombre_zona), zona_horaria(ajustes.get("zona_horaria")))

    programado = horario_pendiente(ahora_resumen, ajustes, almacen)
    if programado is None and not inmediato:
        return False

    mensaje = construir_resumen(configuracion, almacen, historico, ahora, programado)
    if not enviar_telegram(mensaje, silenciar=bool(ajustes.get("silenciar", False)), modo_simulacion=modo_simulacion):
        registro.error("No se pudo enviar el resumen; se reintentará en el siguiente ciclo")
        return False

    if programado is not None:
        almacen.registrar_envio(programado, ahora_resumen)
    registro.info("Resumen enviado")
    return True


def ciclo(
    configuracion: dict,
    almacen: AlmacenResumen,
    historico: HistoryDB,
    modo_simulacion: bool,
    resumen_inmediato: bool = False,
) -> int:
    ahora = ahora_local(configuracion.get("zona_horaria", ZONA_MEXICO))
    eventos: list[Event] = []

    try:
        eventos += calendar.recolectar(configuracion)
    except Exception as error:
        registro.exception("Fallo el collector de calendario: %s", error)
    try:
        eventos += company_news.recolectar(configuracion)
    except Exception as error:
        registro.exception("Fallo el collector de noticias: %s", error)
    try:
        eventos += social.recolectar(configuracion)
    except Exception as error:
        registro.exception("Fallo el collector social: %s", error)

    eventos = [_sin_zona(evento) for evento in eventos]
    registro.info("Ciclo %s: %s eventos recolectados", ahora.isoformat(timespec="minutes"), len(eventos))

    guardadas = 0
    for evento in eventos:
        historico.guardar(evento)
        historial_empresa = historico.obtener_por_empresa(evento.empresa, dias=7) if evento.empresa else []
        promedio = historico.promedio_menciones_por_hora(evento.empresa) if evento.empresa else 0.0
        for alerta in detectar_alertas(evento, ahora, historial_empresa, promedio):
            guardadas += _guardar_alerta(almacen, alerta, evento, ahora)

    identificadores_vistos = {evento.id for evento in eventos}
    for evento in historico.obtener_entre(ahora - timedelta(days=2), ahora):
        if evento.tipo != "empresa" or evento.id in identificadores_vistos:
            continue
        for alerta in (evaluar_evento_negro(evento), evaluar_catalizador_positivo(evento)):
            if alerta:
                guardadas += _guardar_alerta(almacen, alerta, evento, ahora)

    watchlist = configuracion["watchlist"].get("empresas") or []
    for empresa in watchlist:
        nombre = empresa.get("nombre")
        if not nombre or not empresa.get("monitorear_reversion", True):
            continue
        historial = historico.obtener_por_empresa(nombre, dias=7)
        alerta = evaluar_reversion(nombre, historial, ahora)
        if alerta:
            guardadas += _guardar_alerta(almacen, alerta, None, ahora)

    retencion = int((configuracion["rules"].get("historico") or {}).get("retencion_dias") or 30)
    historico.limpiar_antiguos(dias=retencion)
    almacen.limpiar_antiguos(ahora, dias=retencion)
    registro.info("Ciclo terminado. Alertas nuevas guardadas para el resumen: %s", guardadas)

    enviar_resumen(configuracion, almacen, historico, modo_simulacion, inmediato=resumen_inmediato)
    return guardadas


def probar_telegram(modo_simulacion: bool) -> int:
    mensaje = (
        "✅ <b>Prueba de market-alerts</b>\n"
        "El bot de Telegram responde.\n"
        "Este mensaje no es una alerta de mercado."
    )
    if enviar_telegram(mensaje, silenciar=False, modo_simulacion=modo_simulacion):
        registro.info("Mensaje de prueba enviado")
        return 0
    registro.error("No se pudo enviar el mensaje de prueba")
    return 1


def construir_argumentos() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sistema de alertas de mercado")
    parser.add_argument("--once", action="store_true", help="Ejecuta un solo ciclo y termina")
    parser.add_argument("--dry-run", action="store_true", help="Imprime el resumen sin enviarlo a Telegram")
    parser.add_argument("--resumen", action="store_true", help="Ejecuta un ciclo, envía el resumen ahora y termina")
    parser.add_argument("--test-telegram", action="store_true", help="Envía un mensaje de prueba a Telegram")
    return parser.parse_args()


def main() -> int:
    load_dotenv(RAIZ / ".env")
    argumentos = construir_argumentos()
    configuracion = cargar_configuracion(RAIZ)
    configurar_logs(RAIZ, configuracion.get("nivel_log", "INFO"))
    configurar_palabras_clave(configuracion.get("keywords") or {})
    configurar_motor(configuracion)

    modo_simulacion = bool(argumentos.dry_run or configuracion.get("modo_simulacion"))
    if modo_simulacion:
        os.environ["DRY_RUN"] = "true"

    if argumentos.test_telegram:
        return probar_telegram(modo_simulacion)

    datos = RAIZ / "data"
    datos.mkdir(parents=True, exist_ok=True)
    almacen = AlmacenResumen(datos / "resumen.db", solo_en_memoria=modo_simulacion)
    historico = HistoryDB(datos / "history.db")

    registro.info("Sistema iniciado")
    try:
        vista_previa = argumentos.resumen or (argumentos.once and argumentos.dry_run)
        ciclo(configuracion, almacen, historico, modo_simulacion, resumen_inmediato=vista_previa)
        if argumentos.once or argumentos.resumen:
            return 0

        intervalo = int((configuracion["rules"].get("scheduler") or {}).get("intervalo_minutos") or 5)
        schedule.every(intervalo).minutes.do(ciclo, configuracion, almacen, historico, modo_simulacion)
        while True:
            schedule.run_pending()
            time.sleep(30)
    except KeyboardInterrupt:
        registro.info("Sistema detenido por el usuario")
        return 0
    finally:
        almacen.cerrar()
        historico.cerrar()


if __name__ == "__main__":
    sys.exit(main())
