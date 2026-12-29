import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional


@dataclass
class AlertaGuardada:
    identificador: str
    categoria: str
    empresa: Optional[str]
    titulo: str
    detalle: str
    prioridad: str
    momento: datetime


class AlmacenResumen:
    def __init__(self, ruta: str | Path = "resumen.db", solo_en_memoria: bool = False):
        self.ruta = Path(ruta)
        if solo_en_memoria:
            self.conexion = sqlite3.connect(":memory:")
            if self.ruta.exists():
                origen = sqlite3.connect(self.ruta)
                origen.backup(self.conexion)
                origen.close()
        else:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            self.conexion = sqlite3.connect(self.ruta)

        self.conexion.execute(
            """
            CREATE TABLE IF NOT EXISTS alertas (
                identificador TEXT PRIMARY KEY,
                categoria TEXT NOT NULL,
                empresa TEXT,
                titulo TEXT NOT NULL,
                detalle TEXT NOT NULL,
                prioridad TEXT NOT NULL,
                momento TEXT NOT NULL
            )
            """
        )
        self.conexion.execute(
            """
            CREATE TABLE IF NOT EXISTS resumenes_enviados (
                horario TEXT PRIMARY KEY,
                enviado_en TEXT NOT NULL
            )
            """
        )
        self.conexion.commit()

    def guardar_alerta(self, alerta: AlertaGuardada) -> bool:
        cursor = self.conexion.execute(
            """
            INSERT OR IGNORE INTO alertas
            (identificador, categoria, empresa, titulo, detalle, prioridad, momento)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                alerta.identificador,
                alerta.categoria,
                alerta.empresa,
                alerta.titulo,
                alerta.detalle,
                alerta.prioridad,
                alerta.momento.isoformat(),
            ),
        )
        self.conexion.commit()
        return cursor.rowcount > 0

    def obtener_alertas(self, inicio: datetime, fin: datetime) -> list[AlertaGuardada]:
        cursor = self.conexion.execute(
            """
            SELECT identificador, categoria, empresa, titulo, detalle, prioridad, momento
            FROM alertas
            WHERE momento >= ? AND momento <= ?
            ORDER BY momento DESC
            """,
            (inicio.isoformat(), fin.isoformat()),
        )
        return [
            AlertaGuardada(
                identificador=fila[0],
                categoria=fila[1],
                empresa=fila[2],
                titulo=fila[3],
                detalle=fila[4],
                prioridad=fila[5],
                momento=datetime.fromisoformat(fila[6]),
            )
            for fila in cursor.fetchall()
        ]

    def fue_enviado(self, horario: datetime) -> bool:
        cursor = self.conexion.execute(
            "SELECT 1 FROM resumenes_enviados WHERE horario = ?",
            (horario.isoformat(timespec="minutes"),),
        )
        return cursor.fetchone() is not None

    def registrar_envio(self, horario: datetime, enviado_en: datetime) -> None:
        self.conexion.execute(
            "INSERT OR REPLACE INTO resumenes_enviados (horario, enviado_en) VALUES (?, ?)",
            (horario.isoformat(timespec="minutes"), enviado_en.isoformat()),
        )
        self.conexion.commit()

    def limpiar_antiguos(self, ahora: datetime, dias: int = 30) -> None:
        corte = (ahora - timedelta(days=dias)).isoformat()
        self.conexion.execute("DELETE FROM alertas WHERE momento < ?", (corte,))
        self.conexion.execute("DELETE FROM resumenes_enviados WHERE horario < ?", (corte,))
        self.conexion.commit()

    def cerrar(self) -> None:
        self.conexion.close()
