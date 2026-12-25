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

import colorama  # noqa: E402

colorama.just_fix_windows_console()
CYAN, GREEN, DIM, RESET, BOLD = "\033[96m", "\033[92m", "\033[2m", "\033[0m", "\033[1m"

bot = create_bot(BOT_TOKEN)

if __name__ == "__main__":
    width = 52
    line = lambda: print(f"{DIM}{'─' * width}{RESET}")
    print()
    print(f"{CYAN}{BOLD}╭{'─' * width}╮{RESET}")
    print(f"{DIM}│{RESET}  🧳 {'ПУТЕВОДНЫЙ КОШЕЛЁК':^47} {DIM}│{RESET}")
    print(f"{DIM}│{RESET}  {'Telegram-миникошелёк · exchangerate.host':^45} {DIM}│{RESET}")
    print(f"{CYAN}{BOLD}╰{'─' * width}╯{RESET}")
    print()
    line()
    print(f"  {GREEN}●{RESET}  Бот на связи: {BOLD}@{bot.get_me().username}{RESET} (long polling, Ctrl+C — стоп)")
    print(f"  {GREEN}●{RESET}  Валютный ключ: {BOLD}ok{RESET} (бесплатный тариф, экономим лимиты)")
    print(f"  {GREEN}●{RESET}  База: {database.DB_FILE}")
    line()
    print(f"  {CYAN}Как протестировать:{RESET}")
    module_lines = [
        "1. В Telegram: /start -> 🧳 Новое путешествие",
        "2. Страны -> курс -> дни -> стартовая сумма",
        "3. Пиши числа в чат — это траты (живой курс + категории)",
        "4. 📊 диаграмма трат · 📉 динамика курса · 💱 тестовый курс",
    ]
    for module_line in module_lines:
        print(f"  {module_line}")
    line()
    print()
    bot.infinity_polling(skip_pending=True)
