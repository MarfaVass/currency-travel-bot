# -*- coding: utf-8 -*-
"""Дымовой тест всего диалога бота БЕЗ сети и Telegram.

Сообщения и callback-кнопки прокидываются через process_new_messages /
process_new_callback_query — обработчики работают, а отправки подменяются
рекордером. Так отлавливаются «мёртвые» кнопки и тупики State-машины.

Запуск:  python smoke_flow_test.py
"""

import json
import logging
import types as pytypes

from dotenv import load_dotenv
import telebot
from telebot import types as tg

logging.basicConfig(level=logging.DEBUG, format="%(levelname)s %(name)s: %(message)s")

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

def feed_callback(bot, data: str, message_id: int, wait: float = 0.6) -> None:
    bot.process_new_callback_query([FakeCallback(data, message_id)])
    time.sleep(wait)  # графикам (matplotlib) нужно больше времени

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
    # Фейковый курс: тест гнёт ЛОГИКУ диалога, не лимиты API (детерминированно).
    # Семантика /live: source -> {код: сколько кода за 1 source}; RUB всегда = 80 за единицу.
    def fake_rate(source=None, currencies=None):
        return {code: (80.0 if code == "RUB" else 0.0125) for code in (currencies or [])}
    current_api.get_current_rate = fake_rate
    current_api.convert_currency = lambda amount, from_code, to_code: amount * 80.0

    print("— /start:")
    feed(bot, "/start")
    assert_contains("Путеводный кошелёк", "меню")

    print("— ℹ️ Помощь (кнопка):")
    feed_callback(bot, "help", len(sent))
    assert_contains("миникошелёк", "справка")

    print("─ 🧳 поездка 1: прямая с ОФИЦИАЛЬНЫМ (Турция):")
    feed_callback(bot, "newtrip", len(sent))
    assert_contains("Из какой страны выезжаешь", "кнопка нового путешествия")
    feed(bot, "Россия")
    assert_contains("Базовая валюта: RUB", "страна выезда")
    feed(bot, "Опечаткавгороде")
    assert_contains("Такой страны нет", "fuzzy-подсказки")
    feed_callback(bot, "country_турция", len(sent))
    assert_contains("Как ведём расходы", "выбор расчёта")
    feed_callback(bot, "rate_direct", len(sent))
    assert_contains("ОФИЦИАЛЬНЫЙ КУРС", "прямой официальный")
    assert_contains("Информационно", "информационное слово")
    feed_callback(bot, "rate_ok", len(sent))
    assert_contains("Оценочно по официальному", "оценочная ветка")
    feed(bot, "7")
    feed(bot, "100000")
    assert_contains("Путешествие №", "создано")
    assert_contains("Дневной лимит", "лимит")

    print("─ 💰 траты: все категории + мусор:")
    feed(bot, "500")
    assert_contains("Куда записать?", "категория")
    assert_contains("(ОЦЕНОЧНО", "пометка оценочного курса")
    feed(bot, "500")
    feed_callback(bot, "expcat_1", len(sent))
    feed(bot, "500")
    feed_callback(bot, "expcat_2", len(sent))
    feed(bot, "бссмыслица123")
    assert_contains("Не понял сумму", "мусор вместо суммы")
    feed(bot, "500")
    feed_callback(bot, "expcat_3", len(sent))
    assert_contains("Бюджет поездки исчерпан", "перерасход поясняется")
    feed(bot, "500")
    feed_callback(bot, "expcat_4", len(sent))
    feed(bot, "500")
    feed_callback(bot, "expcat_5", len(sent))

    print("─ 📉📈 график после 5 трат рисуется сразу:")
    feed_callback(bot, "chart", len(sent), wait=20.0)  # холодный импорт matplotlib самый долгий
    assert_contains("<photo>", "график динамики с тратами")

    print("─ 💱 ветка ОБМЕННОГО курса (Поездка 2, Куба):")
    feed_callback(bot, "newtrip", len(sent))
    feed(bot, "Россия")
    feed(bot, "Куба")
    assert_contains("несколько валют", "двухвалютная Куба")
    feed_callback(bot, "currency_USD", len(sent))
    assert_contains("Как ведём расходы", "выбор расчёта после USD")
    feed_callback(bot, "rate_manual", len(sent))
    assert_contains("ОБМЕННЫЙ курс", "вопрос обменного")
    feed(bot, "96.5")
    assert_contains("запомнил и буду считать по нему", "обменный курс принят")
    assert_contains("На сколько дней", "сразу к дням")
    feed(bot, "10")
    feed(bot, "50000")
    assert_contains("Дневной лимит", "создана по обменному")
    feed(bot, "700")
    assert_contains("(ФАКТИЧЕСКИ", "пометка фактически на трате")
    feed_callback(bot, "expcat_2", len(sent))
    assert_contains("✅ такс", "трата по обменному записана")

    print("─ 🗂 Мои путешествия + переключение + графики на №1:")
    feed_callback(bot, "trips", len(sent))
    assert_contains("Твои путешествия", "список двух поездок")
    feed_callback(bot, "switch_1", len(sent))
    assert_contains("Остаток", "переключение активного")
    feed_callback(bot, "chart", len(sent), wait=4.0)
    assert_contains("<photo>", "график динамики")
    feed_callback(bot, "pie", len(sent), wait=9.0)
    assert_contains("По категориям", "диаграмма + сводка трат")

    print("─ 💱 Изменить курс: обменный и «авто»:")
    feed_callback(bot, "setrate", len(sent))
    assert_contains("Введи свой ОБМЕННЫЙ", "запрос обменного в Курс")
    feed(bot, "97.9")
    assert_contains("Расходы считаются по твоему обменнику", "расчёт переключен на обменный")
    feed_callback(bot, "setrate", len(sent))
    feed(bot, "авто")
    assert_contains("Снова официальное", "возврат официального")

    print("─ 🏦 💰 🧾 ⚠️ служебные кнопки и слэши:")
    feed_callback(bot, "balance", len(sent))
    assert_contains("Остаток", "кнопка Баланса")
    feed_callback(bot, "history", len(sent))
    assert_contains("История", "кнопка Истории")
    feed_callback(bot, "chart", len(sent))
    assert_contains("<photo>", "график вторично")
    feed(bot, "/balance")
    assert_contains("Остаток", "слэш /balance")
    feed(bot, "/history")
    assert_contains("История", "слэш /history")

    print()
    print("✅ Полный прогон всех веток пройден")

if __name__ == "__main__":
    run()
