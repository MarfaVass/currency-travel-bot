# -*- coding: utf-8 -*-
"""Дымовой тест всего диалога бота БЕЗ сети и Telegram.

Сообщения и callback-кнопки прокидываются через process_new_messages /
process_new_callback_query — обработчики работают, а отправки подменяются
рекордером. Так отлавливаются «мёртвые» кнопки и тупики State-машины.

Запуск:  python smoke_flow_test.py
"""

import json
import types as pytypes

from dotenv import load_dotenv
import telebot
from telebot import types as tg

load_dotenv()
import os
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN") or "123:test"

import bot as bot_module
import current_api

CHAT = 555000111

class FakeMessage:
    """Минимальный двойник Message: chat + from_user + text."""
    id_counter = 5000

    def __init__(self, text: str, chat_id: int = CHAT):
        FakeMessage.id_counter += 1
        self.message_id = FakeMessage.id_counter
        self.chat = pytypes.SimpleNamespace(id=chat_id)
        self.from_user = pytypes.SimpleNamespace(id=chat_id)
        self.text = text
        self.content_type = "text"
        # entities для командных сообщений ('/start'), иначе telebot не разрулит команды
        self.entities = None
        if text.startswith("/"):
            self.entities = [tg.MessageEntity(type="bot_command", offset=0, length=len(text))]

    @staticmethod
    def answer(text, **kwargs):  # заглушка не используется: patch ниже
        raise AssertionError("ответ должен идти через перезаписанный send_message")

class FakeCallback:
    def __init__(self, data: str, message_id: int):
        self.data = data
        self.id = "cb"
        self.message = pytypes.SimpleNamespace(
            chat=pytypes.SimpleNamespace(id=CHAT), message_id=message_id
        )

sent: list[tuple[int, str, object]] = []

def create_fake_bot():
    bot = bot_module.create_bot(TOKEN)
    def fake_send(chat_id, text, **kwargs):
        sent.append((chat_id, text, kwargs.get("reply_markup")))
        return pytypes.SimpleNamespace(message_id=len(sent))
    def fake_photo(chat_id, photo, **kwargs):
        sent.append((chat_id, "<photo>", None))
        return pytypes.SimpleNamespace(message_id=len(sent))
    def fake_edit_markup(chat_id, message_id, **kwargs):
        return None
    def fake_answer_query(callback_id, text=None, **kwargs):
        return None
    bot.send_message = fake_send
    bot.send_photo = fake_photo
    bot.edit_message_reply_markup = fake_edit_markup
    bot.answer_callback_query = fake_answer_query
    return bot

import time

def feed(bot, text: str) -> None:
    bot.process_new_messages([FakeMessage(text)])
    time.sleep(0.6)  # обработчики идут в worker pool — даём очередь отработать

def feed_callback(bot, data: str, message_id: int) -> None:
    bot.process_new_callback_query([FakeCallback(data, message_id)])
    time.sleep(0.6)

def last_text() -> str:
    for text, *_ in reversed([(s[1],) for s in sent]):
        return text
    return ""

def assert_contains(fragment: str, what: str) -> None:
    text = last_text()
    assert fragment in text, f"{what}: ожидал «{fragment}» в ответе, получил: {text!r}"
    print(f"  ✅ {what}")

def run():
    bot = create_fake_bot()
    # Фейковый курс: тест гнёт ЛОГИКУ диалога, не лимиты API (детерминированно)
    current_api.get_current_rate = lambda source=None, currencies=None: {
        code: 0.0125 for code in (currencies or [])
    }
    current_api.convert_currency = lambda amount, from_code, to_code: amount * 80.0

    print("— /start:")
    feed(bot, "/start")
    assert_contains("Путеводный кошелёк", "меню")

    print("— 🧳 новые страны (кнопка меню):")
    feed_callback(bot, "newtrip", len(sent))
    assert_contains("Из какой страны выезжаешь", "кнопка нового путешествия")
    feed(bot, "Россия")
    assert_contains("Базовая валюта: RUB", "страна выезда")
    feed(bot, "Турция")
    assert_contains("Как будешь менять?", "выбор способа")

    print("─ 🔀 кросс через USD:")
    feed_callback(bot, "rate_cross", len(sent))
    assert_contains("через какую валюту", "вопрос промежуточной")
    feed_callback(bot, "crosscur_USD", len(sent))
    try:
        assert_contains("Чистая математика", "три строки курса")
        assert_contains("Подходит?", "кнопки подтверждения")
    except AssertionError:
        note = last_text()
        if "Лимит" in note or "не отвечает" in note:
            print(f"  ⏳ API-лимит поймали — курс дошли до: {note!r}")
            return
        raise

    print("─ ✅ курс подходит → дни → сумма:")
    feed_callback(bot, "rate_ok", len(sent))
    assert_contains("На сколько дней", "дни")
    feed(bot, "7")
    assert_contains("Сколько берёшь с собой", "сумма")
    feed(bot, "100000")
    assert_contains("Путешествие №", "создано")
    assert_contains("Дневной лимит", "лимит")

    print("─ 💰 траты с категорией:")
    feed(bot, "500")
    assert_contains("Куда записать?", "категория")
    feed_callback(bot, "expcat_0", len(sent))
    assert_contains("✅ еда", "запись траты")
    assert_contains("Остаток", "баланс после траты")

    print("─ 🗂 Мои путешествия:")
    feed_callback(bot, "trips", len(sent))
    assert_contains("Твои путешествия", "список путешествий")
    feed_callback(bot, "switch_1", len(sent))
    assert_contains("Остаток", "переключение активного")

    print("─ 💱 тестовый курс + «авто»:")
    feed_callback(bot, "setrate", len(sent))
    feed(bot, "12.5")
    assert_contains("Тестовый курс принят", "ручной курс")
    feed(bot, "100")
    assert_contains("тестируем с ручным курсом", "расход по ручному курсу")
    feed_callback(bot, "expcat_1", len(sent))
    feed_callback(bot, "setrate", len(sent))
    feed(bot, "авто")
    assert_contains("Снова реальный курс", "возврат realtime")

    print()
    print("✅ Дымовой тест всего диалога пройден: кнопки wired, тупиков нет")

if __name__ == "__main__":
    run()
