"""Tests del bot de Telegram (sin internet)."""

import logging
from typing import Any

import pytest

from broker.notifier.telegram import MAX_MESSAGE_LENGTH, TelegramNotifier


class FakeTelegram:
    def __init__(self, updates: list[dict[str, Any]] | None = None) -> None:
        self.updates = updates or []
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, method: str, payload: dict[str, Any]) -> Any:
        self.calls.append((method, payload))
        return self.updates if method == "getUpdates" else {}


def _message(update_id: int, chat_id: int, text: str) -> dict[str, Any]:
    return {"update_id": update_id, "message": {"chat": {"id": chat_id}, "text": text}}


def test_send_truncates_long_messages() -> None:
    fake = FakeTelegram()
    TelegramNotifier("token", "42", fake).send("x" * 10_000)
    method, payload = fake.calls[0]
    assert method == "sendMessage"
    assert payload["chat_id"] == "42"
    assert len(payload["text"]) == MAX_MESSAGE_LENGTH


def test_only_commands_from_my_chat_are_accepted() -> None:
    fake = FakeTelegram(
        [
            _message(7, 42, "/Parar@MiBot ahora"),
            _message(8, 999, "/reanudar"),
            _message(9, 42, "hola"),
            _message(10, 42, "/"),
            {"update_id": 11, "edited_message": {}},
        ]
    )
    bot = TelegramNotifier("token", "42", fake)
    assert bot.poll_commands() == ["parar"]
    fake.updates = []
    bot.poll_commands()
    assert fake.calls[-1][1]["offset"] == 12  # no vuelve a leer los anteriores


def test_failures_do_not_raise_nor_leak_the_token(caplog: pytest.LogCaptureFixture) -> None:
    def broken(method: str, payload: dict[str, Any]) -> Any:
        raise OSError("https://api.telegram.org/botSECRET/sendMessage")

    bot = TelegramNotifier("SECRET", "42", broken)
    with caplog.at_level(logging.DEBUG):
        bot.send("hola")
        assert bot.poll_commands() == []
    assert "OSError" in caplog.text
    assert "SECRET" not in caplog.text
