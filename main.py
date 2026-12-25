# -*- coding: utf-8 -*-
"""Точка входа: python main.py — запуск Telegram-бота «Путеводный кошелёк».

Токены читаются из .env; без них запуск прекращается с подсказкой.
Служебные файлы пишутся в %LOCALAPPDATA% — вне OneDrive.
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RUN_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "TravelWallet"
)
os.makedirs(RUN_DIR, exist_ok=True)
os.chdir(RUN_DIR)  # telebot/SQLite-артефакты — вне синхронизации

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(BASE_DIR, ".env"))

CURRENCY_KEY = os.getenv("CURRENCY_API_KEY")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

missing = [
    name for name, value in (("CURRENCY_API_KEY", CURRENCY_KEY), ("TELEGRAM_BOT_TOKEN", BOT_TOKEN))
    if not value
]
if missing:
    sys.exit(
        "\n[!] Не хватает переменных среды: " + ", ".join(missing) + "\n"
        "    Впиши их в файл .env в папке проекта.\n"
        "    CURRENCY_API_KEY — с exchangerate.host (GET FREE KEY),\n"
        "    TELEGRAM_BOT_TOKEN — от @BotFather (/newbot)."
    )

import current_api  # noqa: E402  (импорты после проверки токенов)
import database
from bot import create_bot, help_text  # noqa: E402

bot = create_bot(BOT_TOKEN)

if __name__ == "__main__":
    print("=" * 50)
    print("Путеводный кошелёк запущен: long polling (Ctrl+C — стоп)")
    print(help_text())
    print(f"БД: {database.DB_FILE}")
    print("=" * 50)
    bot.infinity_polling(skip_pending=True)
