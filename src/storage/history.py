import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from src.models import Event


class HistoryDB:
    def __init__(self, path: str | Path = "history.db"):
        self.ruta = Path(path)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.ruta)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS eventos (
                id TEXT PRIMARY KEY,
                empresa TEXT,
                tipo TEXT,
                titulo TEXT,
                descripcion TEXT,
                hora_evento TEXT,
                importancia TEXT,
                sentimiento REAL,
                fuente TEXT,
                url TEXT
            )
            """
        )
        self.conn.commit()

    def guardar(self, event: Event) -> None:
        hora_evento = event.hora_evento
        if hora_evento.tzinfo is not None:
            hora_evento = hora_evento.replace(tzinfo=None)
        self.conn.execute(
            """
            INSERT OR IGNORE INTO eventos
            (id, empresa, tipo, titulo, descripcion, hora_evento,
             importancia, sentimiento, fuente, url)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.id,
                event.empresa,
                event.tipo,
                event.titulo,
                event.descripcion,
                hora_evento.isoformat(),
                event.importancia,
                event.sentimiento,
                event.fuente,
                event.url,
            ),
        )
        self.conn.commit()

    def limpiar_antiguos(self, dias: int = 30) -> None:
        corte = (datetime.now() - timedelta(days=dias)).isoformat()
        self.conn.execute("DELETE FROM eventos WHERE hora_evento < ?", (corte,))
        self.conn.commit()

    def _fila_a_evento(self, fila: tuple) -> Event:
        hora = datetime.fromisoformat(fila[5])
        return Event(
            id=fila[0],
            tipo=fila[2],
            empresa=fila[1],
            titulo=fila[3] or "",
            descripcion=fila[4] or "",
            hora_evento=hora,
            importancia=fila[6] or "baja",
            sentimiento=fila[7],
            fuente=fila[8] or "",
            url=fila[9],
            metadata={},
        )

    def obtener_por_empresa(self, empresa: str, dias: int = 7) -> list[Event]:
        corte = (datetime.now() - timedelta(days=dias)).isoformat()
        cursor = self.conn.execute(
            "SELECT * FROM eventos WHERE empresa = ? AND hora_evento > ?",
            (empresa, corte),
        )
        return [self._fila_a_evento(fila) for fila in cursor.fetchall()]

    def obtener_entre(self, inicio: datetime, fin: datetime) -> list[Event]:
        cursor = self.conn.execute(
            "SELECT * FROM eventos WHERE hora_evento >= ? AND hora_evento <= ? ORDER BY hora_evento DESC",
            (inicio.isoformat(), fin.isoformat()),
        )
        return [self._fila_a_evento(fila) for fila in cursor.fetchall()]

    def obtener_sociales(self, empresa: Optional[str] = None, dias: int = 7) -> list[Event]:
        corte = (datetime.now() - timedelta(days=dias)).isoformat()
        if empresa:
            cursor = self.conn.execute(
                "SELECT * FROM eventos WHERE tipo = 'social' AND empresa = ? AND hora_evento > ?",
                (empresa, corte),
            )
        else:
            cursor = self.conn.execute(
                "SELECT * FROM eventos WHERE tipo = 'social' AND hora_evento > ?",
                (corte,),
            )
        return [self._fila_a_evento(fila) for fila in cursor.fetchall()]

    def promedio_menciones_por_hora(self, empresa: str, dias: int = 7) -> float:
        eventos = [
            evento
            for evento in self.obtener_sociales(empresa, dias=dias)
            if evento.tipo == "social"
        ]
        if not eventos:
            return 0.0
        horas = max(dias * 24, 1)
        return len(eventos) / horas

    def cerrar(self) -> None:
        self.conn.close()
