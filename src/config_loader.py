import os
from pathlib import Path
from typing import Any

import yaml


def directorio_raiz() -> Path:
    return Path(__file__).resolve().parent.parent


def _leer_yaml(ruta: Path) -> dict[str, Any]:
    with ruta.open(encoding="utf-8") as archivo:
        contenido = yaml.safe_load(archivo) or {}
    if not isinstance(contenido, dict):
        raise ValueError(f"El archivo {ruta} debe contener un objeto YAML")
    return contenido


def _exigir_clave(datos: dict[str, Any], clave: str, archivo: str) -> None:
    if clave not in datos:
        raise ValueError(f"Falta la clave '{clave}' en {archivo}")


def cargar_configuracion(directorio_base: Path | None = None) -> dict[str, Any]:
    raiz = Path(directorio_base) if directorio_base else directorio_raiz()
    directorio_configuracion = raiz / "config"

    watchlist = _leer_yaml(directorio_configuracion / "watchlist.yaml")
    keywords = _leer_yaml(directorio_configuracion / "keywords.yaml")
    rules = _leer_yaml(directorio_configuracion / "rules.yaml")
    sources = _leer_yaml(directorio_configuracion / "sources.yaml")

    _exigir_clave(watchlist, "empresas", "watchlist.yaml")
    _exigir_clave(keywords, "globales", "keywords.yaml")
    _exigir_clave(rules, "reglas", "rules.yaml")
    _exigir_clave(sources, "calendario", "sources.yaml")
    _exigir_clave(sources, "noticias", "sources.yaml")
    _exigir_clave(sources, "social", "sources.yaml")

    return {
        "raiz": raiz,
        "watchlist": watchlist,
        "keywords": keywords,
        "rules": rules,
        "sources": sources,
        "zona_horaria": os.getenv("TZ", "America/Mexico_City"),
        "nivel_log": os.getenv("LOG_LEVEL", "INFO"),
        "modo_simulacion": os.getenv("DRY_RUN", "false").strip().lower() in {"1", "true", "yes", "si"},
    }


def load_config(directorio_base: Path | None = None) -> dict[str, Any]:
    return cargar_configuracion(directorio_base)
