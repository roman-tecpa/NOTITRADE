import argparse
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import schedule
from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from src.collectors import calendar, company_news, social
from src.config_loader import cargar_configuracion
from src.models import Event
from src.notifier.telegram import enviar_telegram
from src.rules.engine import (
    configurar_motor,
    debe_enviar,
    evaluar_reversion,
    evaluar_todas,
)
from src.sentiment.analyzer import configurar_palabras_clave
from src.storage.dedup import DedupDB
from src.storage.history import HistoryDB

registro = logging.getLogger(__name__)


def _zona_horaria(nombre: str) -> ZoneInfo:
    try:
        return ZoneInfo(nombre)
    except Exception:
        return ZoneInfo("America/Mexico_City")


def ahora_local(nombre_zona: str) -> datetime:
    return datetime.now(_zona_horaria(nombre_zona)).replace(tzinfo=None)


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


def ciclo(
    configuracion: dict,
    base_deduplicacion: DedupDB,
    historico: HistoryDB,
    modo_simulacion: bool,
) -> int:
    ahora = ahora_local(configuracion.get("zona_horaria", "America/Mexico_City"))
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

    enviadas = 0
    empresas_vistas: set[str] = set()
    alertas_por_empresa: dict[str, int] = {}
    tope_por_empresa = 4

    for evento in eventos:
        historico.guardar(evento)
        if evento.empresa:
            empresas_vistas.add(evento.empresa)

        historial_empresa = historico.obtener_por_empresa(evento.empresa, dias=7) if evento.empresa else []
        promedio = historico.promedio_menciones_por_hora(evento.empresa) if evento.empresa else 0.0
        alertas = evaluar_todas(evento, ahora, base_deduplicacion, historial_empresa, promedio)
        for alerta in alertas:
            clave_empresa = alerta.empresa or evento.empresa or "macro"
            if alerta.tipo == "empresa" and alertas_por_empresa.get(clave_empresa, 0) >= tope_por_empresa:
                continue
            if enviar_telegram(alerta.mensaje, silenciar=alerta.silenciar, modo_simulacion=modo_simulacion):
                if not modo_simulacion:
                    base_deduplicacion.registrar(alerta.identificador or evento.id)
                enviadas += 1
                if alerta.tipo == "empresa":
                    alertas_por_empresa[clave_empresa] = alertas_por_empresa.get(clave_empresa, 0) + 1

    watchlist = configuracion["watchlist"].get("empresas") or []
    for empresa in watchlist:
        nombre = empresa.get("nombre")
        if not nombre or not empresa.get("monitorear_reversion", True):
            continue
        historial = historico.obtener_por_empresa(nombre, dias=7)
        alerta = evaluar_reversion(nombre, historial, ahora)
        evento_falso = Event(
            id=alerta.identificador if alerta else f"reversion:{nombre}",
            tipo="social",
            empresa=nombre,
            titulo="posible reversión",
            descripcion="",
            hora_evento=ahora,
            importancia="media",
            sentimiento=None,
            fuente="motor",
            url=None,
        )
        if alerta and debe_enviar(evento_falso, base_deduplicacion, ahora, alerta):
            if enviar_telegram(alerta.mensaje, silenciar=alerta.silenciar, modo_simulacion=modo_simulacion):
                if not modo_simulacion:
                    base_deduplicacion.registrar(alerta.identificador)
                enviadas += 1

    retencion = int((configuracion["rules"].get("historico") or {}).get("retencion_dias") or 30)
    historico.limpiar_antiguos(dias=retencion)
    base_deduplicacion.limpiar_antiguos(ventana_horas=48)
    registro.info("Ciclo terminado. Alertas procesadas: %s", enviadas)
    return enviadas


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
    parser.add_argument("--dry-run", action="store_true", help="Imprime alertas sin enviarlas a Telegram")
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
    base_deduplicacion = DedupDB(datos / "dedup.db")
    historico = HistoryDB(datos / "history.db")

    registro.info("Sistema iniciado")
    try:
        ciclo(configuracion, base_deduplicacion, historico, modo_simulacion)
        if argumentos.once:
            return 0

        intervalo = int((configuracion["rules"].get("scheduler") or {}).get("intervalo_minutos") or 5)
        schedule.every(intervalo).minutes.do(
            ciclo, configuracion, base_deduplicacion, historico, modo_simulacion
        )
        while True:
            schedule.run_pending()
            time.sleep(30)
    except KeyboardInterrupt:
        registro.info("Sistema detenido por el usuario")
        return 0
    finally:
        base_deduplicacion.cerrar()
        historico.cerrar()


if __name__ == "__main__":
    sys.exit(main())
