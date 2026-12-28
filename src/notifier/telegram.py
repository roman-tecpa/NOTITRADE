import logging
import os
from typing import Optional

import requests

registro = logging.getLogger(__name__)


def _credenciales() -> tuple[Optional[str], Optional[str]]:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    return token, chat_id


def enviar_telegram(mensaje: str, silenciar: bool = False, modo_simulacion: bool = False) -> bool:
    if modo_simulacion or os.getenv("DRY_RUN", "false").strip().lower() in {"1", "true", "yes", "si"}:
        print(mensaje)
        registro.info("Modo simulación: alerta no enviada a Telegram")
        return True

    token, chat_id = _credenciales()
    if not token or not chat_id:
        registro.error("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": mensaje,
        "parse_mode": "HTML",
        "disable_notification": silenciar,
        "disable_web_page_preview": True,
    }
    try:
        respuesta = requests.post(url, json=payload, timeout=10)
        respuesta.raise_for_status()
        return True
    except requests.RequestException as error:
        registro.error("Error enviando a Telegram: %s", error)
        return False
