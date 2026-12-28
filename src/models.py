from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional


@dataclass
class Event:
    id: str
    tipo: Literal["macro", "empresa", "social"]
    empresa: Optional[str]
    titulo: str
    descripcion: str
    hora_evento: datetime
    importancia: Literal["alta", "media", "baja"]
    sentimiento: Optional[float]
    fuente: str
    url: Optional[str]
    metadata: dict = field(default_factory=dict)


@dataclass
class Alerta:
    prioridad: Literal["alta", "media", "baja"]
    mensaje: str
    silenciar: bool
    identificador: str = ""
    empresa: Optional[str] = None
    tipo: str = ""
