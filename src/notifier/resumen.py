import re
from collections import OrderedDict
from datetime import datetime, time, timedelta
from html import escape, unescape
from typing import Optional
from zoneinfo import ZoneInfo

from src.models import Alerta, Event
from src.storage.history import HistoryDB
from src.storage.resumen import AlertaGuardada, AlmacenResumen

ZONA_MEXICO = "America/Mexico_City"
HORARIOS_PREDETERMINADOS = ["07:00", "15:00", "19:00"]
LIMITE_CARACTERES = 3900
LARGO_TITULO = 110
CATEGORIAS_GUARDADAS = {"negro", "positivo", "anomalia", "reversion"}

SECCIONES = [
    ("negro", "🚨 <b>Eventos negativos</b>"),
    ("positivo", "📈 <b>Catalizadores positivos</b>"),
    ("anomalia", "⚠️ <b>Anomalías de sentimiento social</b>"),
    ("reversion", "🔄 <b>Posibles reversiones</b>"),
]


def zona_horaria(nombre: Optional[str]) -> ZoneInfo:
    try:
        return ZoneInfo(nombre or ZONA_MEXICO)
    except Exception:
        return ZoneInfo(ZONA_MEXICO)


def convertir_hora(momento: datetime, origen: ZoneInfo, destino: ZoneInfo) -> datetime:
    return momento.replace(tzinfo=origen).astimezone(destino).replace(tzinfo=None)


def configuracion_resumen(configuracion: dict) -> dict:
    return (configuracion.get("rules") or {}).get("resumen") or {}


def horarios_resumen(ajustes: dict) -> list[time]:
    horarios = []
    for valor in ajustes.get("horarios") or HORARIOS_PREDETERMINADOS:
        horas, minutos = str(valor).split(":")
        horarios.append(time(int(horas), int(minutos)))
    return sorted(set(horarios))


def horario_pendiente(ahora: datetime, ajustes: dict, almacen: AlmacenResumen) -> Optional[datetime]:
    tolerancia = timedelta(minutes=int(ajustes.get("tolerancia_minutos") or 60))
    for horario in reversed(horarios_resumen(ajustes)):
        programado = datetime.combine(ahora.date(), horario)
        if programado <= ahora:
            if ahora - programado < tolerancia and not almacen.fue_enviado(programado):
                return programado
            return None
    return None


def inicio_del_dia(ahora: datetime, ajustes: dict) -> datetime:
    ultimo_horario = horarios_resumen(ajustes)[-1]
    return datetime.combine(ahora.date() - timedelta(days=1), ultimo_horario)


def _texto_plano(mensaje: str) -> list[str]:
    return [unescape(re.sub(r"<[^>]+>", "", linea)).strip() for linea in mensaje.splitlines()]


def preparar_alerta(alerta: Alerta, evento: Optional[Event], ahora: datetime) -> Optional[AlertaGuardada]:
    categoria = alerta.identificador.split(":", 1)[0]
    if categoria not in CATEGORIAS_GUARDADAS:
        return None

    if categoria in {"negro", "positivo"} and evento is not None:
        titulo = evento.titulo
        detalle = ""
        momento = min(evento.hora_evento.replace(tzinfo=None), ahora)
    else:
        lineas = _texto_plano(alerta.mensaje)
        titulo = lineas[0] if lineas else ""
        detalle = " · ".join(linea for linea in lineas[1:3] if linea)
        momento = ahora

    return AlertaGuardada(
        identificador=alerta.identificador,
        categoria=categoria,
        empresa=alerta.empresa or (evento.empresa if evento else None),
        titulo=titulo,
        detalle=detalle,
        prioridad=alerta.prioridad,
        momento=momento,
    )


def _recortar(texto: str, largo: int = LARGO_TITULO) -> str:
    limpio = " ".join((texto or "").split())
    if len(limpio) > largo:
        limpio = limpio[: largo - 1].rstrip() + "…"
    return escape(limpio)


def _nombre_turno(momento: datetime) -> str:
    if momento.hour < 12:
        return "de la mañana"
    if momento.hour < 19:
        return "de la tarde"
    return "de la noche"


def _agrupar_por_empresa(alertas: list[AlertaGuardada]) -> "OrderedDict[str, list[AlertaGuardada]]":
    grupos: "OrderedDict[str, list[AlertaGuardada]]" = OrderedDict()
    for alerta in alertas:
        grupos.setdefault(alerta.empresa or "Mercado", []).append(alerta)
    return grupos


def _seccion_noticias(encabezado: str, alertas: list[AlertaGuardada], tope: int) -> list[str]:
    lineas = [f"{encabezado} ({len(alertas)})"]
    grupos = _agrupar_por_empresa(alertas)
    elegidas: list[tuple[int, int, str, AlertaGuardada]] = []
    rondas = max((len(grupo) for grupo in grupos.values()), default=0)
    for ronda in range(min(rondas, tope)):
        for posicion, (empresa, grupo) in enumerate(grupos.items()):
            if len(elegidas) < tope and ronda < len(grupo):
                elegidas.append((posicion, ronda, empresa, grupo[ronda]))
    elegidas.sort(key=lambda elegida: elegida[:2])
    for _, _, empresa, alerta in elegidas:
        lineas.append(f"• <b>{escape(empresa)}</b>: {_recortar(alerta.titulo)}")
    if len(alertas) > len(elegidas):
        lineas.append(f"  …y {len(alertas) - len(elegidas)} más")
    return lineas


def _seccion_social(encabezado: str, alertas: list[AlertaGuardada], tope: int) -> list[str]:
    grupos = _agrupar_por_empresa(alertas)
    lineas = [f"{encabezado} ({len(grupos)})"]
    for empresa, grupo in list(grupos.items())[:tope]:
        lineas.append(f"• <b>{escape(empresa)}</b>: {_recortar(grupo[0].detalle or grupo[0].titulo)}")
    if len(grupos) > tope:
        lineas.append(f"  …y {len(grupos) - tope} más")
    return lineas


def _seccion_agenda(eventos: list[Event], tope: int, zona_eventos: ZoneInfo, zona_resumen: ZoneInfo) -> list[str]:
    lineas = [f"📅 <b>Próximos eventos</b> ({len(eventos)})"]
    for evento in eventos[:tope]:
        hora = convertir_hora(evento.hora_evento, zona_eventos, zona_resumen)
        origen = f"<b>{escape(evento.empresa)}</b>: " if evento.empresa else ""
        lineas.append(f"• {hora:%d/%m %H:%M} {origen}{_recortar(evento.titulo, 80)}")
    if len(eventos) > tope:
        lineas.append(f"  …y {len(eventos) - tope} más")
    return lineas


def _etiqueta_sentimiento(promedio: Optional[float]) -> str:
    if promedio is None:
        return "sin dato"
    if promedio >= 0.15:
        return f"positivo ({promedio:+.2f})"
    if promedio <= -0.15:
        return f"negativo ({promedio:+.2f})"
    return f"neutral ({promedio:+.2f})"


def _seccion_panorama(eventos: list[Event], tope: int) -> list[str]:
    por_empresa: dict[str, list[Event]] = {}
    for evento in eventos:
        if evento.empresa and evento.tipo in {"empresa", "social"}:
            por_empresa.setdefault(evento.empresa, []).append(evento)
    if not por_empresa:
        return []

    total = sum(len(grupo) for grupo in por_empresa.values())
    lineas = [f"📊 <b>Lo más comentado</b> ({total} menciones)"]
    ordenadas = sorted(por_empresa.items(), key=lambda par: len(par[1]), reverse=True)
    for empresa, grupo in ordenadas[:tope]:
        sentimientos = [evento.sentimiento for evento in grupo if evento.sentimiento is not None]
        promedio = sum(sentimientos) / len(sentimientos) if sentimientos else None
        lineas.append(f"• <b>{escape(empresa)}</b>: {len(grupo)} · {_etiqueta_sentimiento(promedio)}")
    if len(ordenadas) > tope:
        lineas.append(f"  …y {len(ordenadas) - tope} empresas más")
    return lineas


def construir_resumen(
    configuracion: dict,
    almacen: AlmacenResumen,
    historico: HistoryDB,
    ahora: datetime,
    hora_titulo: Optional[datetime] = None,
) -> str:
    ajustes = configuracion_resumen(configuracion)
    zona_eventos = zona_horaria(configuracion.get("zona_horaria"))
    zona_resumen = zona_horaria(ajustes.get("zona_horaria"))

    fin_resumen = convertir_hora(ahora, zona_eventos, zona_resumen)
    inicio_resumen = inicio_del_dia(fin_resumen, ajustes)
    inicio = convertir_hora(inicio_resumen, zona_resumen, zona_eventos)

    alertas = almacen.obtener_alertas(inicio, ahora)
    eventos_del_dia = historico.obtener_entre(inicio, ahora)
    horas_agenda = int(ajustes.get("horas_agenda") or 24)
    futuros = historico.obtener_entre(ahora + timedelta(seconds=1), ahora + timedelta(hours=horas_agenda))
    agenda = sorted(
        (
            evento
            for evento in futuros
            if (evento.tipo == "macro" and evento.importancia == "alta") or evento.tipo == "empresa"
        ),
        key=lambda evento: evento.hora_evento,
    )

    por_categoria: dict[str, list[AlertaGuardada]] = {categoria: [] for categoria, _ in SECCIONES}
    for alerta in alertas:
        por_categoria.setdefault(alerta.categoria, []).append(alerta)

    total_alertas = sum(
        len(_agrupar_por_empresa(grupo)) if categoria in {"anomalia", "reversion"} else len(grupo)
        for categoria, grupo in por_categoria.items()
    )
    momento_titulo = hora_titulo or fin_resumen
    encabezado = [
        f"🗞️ <b>Resumen de mercado {_nombre_turno(momento_titulo)}</b>",
        f"{momento_titulo:%d/%m/%Y · %H:%M} (hora Ciudad de México)"
        if zona_resumen.key == ZONA_MEXICO
        else f"{momento_titulo:%d/%m/%Y · %H:%M} ({escape(zona_resumen.key)})",
        f"Período: {inicio_resumen:%d/%m %H:%M} a {fin_resumen:%H:%M}",
        f"Señales detectadas: {total_alertas}",
    ]
    if total_alertas == 0:
        encabezado.append("Sin señales relevantes hasta ahora.")

    cierre = "<i>Contexto informativo, no es recomendación de inversión.</i>"
    panorama = _seccion_panorama(eventos_del_dia, 5)

    mensaje = ""
    for tope in (12, 10, 8, 6, 5, 4, 3, 2, 1):
        bloques = ["\n".join(encabezado)]
        if agenda:
            bloques.append("\n".join(_seccion_agenda(agenda, tope, zona_eventos, zona_resumen)))
        for categoria, titulo in SECCIONES:
            grupo = por_categoria[categoria]
            if not grupo:
                continue
            if categoria in {"anomalia", "reversion"}:
                bloques.append("\n".join(_seccion_social(titulo, grupo, tope)))
            else:
                bloques.append("\n".join(_seccion_noticias(titulo, grupo, tope)))
        if panorama:
            bloques.append("\n".join(panorama))
        bloques.append(cierre)
        mensaje = "\n\n".join(bloques)
        if len(mensaje.encode("utf-16-le")) // 2 <= LIMITE_CARACTERES:
            return mensaje
    return mensaje
