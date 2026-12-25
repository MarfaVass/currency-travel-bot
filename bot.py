# -*- coding: utf-8 -*-
"""Telegram-бот «Путеводный кошелёк» на pyTelegramBotAPI (урок VPd05).

Миникошелёк путешественника: страны -> курс -> стартовый баланс -> расходы
в валюте места -> балансы в двух валютах. Меню inline + слэш-команды-дублёр.
"""

import json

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
    types.InlineKeyboardButton("✅ Курс подходит", callback_data="rate_ok"),
    types.InlineKeyboardButton("✍️ Ввести вручную", callback_data="rate_manual"),
)


def help_text() -> str:
    return (
        "👋 Я «Путеводный кошелёк» — миникошелёк для путешествий.\n\n"
        "1️⃣ Создай путешествие: страны, курс, на сколько дней и сколько денег\n"
        "2️⃣ Бот посчитает дневной лимит и покажет баланс в двух валютах\n"
        "3️⃣ пиши в чат любые числа — это траты; выбери категорию\n"
        "4️⃣ 📊 диаграмма трат и 📉 динамика курса — в меню\n"
        "💱 «Курс» — тестовый курс обменника, «авто» возвращает официальный\n\n"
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
            ("rate_", "expense_", "switch_", "expcat_", "chart", "pie")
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
        bot.send_message(
            chat_id,
            f"Сейчас курс: 1 {trip[4]} = {trip[5]:.4f} {trip[2]}.\n"
            "Введи новый курс (сколько домашних дают за 1 валюты места — например, у обменника):",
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

    # --- Диалоги ---------------------------------------------------------------

    @bot.message_handler(content_types=["text"])
    def handle_text(message) -> None:
        chat_id = message.chat.id
        state = get_state(message)

        if state.get("flow") == "home_country":
            currency = current_api.currency_for_country(message.text)
            if currency is None:
                bot.send_message(
                    chat_id,
                    f"Валюта для «{message.text}» не в списке популярных стран.\n"
                    "Попробуй: Россия, Турция, Китай, Италия, ОАЭ, Таиланд...",
                )
                return
            state["data"]["home_country"], state["data"]["home_currency"] = message.text, currency
            state["flow"] = "abroad_country"
            set_state(chat_id, state)
            bot.send_message(chat_id, f"Валюта: {currency}. А в какую страну летишь?")

        elif state.get("flow") == "abroad_country":
            currency = current_api.currency_for_country(message.text)
            if currency is None:
                bot.send_message(
                    chat_id,
                    f"Валюта для «{message.text}» не в списке. Попробуй другую страну.",
                )
                return
            data = state["data"]
            data["abroad_country"], data["abroad_currency"] = message.text, currency
            rate_result = current_api.get_current_rate(
                source=data["home_currency"], currencies=[data["abroad_currency"]]
            )
            if isinstance(rate_result, str):
                set_state(chat_id, None)
                bot.send_message(chat_id, rate_result)
                return
            rate = rate_result.get(data["abroad_currency"])
            # /live отдаёт «сколько валюты места за 1 домашней» (RUBCNY=0.0818);
            # внутри проекта храним «сколько домашней за 1 валюты места» (12.23 RUB за CNY)
            if not rate or not isinstance(rate, (int, float)) or rate <= 0:
                bot.send_message(
                    chat_id,
                    f"Курс {data['home_currency']} → {currency} недоступен, введи его сам "
                    f"(сколько {data['home_currency']} дают за 1 {currency}, как у обменника):",
                )
                state["flow"] = "manual_rate"
                set_state(chat_id, state)
                return
            real_rate = 1 / float(rate)
            data["rate"] = real_rate
            state["flow"] = "rate_confirm"
            set_state(chat_id, state)
            bot.send_message(
                chat_id,
                f"💱 Актуальный курс: 1 {data['abroad_currency']} = {real_rate:.4f} {data['home_currency']}\n"
                f"(1 {data['home_currency']} ≈ {float(rate):.4f} {data['abroad_currency']})\n"
                "Подходит?",
                reply_markup=RATE_YES,
            )

        elif state.get("flow") in ("manual_rate", "setrate"):
            word = message.text.strip().lower()
            if state["flow"] == "setrate" and word in ("авто", "auto", "realtime", "реальный"):
                trip = database.active_trip(chat_id)
                database.update_rate(chat_id, trip[5], manual=False)
                bot.send_message(
                    chat_id,
                    "💱 Снова реальный курс: расходы считаются по живому ответу exchangerate.host",
                    reply_markup=MENU_MARKUP,
                )
                set_state(chat_id, None)
                return
            try:
                manual_rate = float(message.text.strip().replace(",", "."))
                assert manual_rate > 0
            except (ValueError, AssertionError):
                bot.send_message(chat_id, "Нужно положительное число (например, 104) или слово «авто»")
                return
            if state["flow"] == "setrate":
                database.update_rate(chat_id, manual_rate, manual=True)
                trip = database.active_trip(chat_id)
                set_state(chat_id, None)
                bot.send_message(
                    chat_id,
                    f"💱 Тестовый курс принят: 1 {trip[4]} = {trip[5]:.4f} {trip[2]}.\n"
                    "Расходы сейчас считаются по нему. Вернуть реальный — напиши «авто» в «Изменить курс».",
                    reply_markup=MENU_MARKUP,
                )
                return
            state["data"]["rate"] = manual_rate
            state["flow"] = "rate_confirm"
            set_state(chat_id, state)
            data = state["data"]
            bot.send_message(
                chat_id,
                f"💱 Ручной курс: 1 {data['abroad_currency']} = {manual_rate:.4f} {data['home_currency']}\n"
                "Подходит?",
                reply_markup=RATE_YES,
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
            )
            set_state(chat_id, None)
            trip = database.active_trip(chat_id)
            daily = trip[7] / max(1, trip[9])
            bot.send_message(
                chat_id,
                f"🧳 Путешествие №{trip_id} создано!\n\n"
                f"{trip[1]} → {trip[3]} · на {trip[9]} дн.\n"
                f"Курс: 1 {trip[4]} = {trip[5]:.4f} {trip[2]}\n"
                f"Стартовый баланс: {trip[6]:.2f} {trip[2]} = {trip[7]:.2f} {trip[4]}\n"
                f"📅 Дневной лимит: ≈ {daily:.2f} {trip[4]} в день\n\n"
                "Пиши суммы расходов в чат (в валюте места)",
                reply_markup=MENU_MARKUP,
            )

        else:
            parse_number(message)

    # --- Кнопки подтверждения курса и расхода ---------------------------------

    def handle_rate_confirm(callback) -> None:
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "rate_confirm":
            bot.answer_callback_query(callback.id, "Устарело — начни заново")
            return
        if callback.data == "rate_ok":
            state["flow"] = "trip_days"
            set_state(chat_id, state)
            data = state["data"]
            bot.edit_message_reply_markup(
                chat_id, callback.message.message_id
            )
            bot.send_message(
                chat_id,
                f"Отлично! На сколько дней приезжаешь в {data['abroad_country']}? "
                "(чтобы я разделил бюджет на дневной лимит)",
            )
        else:  # rate_manual
            state["flow"] = "manual_rate"
            set_state(chat_id, state)
            bot.send_message(chat_id, "Введи курс вручную (сколько домашних за 1 валюты места):")
        bot.answer_callback_query(callback.id)

    def register_callback(name: str, func) -> None:
        # отдельный обработчик с приоритетом над общим меню
        bot.callback_query_handler(func=lambda call: call.data.startswith(name))(func)

    register_callback("rate_", handle_rate_confirm)

    def pending_expense_callback(callback) -> None:
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "expense_confirm":
            bot.answer_callback_query(callback.id, "Уже неактуально")
            return
        if callback.data == "expense_yes":
            amount = state["data"]["amount"]
            rate_used = state["data"]["rate"]
            updated, amount_home = database.add_expense(chat_id, amount, rate_used)
            set_state(chat_id, None)
            bot.send_message(
                chat_id,
                f"✅ Записал: -{amount:.2f} {updated[4]}\n\n"
                f"Остаток: {updated[7]:.2f} {updated[4]} = {updated[6]:.2f} {updated[2]}",
            )
        else:
            set_state(chat_id, None)
            bot.send_message(chat_id, "Ок, не считаем 🙂")
        bot.answer_callback_query(callback.id)

    register_callback("expense_", pending_expense_callback)

    def resolve_live_rate(trip):
        """Реальный курс (source = валюта места) | (сохранённый курс + пометка)."""
        manual = trip[8]
        if manual:  # режим тестирования: руками заданный курс
            return manual, " (тестируем с ручным курсом)"
        live = current_api.get_current_rate(source=trip[4], currencies=[trip[2]])
        if isinstance(live, str):
            return trip[5], f" (по сохранённому курсу {trip[5]:.4f} — {live.strip('[!]')})"
        rate = float(live.get(trip[2], 0) or 0)
        if rate <= 0:
            return trip[5], f" (по сохранённому курсу {trip[5]:.4f} — сервис не отдал курс)"
        return rate, " (реальный курс exchangerate.host)"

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
        bot.send_message(
            chat_id,
            f"{amount:.2f} {trip[4]} ≈ {converted:.2f} {trip[2]}{note}\n\n"
            "Куда записать?",
            reply_markup=category_keyboard,
        )

    def handle_category_expense(callback) -> None:
        chat_id = callback.message.chat.id
        state = dialogs.get(chat_id, {})
        if state.get("flow") != "expense_confirm":
            bot.answer_callback_query(callback.id, "Уж неактуально")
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
        )

    bot.callback_query_handler(func=lambda call: call.data.startswith("expcat_"))(handle_category_expense)

    def daily_limit_note(trip) -> str:
        """Трекер дневного лимита: план на день vs потрачено сегодня."""
        days = trip[9] or 0
        if days <= 0:
            return ""
        passed = database.elapsed_days(trip)
        remaining_days = max(1, days - passed)
        daily_budget = trip[7] / remaining_days
        spent_today = database.today_spent(trip[0])
        note = f"📅 Дневной лимит ≈ {daily_budget:.2f} {trip[4]} (осталось {remaining_days} дн.)"
        if spent_today > daily_budget:
            note += f"\n⚠️ Сегодня уже потрачено {spent_today:.2f} — вылет за лимит!"
        elif spent_today:
            note += f"\nСегодня потрачено {spent_today:.2f} {trip[4]}"
        return note

    def rates_chart_image(trip) -> bytes | None:
        """PNG-график динамики курса по тратам."""
        import io
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.dates as mdates
        from datetime import datetime as dt

        history = database.rates_history(trip[0])
        if len(history) < 2:
            return None
        timestamps = [dt.fromisoformat(row[1]) for row in history]
        values = [row[0] for row in history]
        figure, axis = matplotlib.pyplot.subplots(figsize=(7, 3.4))
        axis.plot(timestamps, values, marker="o", color="#7a4a00")
        axis.set_title(f"Динамика курса {trip[4]} → {trip[2]} по твоим тратам")
        axis.set_ylabel(f"{trip[2]} за 1 {trip[4]}")
        axis.grid(alpha=0.3)
        axis.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m %H:%M"))
        figure.autofmt_xdate()
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png", dpi=130, bbox_inches="tight")
        matplotlib.pyplot.close(figure)
        return buffer.getvalue()

    def expenses_pie_image(trip) -> bytes | None:
        """PNG круглая диаграмма трат по категориям."""
        import io
        import matplotlib
        matplotlib.use("Agg")
        totals = database.category_totals(trip[0])
        if not totals:
            return None
        labels = [row[0] for row in totals]
        sizes = [row[1] for row in totals]
        figure, axis = matplotlib.pyplot.subplots(figsize=(5.4, 4.2))
        axis.pie(sizes, labels=labels, autopct=lambda percent: f"{percent:.0f}%", startangle=90)
        axis.set_title(f"Траты по категориям ({trip[4]})")
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png", dpi=130, bbox_inches="tight")
        matplotlib.pyplot.close(figure)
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
                lines = [f"• {category}: {total:.2f} {trip[4]}" for category, total in database.category_totals(chat_id)]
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
