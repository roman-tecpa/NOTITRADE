import sqlite3
from datetime import datetime, timedelta
from pathlib import Path


class DedupDB:
    def __init__(self, path: str | Path = "dedup.db"):
        self.ruta = Path(path)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.ruta)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS enviados (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def existe(self, event_id: str, ventana_horas: int = 24) -> bool:
        corte = (datetime.now() - timedelta(hours=ventana_horas)).isoformat()
        cursor = self.conn.execute(
            "SELECT 1 FROM enviados WHERE id = ? AND timestamp > ?",
            (event_id, corte),
        )
        return cursor.fetchone() is not None

    def registrar(self, event_id: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO enviados (id, timestamp) VALUES (?, ?)",
            (event_id, datetime.now().isoformat()),
        )
        self.conn.commit()

    def limpiar_antiguos(self, ventana_horas: int = 48) -> None:
        corte = (datetime.now() - timedelta(hours=ventana_horas)).isoformat()
        self.conn.execute("DELETE FROM enviados WHERE timestamp < ?", (corte,))
        self.conn.commit()

    def cerrar(self) -> None:
        self.conn.close()
