from unittest.mock import Mock, patch

from src.notifier.telegram import enviar_telegram


def test_enviar_telegram_arma_payload_html(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-prueba")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")
    monkeypatch.setenv("DRY_RUN", "false")

    respuesta = Mock()
    respuesta.raise_for_status.return_value = None

    with patch("src.notifier.telegram.requests.post", return_value=respuesta) as publicar:
        enviado = enviar_telegram("⚠️ <b>Reunión de la Fed</b> en 30 min", silenciar=True)

    assert enviado is True
    publicar.assert_called_once()
    argumentos, nombrados = publicar.call_args
    assert argumentos[0] == "https://api.telegram.org/bottoken-prueba/sendMessage"
    payload = nombrados["json"]
    assert payload["chat_id"] == "12345"
    assert payload["parse_mode"] == "HTML"
    assert payload["disable_notification"] is True
    assert payload["disable_web_page_preview"] is True
    assert "Reunión de la Fed" in payload["text"]
    assert nombrados["timeout"] == 10


def test_enviar_telegram_en_simulacion_no_llama_red(monkeypatch, capsys):
    monkeypatch.setenv("DRY_RUN", "true")
    with patch("src.notifier.telegram.requests.post") as publicar:
        enviado = enviar_telegram("alerta de prueba", silenciar=False, modo_simulacion=True)
    assert enviado is True
    publicar.assert_not_called()
    assert "alerta de prueba" in capsys.readouterr().out
