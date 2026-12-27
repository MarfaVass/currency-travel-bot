# -*- coding: utf-8 -*-
"""Telegram-бот «Путеводный кошелёк» на pyTelegramBotAPI (урок VPd05).

Миникошелёк путешественника: страны -> курс -> стартовый баланс -> расходы
в валюте места -> балансы в двух валютах. Меню inline + слэш-команды-дублёр.
"""

import json

import matplotlib
matplotlib.use("Agg")  # рендер в память, без окон — импорт и бекенд настраиваем ОДИН раз при старте
import matplotlib.pyplot as plt

from dotenv import load_dotenv
import telebot
from telebot import types

import current_api
import database

# --- Кнопки -------------------------------------------------------------------

CMD_NEWTRIP = "🧳 Создать новое путешествие"
CMD_TRIPS = "🗂 Мои путешествия"
CMD_BALANCE = "💰 Баланс"
CMD_HISTORY = "🧾 История расходов"
CMD_SETRATE = "💱 Изменить курс"
CMD_HELP = "ℹ️ Что ты умеешь"

# Категории трат и их иконки (клавиатура выбора)
EXPENSE_CATEGORIES = ["🍔 еда", "🏛 музеи", "🚕 такси", "🎁 сувениры", "🎬 развлекатель", "🗂 другое"]
# «чистые» ключи категорий без иконок (в базу пишем их)
CATEGORY_KEYS = ["еда", "музеи", "такси", "сувениры", "развлечения", "другое"]

MENU_MARKUP = telebot.types.InlineKeyboardMarkup()
MENU_MARKUP.row(telebot.types.InlineKeyboardButton("🧳 Новое путешествие", callback_data="newtrip"))
MENU_MARKUP.row(telebot.types.InlineKeyboardButton("🗂 Мои путешествия", callback_data="trips"))
MENU_MARKUP.row(
    telebot.types.InlineKeyboardButton("💰 Баланс", callback_data="balance"),
    telebot.types.InlineKeyboardButton("🧾 История", callback_data="history"),
)
MENU_MARKUP.row(
    telebot.types.InlineKeyboardButton("💱 Курс", callback_data="setrate"),
    telebot.types.InlineKeyboardButton("📉 Динамика курса", callback_data="chart"),
)
MENU_MARKUP.row(telebot.types.InlineKeyboardButton("📊 Диаграмма трат", callback_data="pie"))
MENU_MARKUP.row(telebot.types.InlineKeyboardButton("ℹ️ Что ты умеешь", callback_data="help"))

RATE_YES = types.InlineKeyboardMarkup()
RATE_YES.row(
    types.InlineKeyboardButton("✅ Меняю по официальному", callback_data="rate_ok"),
    types.InlineKeyboardButton("💱 Введу обменный", callback_data="rate_manual"),
)

HOW_EXCHANGE = types.InlineKeyboardMarkup()
HOW_EXCHANGE.row(
    types.InlineKeyboardButton("💸 Оценочно: по официальному", callback_data="rate_direct")
)
HOW_EXCHANGE.row(
    types.InlineKeyboardButton("💱 Обменял: свой курс", callback_data="rate_manual"),
    types.InlineKeyboardButton("🔀 Кросс-курс", callback_data="rate_cross"),
)

CROSS_RATE_YES = types.InlineKeyboardMarkup()
CROSS_RATE_YES.row(
    types.InlineKeyboardButton("✅ Считаю по официальному кроссу", callback_data="rate_ok"),
    types.InlineKeyboardButton("💱 Введу обменник: сколько TRY за 1 USD", callback_data="crossleg_manual"),
)

CROSS_SUGGEST = types.InlineKeyboardMarkup()
CROSS_SUGGEST.row(
    types.InlineKeyboardButton("🇺🇸 USD", callback_data="crosscur_USD"),
    types.InlineKeyboardButton("🇪🇺 EUR", callback_data="crosscur_EUR"),
)
CROSS_SUGGEST.row(
    types.InlineKeyboardButton("🇬🇧 GBP", callback_data="crosscur_GBP"),
    types.InlineKeyboardButton("🇨🇳 CNY", callback_data="crosscur_CNY"),
)


def help_text() -> str:
    return (
        "👋 Я «Путеводный кошелёк» — миникошелёк для путешествий.\n\n"
        "1️⃣ Создай путешествие: страны, курс, на сколько дней и сколько денег\n"
        "2️⃣ Бот посчитает дневной лимит и покажет баланс в двух валютах\n"
        "3️⃣ пиши в чат любые числа — это траты; выбери категорию\n"
        "4️⃣ 📊 диаграмма трат и 📉 динамика курса — в меню\n"
        "💱 «Курс» — фактический курс твоего обменника (расчёты фактические);\n"
        "   «авто» возвращает официальному API — расчёты оценочные\n"
        "🔀 Кросс-курс предлагается при создании поездки, после валюты\n\n"
        "Команды-дублёры: /newtrip /trips /balance /history /setrate /chart /pie"
    )


def trips_to_text(trip) -> str:
    """Краткая строка описания путешествия (кортеж из базы)."""
    return (f"№{trip[0]} · {trip[1]} → {trip[3]} · курс: 1 {trip[4]} = "
            f"{trip[5]:.4f} {trip[2]}"
            + (" — активно" if trip[8] else ""))


def create_bot(token: str) -> telebot.TeleBot:
    """Собирает бота; отдельно — чтобы импорт не требовал токена."""
    bot = telebot.TeleBot(token)

    dialogs: dict[int, dict] = {}

    def get_state(message) -> dict:
        """Стат диалога для user_id (или message.from_user.id)."""
        user_id = message.from_user.id if not hasattr(message, "chat") or message.chat is None else message.chat.id
        return dialogs.get(user_id, {})

    def set_state(user_id: int, state: dict | None) -> None:
        if state is None:
            dialogs.pop(user_id, None)
        else:
            dialogs[user_id] = state

    # --- Старт и меню ---------------------------------------------------------

    @bot.message_handler(commands=["start", "help"])
    def handle_start(message) -> None:
        bot.send_message(
            message.chat.id,
            help_text() + "\n\nВыбери действие:",
            reply_markup=MENU_MARKUP,
        )

    def menu_callback(callback) -> None:
        answer_menu(callback.message.chat.id, callback.data)

    def answer_menu(chat_id: int, action: str) -> None:
        if action == "help" or action == "/start":
            bot.send_message(chat_id, help_text(), reply_markup=MENU_MARKUP)
        elif action == "newtrip" or action == "/newtrip":
            start_newtrip(chat_id)
        elif action == "trips" or action == "/switch":
            show_trips(chat_id)
        elif action == "balance" or action == "/balance":
            show_balance(chat_id)
        elif action == "history" or action == "/history":
            show_history(chat_id)
        elif action == "setrate" or action == "/setrate":
            start_setrate(chat_id)

    @bot.callback_query_handler(
        func=lambda callback: not callback.data.startswith(
            ("rate_", "expense_", "switch_", "expcat_", "crosscur_", "crossleg_",
         "country_", "currency_", "chart", "pie")
        )
    )
    def handle_callback(callback) -> None:
        message = callback.message
        dialogs.pop(message.chat.id, None)
        answer_menu(message.chat.id, callback.data)
        bot.answer_callback_query(callback.id)

    def handle_switch_callback(callback) -> None:
        """Кнопки «Мои путешествия»: переключить активное."""
        chat_id = callback.message.chat.id
        try:
            trip_id = int(callback.data.split("_")[1])
        except (ValueError, IndexError):
            bot.answer_callback_query(callback.id, "Не понял путешествие")
            return
        database.set_active(trip_id, chat_id)
        dialogs.pop(chat_id, None)
        show_balance(chat_id)
        bot.answer_callback_query(callback.id)

    bot.callback_query_handler(func=lambda callback: callback.data.startswith("switch_"))(handle_switch_callback)

    # --- Поток «новое путешествие» -------------------------------------------

    def start_newtrip(chat_id: int) -> None:
        set_state(chat_id, {"flow": "home_country", "data": {}})
        bot.send_message(chat_id, "🧳 Из какой страны выезжаешь? (Например: Россия)")

    @bot.message_handler(commands=["newtrip"])
    def handle_newtrip(message) -> None:
        start_newtrip(message.chat.id)

    def start_setrate(chat_id: int) -> None:
        trip = database.active_trip(chat_id)
        if trip is None:
            bot.send_message(chat_id, "Нет активного путешествия — сначала создай 🧳")
            return
        set_state(chat_id, {"flow": "setrate", "data": {}})
        current_note = (
            "сейчас ОФИЦИАЛЬНЫЙ (расходы по живому API)"
            if trip[8] is None
            else f"твой ОБМЕННЫЙ (расходы по обменнику)"
        )
        bot.send_message(
            chat_id,
            f"💰 Активный курс — {current_note}: 1 {trip[4]} = {trip[5]:.4f} {trip[2]}.\n\n"
            "💱 Введи свой ОБМЕННЫЙ курс (сколько рублей за 1 "
            f"{trip[4]} дают в твоём обменнике — обычно больше официального).\n"
            "«Авто» — вернуться к официальному курсу.",
        )

    @bot.message_handler(commands=["setrate"])
    def handle_setrate(message) -> None:
        start_setrate(message.chat.id)

    @bot.message_handler(commands=["balance"])
    def handle_balance_command(message) -> None:
        show_balance(message.chat.id)

    @bot.message_handler(commands=["history"])
    def handle_history_command(message) -> None:
        show_history(message.chat.id)

    @bot.message_handler(commands=["switch"])
    def handle_switch(message) -> None:
        show_trips(message.chat.id)

    def show_trips(chat_id: int) -> None:
        trips = database.trips_of(chat_id)
        if not trips:
            bot.send_message(chat_id, "Путешествий пока нет. Создай первое 🧳")
            return
        keyboard = types.InlineKeyboardMarkup()
        for trip in trips:
            label = f"№{trip[0]}: {trip[1]} → {trip[3]} ({"активно" if trip[8] else "переключить"})"
            keyboard.row(types.InlineKeyboardButton(label, callback_data=f"switch_{trip[0]}"))
        bot.send_message(chat_id, "🗂 Твои путешествия (нажми, чтобы переключить):", reply_markup=keyboard)

    def show_balance(chat_id: int) -> None:
        trip = database.active_trip(chat_id)
        if trip is None:
            bot.send_message(chat_id, "Нет активного путешествия — создай 🧳", reply_markup=MENU_MARKUP)
            return
        bot.send_message(
            chat_id,
            f"💰 №{trip[0]}: {trip[1]} → {trip[3]}\n"
            f"Курс: 1 {trip[4]} = {trip[5]:.4f} {trip[2]}\n"
            f"\nОстаток: {trip[7]:.2f} {trip[4]} = {trip[6]:.2f} {trip[2]}",
            reply_markup=MENU_MARKUP,
        )

    def show_history(chat_id: int) -> None:
        trip = database.active_trip(chat_id)
        if trip is None:
            bot.send_message(chat_id, "Нет активного путешествия — создай 🧳", reply_markup=MENU_MARKUP)
            return
        rows = database.expenses_of(chat_id, limit=10)
        if not rows:
            bot.send_message(chat_id, f"Расходов в №{trip[0]} пока нет. Пиши суммы в чат!")
            return
        lines = [f"🧾 История №{trip[0]} (последние):\n"]
        for amount_abroad, amount_home, created, category, rate in rows:
            lines.append(
                f"• {amount_abroad:.2f} {trip[4]} = {amount_home:.2f} {trip[2]} · "
                f"{category or 'без категории'} · курс {rate:.4f} · {created}"
            )
        bot.send_message(chat_id, "\n".join(lines))

    # --- Выбор страны и валюты без ручного ввода кодов ---------------------------

    def start_exchange_pick(chat_id: int, data: dict, country_name: str, currencies: list[str]) -> None:
        """Страна известна: если валют несколько — выбор, если одна — сразу способ обмена."""
        data["abroad_country"] = country_name
        data["currency_options"] = currencies
        if len(currencies) == 1:
            proceed_exchange_pick(chat_id, data, currencies[0])
            return
        currency_keyboard = types.InlineKeyboardMarkup()
        for code in currencies:
            currency_keyboard.row(
                types.InlineKeyboardButton(
                    f"{code} — как в обменниках", callback_data=f"currency_{code}"
                )
            )
        # ВАЖНО: переводим стейт в exchange_pick, иначе нажатие валюты отбьётся «Устарело»
        set_state(chat_id, {"flow": "exchange_pick", "data": data})
        bot.send_message(
            chat_id,
            f"⚖️ В {country_name} официально ходят несколько валют — какую берём?",
            reply_markup=currency_keyboard,
        )

    def proceed_exchange_pick(chat_id: int, data: dict, currency_code: str) -> None:
        """Валюта выбрана: спрашиваем способ обмена (прямой или кросс-курс)."""
        data["abroad_currency"] = currency_code
        data.pop("currency_options", None)
        state = dialogs.get(chat_id, {"flow": "exchange_pick", "data": data, "pinned_code": currency_code})
        state["flow"], state["data"], state["pinned_code"] = "exchange_pick", data, currency_code
        set_state(chat_id, state)
        bot.send_message(
            chat_id,
            f"Валюта: {currency_code}. Как ведём расходы — "
            "ОЦЕНОЧНО по официальному курсу (я найду его через API), "
            "или ФАКТИЧЕСКИ по курсу твоего обменника?",
            reply_markup=HOW_EXCHANGE,
        )

    def handle_country_suggestion(callback) -> None:
        """Кнопка-подсказка похожей страны."""
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "abroad_country":
            bot.answer_callback_query(callback.id, "Устарело")
            return
        country_name = callback.data.split("country_")[1]
        data = state["data"]
        data["abroad_country"] = country_name
        start_exchange_pick(chat_id, data, country_name, current_api.currency_for_country(country_name))
        bot.answer_callback_query(callback.id)

    def handle_currency_option(callback) -> None:
        """Выбор из двух официальных валют страны."""
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "exchange_pick" or "currency_options" not in state["data"]:
            bot.answer_callback_query(callback.id, "Устарело")
            return
        code = callback.data.split("currency_")[1]
        proceed_exchange_pick(chat_id, state["data"], code)
        bot.answer_callback_query(callback.id, f"Берём {code}")

    bot.callback_query_handler(func=lambda call: call.data.startswith("country_"))(handle_country_suggestion)
    bot.callback_query_handler(func=lambda call: call.data.startswith("currency_"))(handle_currency_option)

    # --- Диалоги ---------------------------------------------------------------

    def show_rate_confirm(chat_id: int, data: dict) -> None:
        """Показывает ОФИЦИАЛЬНЫЙ курс — он информационный; просит выбрать,
        как ведём расходы: оценочно по официальному или фактически по обменному."""
        lines = []
        if data.get("cross_currency"):
            intermediate = data["cross_currency"]
            leg1, leg2, cross = data["cross_legs"]
            lines += [
                f"🏦 ОФИЦИАЛЬНЫЙ КУРС (exchangerate.host, через {intermediate}):",
                f"1️⃣ Дома: 1 RUB = {leg1:.4f} {intermediate}  (меняешь рубли на доллары)",
                f"2️⃣ На месте: 1 {intermediate} = {leg2:.4f} {data['abroad_currency']}  "
                f"(доллары на {data['abroad_currency']})",
                f"💵 Информационный кросс: 1 {data['abroad_currency']} = {data['rate']:.4f} RUB\n",
                f"Ты летишь с {intermediate} в кармане — если обменник на месте дал "
                f"хуже официального, введёшь свой фактический:",
            ]
        else:
            lines = [
                "🏦 ОФИЦИАЛЬНЫЙ КУРС (exchangerate.host):",
                f"1 RUB = {data['live_reverse']:.4f} {data['abroad_currency']}",
                f"💵 Информационно: 1 {data['abroad_currency']} = {data['rate']:.4f} RUB\n",
            ]
        lines.append(
            "Как ведём расходы: оценочно по официальному — или ты уже обменял и скажешь фактический?"
        )
        if data.get("cross_currency"):
            # Второй обмен происходит ЗА ГРАНИЦЕЙ: обменный вводится как
            # «сколько TRY за 1 USD», а не «сколько RUB за 1 TRY»
            confirm_markup = CROSS_RATE_YES
        else:
            confirm_markup = RATE_YES
        set_state(chat_id, {"flow": "rate_confirm", "data": data})
        bot.send_message(chat_id, "\n".join(lines), reply_markup=confirm_markup)

    def start_rate_fetch(chat_id: int, data: dict, currency_code: str) -> None:
        """Единая точка: запрос курса RUB -> код валюты; успех — сразу матемитика."""
        data["abroad_currency"] = currency_code
        rate_result = current_api.get_current_rate(
            source=data["home_currency"], currencies=[currency_code]
        )
        if isinstance(rate_result, str):
            set_state(chat_id, {"flow": "exchange_pick", "data": data, "pinned_code": currency_code})
            bot.send_message(chat_id, rate_result)
            return
        rate = rate_result.get(currency_code)
        if not rate or not isinstance(rate, (int, float)) or rate <= 0:
            set_state(chat_id, {"flow": "exchange_pick", "data": data, "pinned_code": currency_code})
            bot.send_message(
                chat_id,
                f"Курс RUB → {currency_code} недоступен. "
                "Можно задать его вручную кнопкой ✍️.",
            )
            return
        # /live даёт «сколько валюты места за 1 RUB» (RUBCNY=0.0818);
        # в проекте курс хранится «сколько RUB за 1 валюты места»
        data["rate"] = 1 / float(rate)
        data["live_reverse"] = float(rate)
        show_rate_confirm(chat_id, data)

    @bot.message_handler(content_types=["text"])
    def handle_text(message) -> None:
        chat_id = message.chat.id
        state = get_state(message)

        if state.get("flow") == "home_country":
            # Базовая валюта всегда RUB (рублевый кошелёк);
            # страна выезда — для подписи путешествия
            state["data"]["home_country"] = message.text.strip()
            state["data"]["home_currency"] = "RUB"
            state["flow"] = "abroad_country"
            set_state(chat_id, state)
            bot.send_message(
                chat_id,
                f"Базовая валюта: RUB (рублёвый кошелёк, {message.text.strip()}).\n"
                "🌍 В какую страну летишь?"
            )

        elif state.get("flow") == "abroad_country":
            data = state["data"]
            data["abroad_country"] = message.text.strip()
            options = current_api.currency_for_country(message.text)
            if not options:
                # Не просим коды валют: подсказываем похожие страны кнопками
                suggestions = current_api.suggest_countries(message.text)
                keyboard = types.InlineKeyboardMarkup()
                for name in suggestions:
                    keyboard.row(types.InlineKeyboardButton(name.title(), callback_data=f"country_{name}"))
                if suggestions:
                    bot.send_message(
                        chat_id,
                        f"Такой страны нет в списке. Может, ты имеешь в виду:",
                        reply_markup=keyboard,
                    )
                else:
                    bot.send_message(
                        chat_id,
                        "Страну не узнал. Напиши ещё раз (например: Марокко, Турция, Китай)",
                    )
                return
            start_exchange_pick(chat_id, data, message.text.strip(), options)

        elif state.get("flow") == "cross_leg2":
            # Обменник на месте: сколько TRY дают за 1 USD — считаем кросс факт
            try:
                leg2_actual = float(message.text.strip().replace(",", "."))
                assert leg2_actual > 0
            except (ValueError, AssertionError):
                bot.send_message(
                    chat_id,
                    f"Нужно положительное число — сколько {state['data']['abroad_currency']} за 1 "
                    f"{state['data']['cross_currency']} например 50",
                )
                return
            data = state["data"]
            leg1 = data["cross_legs"][0]
            cross = leg1 * leg2_actual  # TRY за 1 RUB фактический
            data["rate"] = 1 / cross    # RUB за 1 TRY фактический
            data["rate_source_note"] = (
                f" (ФАКТИЧЕСКИ по кроссу через {data['cross_currency']}: "
                f"1 RUB = {leg1:.4f} {data['cross_currency']} дома, "
                f"1 {data['cross_currency']} = {leg2_actual:.2f} {data['abroad_currency']} на месте)"
            )
            state["flow"] = "trip_days"
            set_state(chat_id, state)
            bot.send_message(
                chat_id,
                f"💱 ФАКТИЧЕСКИЙ кросс-курс запомнил: 1 {data['abroad_currency']} = "
                f"{data['rate']:.4f} {data['home_currency']}.\nНа сколько дней приезжаешь?",
            )

        elif state.get("flow") == "cross_inter":
            code = message.text.strip().upper()
            if not (code.isalpha() and len(code) == 3):
                bot.send_message(
                    chat_id,
                    "Промежуточная валюта — 3 латинские буквы: USD, EUR, GBP, CNY...",
                )
                return
            fetch_cross(chat_id, state["data"], code)

        elif state.get("flow") == "rate_fetched":
            data = state["data"]
            state["flow"] = "rate_confirm"
            set_state(chat_id, state)
            lines = []
            if data.get("cross_currency"):
                intermediate = data["cross_currency"]
                leg1, leg2, cross = data["cross_legs"]
                lines += [
                    f"💱 Чистая математика через {intermediate}:",
                    f"1️⃣ Меняем: 1 RUB = {leg1:.4f} {intermediate}",
                    f"2️⃣ Далее: 1 {intermediate} = {leg2:.4f} {data['abroad_currency']}",
                    f"💵 Итог: 1 {data['abroad_currency']} = {data['rate']:.4f} RUB",
                    f"(столько рублей стоит одна {data['abroad_currency']}; "
                    f"1 RUB ≈ {data['live_reverse']:.4f} {data['abroad_currency']})\nПодходит?",
                ]
            else:
                lines = [
                    "💱 Чистая математика курсов:",
                    f"1 RUB = {data['live_reverse']:.4f} {data['abroad_currency']}",
                    f"💵 Итог: 1 {data['abroad_currency']} = {data['rate']:.4f} RUB\nПодходит?",
                ]
            bot.send_message(
                chat_id,
                "\n".join(lines),
                reply_markup=RATE_YES,
            )

        elif state.get("flow") in ("manual_rate", "setrate"):
            data = state["data"]  # единая точка: обе ветки используют данные диалога
            word = message.text.strip().lower()
            if state["flow"] == "setrate" and word in ("авто", "auto", "official", "официальный"):
                trip = database.active_trip(chat_id)
                database.update_rate(chat_id, trip[5], manual=False)
                bot.send_message(
                    chat_id,
                    "🏦 Снова официальное: расходы считаются по живому ответу exchangerate.host",
                    reply_markup=MENU_MARKUP,
                )
                set_state(chat_id, None)
                return
            try:
                manual_rate = float(message.text.strip().replace(",", "."))
                assert manual_rate > 0
            except (ValueError, AssertionError):
                bot.send_message(chat_id, "Нужно положительное число (например, 110.5) или слово «авто»")
                return
            if state["flow"] == "setrate":
                database.update_rate(chat_id, manual_rate, manual=True)
                trip = database.active_trip(chat_id)
                set_state(chat_id, None)
                bot.send_message(
                    chat_id,
                    f"💱 ОБМЕННЫЙ КУРС принят: 1 {trip[4]} = {trip[5]:.4f} {trip[2]}.\n"
                    "Расходы считаются по твоему обменнику.\n"
                    "Вернуть официальный — 💱 Курс → напиши «авто».",
                    reply_markup=MENU_MARKUP,
                )
                return
            state["data"]["rate"] = manual_rate
            state["data"]["rate_source_note"] = (
                f" (по твоему ОБМЕННОМУ курсу 1 {data['abroad_currency']} = {manual_rate:.4f} RUB)"
            )
            state["flow"] = "trip_days"
            set_state(chat_id, state)
            bot.send_message(
                chat_id,
                f"💱 ОБМЕННЫЙ КУРС запомнил и буду считать по нему: "
                f"1 {data['abroad_currency']} = {manual_rate:.4f} {data['home_currency']}.\n"
                "На сколько дней приезжаешь? (для дневного лимита)",
            )

        elif state.get("flow") == "trip_days":
            try:
                days = int(message.text.strip())
                assert days > 0
            except (ValueError, AssertionError):
                bot.send_message(chat_id, "Нужно целое число дней, например 7")
                return
            state["data"]["days"] = days
            state["flow"] = "start_amount"
            set_state(chat_id, state)
            data = state["data"]
            bot.send_message(
                chat_id,
                f"Записал: {days} дн. Сколько берёшь с собой в {data['home_currency']}? "
                "(стартовая сумма путешествия)",
            )

        elif state.get("flow") == "start_amount":
            try:
                amount = float(message.text.strip().replace(",", "."))
                assert amount > 0
            except (ValueError, AssertionError):
                bot.send_message(chat_id, "Нужно положительное число, например 200000 или 200000.50")
                return
            data = state["data"]
            trip_id = database.add_trip(
                user_id=chat_id,
                home_country=data["home_country"],
                home_currency=data["home_currency"],
                abroad_country=data["abroad_country"],
                abroad_currency=data["abroad_currency"],
                rate=data["rate"],
                start_amount_home=amount,
                days=data["days"],
                cross_currency=data.get("cross_currency"),
                rate_is_manual=bool(data.get("rate_source_note")),
            )
            set_state(chat_id, None)
            trip = database.active_trip(chat_id)
            daily = trip[7] / max(1, trip[9])
            cross_note = f" (кросс-курс через {trip[11]})" if trip[11] else ""
            bot.send_message(
                chat_id,
                f"🧳 Путешествие №{trip_id} создано!\n\n"
                f"{trip[1]} → {trip[3]} · на {trip[9]} дн.{cross_note}\n"
                f"Курс: 1 {trip[4]} = {trip[5]:.4f} {trip[2]}\n"
                f"Стартовый баланс: {trip[6]:.2f} {trip[2]} = {trip[7]:.2f} {trip[4]}\n"
                f"📅 Дневной лимит: ≈ {daily:.2f} {trip[4]} в день\n\n"
                "Пиши суммы расходов в чат (в валюте места)",
                reply_markup=MENU_MARKUP,
            )

        else:
            parse_number(message)

    # --- Выбор способа обмена: прямой или кросс-курс ---------------------------

    def handle_exchange_choice(callback) -> None:
        """Кнопки: ОЦЕНОЧНО по официальному / КРОСС / обменный ФАКТИЧЕСКИ.
        rate_manual допустим из двух потоков: сразу после валюты (exchange_pick)
        и после показа официального (rate_confirm) — логика одна."""
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        flow = state.get("flow")
        if flow not in ("exchange_pick", "rate_confirm"):
            bot.answer_callback_query(callback.id, "Устарело — начни заново")
            return
        data = state["data"]
        code = state.get("pinned_code") or data.get("abroad_currency", "")
        if callback.data == "rate_direct":
            start_rate_fetch(chat_id, data, code)
        elif callback.data == "rate_cross":
            data["abroad_currency"] = code
            set_state(chat_id, {"flow": "cross_inter", "data": data})
            bot.send_message(
                chat_id,
                f"🔀 Кросс-курс: через какую валюту меняешь RUB → {code}?\n"
                "(обычно USD или EUR — как в обменнике)",
                reply_markup=CROSS_SUGGEST,
            )
        elif callback.data == "crossleg_manual":
            # Кросс-маршрут: обменный вводится как «сколько валюты места за 1 промежуточной»
            set_state(chat_id, {"flow": "cross_leg2", "data": data})
            bot.send_message(
                chat_id,
                f"💱 Сколько {data['abroad_currency']} дают за 1 {data['cross_currency']} "
                "в обменнике на месте? (обычно меньше официального)",
            )
        else:  # rate_manual — фактический обменный курс (в любом из потоков)
            data["abroad_currency"] = code
            set_state(chat_id, {"flow": "manual_rate", "data": data})
            bot.send_message(
                chat_id,
                f"💱 Введи свой ОБМЕННЫЙ курс — сколько рублей за 1 {code} "
                "дают в твоём обменнике (обычно больше официального). "
                "Напиши «авто», если хочешь вернуться к официальному.",
            )
        bot.answer_callback_query(callback.id)

    def fetch_cross(chat_id: int, data: dict, intermediate: str) -> None:
        """Кросс-курс чистой математикой: обе официальные пары одним запросом."""
        if intermediate == data.get("abroad_currency"):
            bot.send_message(
                chat_id,
                f"промежуточная == конечная ({intermediate}) — тогда это прямой курс: "
                "выбери 💱 в предыдущем меню",
            )
            return
        data["cross_currency"] = intermediate
        result = current_api.get_current_rate(
            source=data["home_currency"], currencies=[intermediate, data["abroad_currency"]]
        )
        if isinstance(result, str):
            set_state(chat_id, {"flow": "cross_inter", "data": data})
            bot.send_message(chat_id, result)
            return
        leg1 = result.get(intermediate)   # сколько промежуточной за 1 RUB
        leg2 = result.get(data["abroad_currency"])  # сколько конечной за 1 RUB
        if not leg1 or not leg2 or leg1 <= 0 or leg2 <= 0:
            bot.send_message(
                chat_id,
                f"Не вышло: пары RUB→{intermediate} или RUB→{data['abroad_currency']} нет в ответе.",
            )
            return
        leg1, leg2 = float(leg1), float(leg2)
        cross = leg2 / leg1          # сколько конечной за 1 промежуточной
        data["rate"] = 1 / leg2      # сколько RUB за 1 конечной
        data["live_reverse"] = leg2
        data["cross_legs"] = (leg1, cross, leg2)
        show_rate_confirm(chat_id, data)

    def handle_cross_currency(callback) -> None:
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "cross_inter":
            bot.answer_callback_query(callback.id, "Устарело — начни заново")
            return
        intermediate = callback.data.split("crosscur_")[1]
        fetch_cross(chat_id, state["data"], intermediate)
        bot.answer_callback_query(callback.id)

    bot.callback_query_handler(func=lambda call: call.data.startswith("crosscur_"))(handle_cross_currency)
    bot.callback_query_handler(func=lambda call: call.data == "crossleg_manual")(handle_exchange_choice)

    # --- Кнопки подтверждения курса и расхода ---------------------------------

    def handle_rate_confirm(callback) -> None:
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "rate_confirm":
            bot.answer_callback_query(callback.id, "Устарело — начни заново")
            return
        data = state["data"]  # обе ветки используют валюту места — достаём один раз
        if callback.data == "rate_ok":
            state["flow"] = "trip_days"
            set_state(chat_id, state)
            bot.edit_message_reply_markup(
                chat_id, callback.message.message_id
            )
            bot.send_message(
                chat_id,
                f"🏦 Оценочно по официальному. На сколько дней приезжаешь в "
                f"{data['abroad_country']}? (для дневного лимита)",
            )
        else:  # rate_manual — фактический обменный курс
            state["flow"] = "manual_rate"
            set_state(chat_id, state)
            bot.send_message(
                chat_id,
                f"💱 Введи свой ОБМЕННЫЙ курс — сколько рублей за 1 {data['abroad_currency']} "
                "дают в твоём обменнике (обычно больше официального). "
                "Напиши «авто», если хочешь вернуться к официальному.",
            )
        bot.answer_callback_query(callback.id)

    def register_callback(name: str, func) -> None:
        # отдельный обработчик с приоритетом над общим меню
        bot.callback_query_handler(func=lambda call: call.data.startswith(name))(func)

    # Регистрации: кнопки подтверждения и выбора способа обмены — конкретные до общих
    bot.callback_query_handler(func=lambda call: call.data == "rate_ok")(handle_rate_confirm)
    bot.callback_query_handler(
        func=lambda call: call.data in ("rate_direct", "rate_cross", "rate_manual")
    )(handle_exchange_choice)

    def resolve_live_rate(trip):
        """Курс для расчёта трат: как реально менял пользователь.
        Ручной тестовый курс > кросс-курс (если указана промежуточная) > прямой с API
        > сохранённый (при сбоях). Пометка объясняет, чем посчитано."""
        manual = trip[8]
        if manual:  # режим тестирования: руками заданный курс
            return manual, " (ФАКТИЧЕСКИ, по твоему обменному курсу)"
        cross = trip[11]
        if cross:  # кросс-маршрут: обе пары одним запросом, чистая математика
            result = current_api.get_current_rate(
                source=trip[2], currencies=[cross, trip[4]]
            )
            if isinstance(result, str):
                return trip[5], f" (по сохранённому курсу {trip[5]:.4f} — {result.strip('[!]')})"
            leg1 = result.get(cross)
            leg2 = result.get(trip[4])
            if leg1 and leg2 and leg1 > 0 and leg2 > 0:
                leg2 = float(leg2)
                rate = 1 / leg2
                note = (
                    f" (кросс-курс ОФИЦИАЛЬНЫЙ через {cross}: 1 RUB = {float(leg1):.4f} {cross}, "
                    f"1 {cross} = {leg2 / float(leg1):.4f} {trip[4]})"
                )
                return rate, note
            return trip[5], f" (по сохранённому курсу {trip[5]:.4f} — пары кросса не отдались)"
        live = current_api.get_current_rate(source=trip[4], currencies=[trip[2]])
        if isinstance(live, str):
            return trip[5], f" (по сохранённому курсу {trip[5]:.4f} — {live.strip('[!]')})"
        rate = float(live.get(trip[2], 0) or 0)
        if rate <= 0:
            return trip[5], f" (по сохранённому курсу {trip[5]:.4f} — сервис не отдал курс)"
        return rate, " (ОЦЕНОЧНО, по официальному курсу API)"

    def parse_number(message) -> None:
        """Число в чате = траты в валюте места; конвертация по живому курсу,
        затем выбор категории кнопкой."""
        chat_id = message.chat.id
        trip = database.active_trip(chat_id)
        if trip is None:
            bot.send_message(chat_id, "Нет активного путешествия. Создай 🧳", reply_markup=MENU_MARKUP)
            return
        try:
            amount = float(message.text.strip().replace(",", "."))
            assert amount > 0
        except (ValueError, AssertionError):
            bot.send_message(chat_id, "Не понял сумму. Пиши, например: 50 или 50.5")
            return
        rate_used, note = resolve_live_rate(trip)
        converted = amount * rate_used

        # Предупреждение ДО записи: эта трата превысит дневную норму?
        limit_note = ""
        if (trip[9] or 0) > 0 and trip[7] > 0:
            spent_before = database.today_spent(trip[0])
            passed = database.elapsed_days(trip)
            remaining = max(1, trip[9] - passed)
            day_norm = trip[7] / remaining
            limit_note = f"📅 Дневная норма: {day_norm:.2f} {trip[4]}, сегодня уже потрачено {spent_before:.2f}\n"
            if spent_before + amount > day_norm:
                limit_note += "⚠️ ВНИМАНИЕ: эта трата превысит дневную норму!\n"
        category_keyboard = types.InlineKeyboardMarkup()
        for start in range(0, len(EXPENSE_CATEGORIES), 2):
            row = telebot.types.InlineKeyboardMarkup()
            category_keyboard.row(
                *(
                    telebot.types.InlineKeyboardButton(
                        EXPENSE_CATEGORIES[start + shift],
                        callback_data=f"expcat_{start + shift}",
                    )
                    for shift in range(2)
                    if start + shift < len(EXPENSE_CATEGORIES)
                )
            )
        set_state(chat_id, {"flow": "expense_confirm", "data": {"amount": amount, "rate": rate_used}})
        category_keyboard.row(
            types.InlineKeyboardButton("❌ Не считать / 🏠 Меню", callback_data="expcat_cancel")
        )
        bot.send_message(
            chat_id,
            f"{amount:.2f} {trip[4]} ≈ {converted:.2f} {trip[2]}{note}\n\n"
            + limit_note
            + "Куда записать?",
            reply_markup=category_keyboard,
        )

    def handle_category_expense(callback) -> None:
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "expense_confirm":
            bot.answer_callback_query(callback.id, "Уж неактуально")
            return
        if callback.data == "expcat_cancel":
            set_state(chat_id, None)
            bot.answer_callback_query(callback.id, "Не записал")
            bot.send_message(
                chat_id,
                "Ок, не считаем 🙂",
                reply_markup=MENU_MARKUP,
            )
            return
        try:
            index = int(callback.data.split("_")[1])
            category = CATEGORY_KEYS[index]
        except (ValueError, IndexError):
            bot.answer_callback_query(callback.id, "Не понял категорию")
            return
        amount = state["data"]["amount"]
        rate_used = state["data"]["rate"]
        updated, amount_home = database.add_expense(chat_id, amount, rate_used, category)
        set_state(chat_id, None)
        bot.answer_callback_query(callback.id, f"Записано: {category}")
        daily_note = daily_limit_note(updated)
        bot.send_message(
            chat_id,
            f"✅ {category}: -{amount:.2f} {updated[4]} = -{amount_home:.2f} {updated[2]}\n\n"
            f"Остаток: {updated[7]:.2f} {updated[4]} = {updated[6]:.2f} {updated[2]}\n"
            + daily_note,
            reply_markup=MENU_MARKUP,
        )

    bot.callback_query_handler(func=lambda call: call.data.startswith("expcat_"))(handle_category_expense)

    def daily_limit_note(trip) -> str:
        """Трекер дневного лимита: план на день vs потрачено сегодня."""
        days = trip[9] or 0
        if days <= 0:
            return ""
        if trip[7] <= 0:
            return (
                f"💸 Бюджет поездки исчерпан: перерасход {abs(trip[7]):.2f} {trip[4]}. "
                "Дневной лимит больше не делится — можно создать новое путешествие 🧳"
            )
        passed = database.elapsed_days(trip)
        remaining_days = max(1, days - passed)
        daily_budget = trip[7] / remaining_days
        spent_today = database.today_spent(trip[0])
        note = f"📅 Дневной лимит ≈ {daily_budget:.2f} {trip[4]} (осталось {remaining_days} дн.)"
        if spent_today > daily_budget:
            note += (
                f"\n🚨 ПРОЕХАЛИ дневную норму: сегодня израсходовано {spent_today:.2f} "
                f"при лимите {daily_budget:.2f} {trip[4]}!"
            )
        elif spent_today:
            note += f"\nСегодня потрачено {spent_today:.2f} {trip[4]}"
        return note

    def rates_chart_image(trip) -> bytes | None:
        """PNG-график динамики курса по тратам."""
        import io
        import matplotlib.dates as mdates
        from datetime import datetime as dt

        history = database.rates_history(trip[0])
        if len(history) < 2:
            return None
        timestamps = [dt.fromisoformat(row[1]) for row in history]
        values = [row[0] for row in history]
        figure, axis = plt.subplots(figsize=(7, 3.4))
        axis.plot(timestamps, values, marker="o", color="#7a4a00")
        axis.set_title(f"Динамика курса {trip[4]} → {trip[2]} по твоим тратам")
        axis.set_ylabel(f"{trip[2]} за 1 {trip[4]}")
        axis.grid(alpha=0.3)
        axis.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m %H:%M"))
        figure.autofmt_xdate()
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png", dpi=130, bbox_inches="tight")
        plt.close(figure)
        return buffer.getvalue()

    def expenses_pie_image(trip) -> bytes | None:
        """PNG круглая диаграмма трат по категориям."""
        import io
        totals = database.category_totals(trip[0])
        if not totals:
            return None
        labels = [row[0] for row in totals]
        sizes = [row[1] for row in totals]
        figure, axis = plt.subplots(figsize=(5.4, 4.2))
        axis.pie(sizes, labels=labels, autopct=lambda percent: f"{percent:.0f}%", startangle=90)
        axis.set_title(f"Траты по категориям ({trip[4]})")
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png", dpi=130, bbox_inches="tight")
        plt.close(figure)
        return buffer.getvalue()

    def handle_chart(callback) -> None:
        chat_id = callback.message.chat.id
        trip = database.active_trip(chat_id)
        if trip is None:
            bot.send_message(chat_id, "Нет активного путешествия — создай 🧳")
        else:
            image = rates_chart_image(trip)
            if image is None:
                bot.send_message(chat_id, "Нужно минимум 2 траты — появится график курса 📉")
            else:
                bot.send_photo(chat_id, photo=image)
        bot.answer_callback_query(callback.id)

    def handle_pie(callback) -> None:
        chat_id = callback.message.chat.id
        trip = database.active_trip(chat_id)
        if trip is None:
            bot.send_message(chat_id, "Нет активного путешествия — создай 🧳")
        else:
            image = expenses_pie_image(trip)
            if image is None:
                bot.send_message(chat_id, "Трат пока нет — нечего рисовать 📊")
            else:
                bot.send_photo(chat_id, photo=image)
                lines = [f"• {category}: {total:.2f} {trip[4]}" for category, total in database.category_totals(trip[0])]
                bot.send_message(chat_id, "📊 По категориям:\n" + "\n".join(lines))
        bot.answer_callback_query(callback.id)

    bot.callback_query_handler(func=lambda call: call.data == "chart")(handle_chart)
    bot.callback_query_handler(func=lambda call: call.data == "pie")(handle_pie)

    def answer_menu(chat_id: int, action: str) -> None:
        if action == "help" or action == "/start":
            bot.send_message(chat_id, help_text(), reply_markup=MENU_MARKUP)
        elif action == "newtrip" or action == "/newtrip":
            start_newtrip(chat_id)
        elif action == "trips" or action == "/switch":
            show_trips(chat_id)
        elif action == "balance" or action == "/balance":
            show_balance(chat_id)
        elif action == "history" or action == "/history":
            show_history(chat_id)
        elif action == "setrate" or action == "/setrate":
            start_setrate(chat_id)

    return bot
