# -*- coding: utf-8 -*-
"""SQLite-хранилище «миникошелька»: путешествия, балансы, расходы, категории.

Каждый пользователь видит только свои путешествия; активное хранится отдельно.
Расходы хранят категорию и курс на момент траты (для динамики обменников).
"""

import os
import sqlite3
from datetime import datetime, timedelta

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "travel_wallet.db")


def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_FILE, check_same_thread=False)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS trips (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id         INTEGER NOT NULL,
            home_country    TEXT NOT NULL,
            home_currency   TEXT NOT NULL,
            abroad_country  TEXT NOT NULL,
            abroad_currency TEXT NOT NULL,
            rate            REAL NOT NULL,   -- сколько ДОМАШНЕЙ валюты за 1 валюты места
            balance_home    REAL NOT NULL,
            balance_abroad  REAL NOT NULL,
            is_active       INTEGER NOT NULL DEFAULT 0,
            days            INTEGER NOT NULL DEFAULT 0,   -- на сколько дней приехал
            created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    for statement in (
        "ALTER TABLE trips ADD COLUMN manual_rate REAL",
        "ALTER TABLE trips ADD COLUMN days INTEGER",
        "ALTER TABLE trips ADD COLUMN created_at TEXT",
        "ALTER TABLE trips ADD COLUMN cross_currency TEXT",
        "ALTER TABLE expenses ADD COLUMN category TEXT",
        "ALTER TABLE expenses ADD COLUMN rate REAL",
    ):
        try:
            connection.execute(statement)
        except sqlite3.OperationalError:
            pass  # колонка уже есть
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS expenses (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            trip_id       INTEGER NOT NULL,
            amount_abroad REAL NOT NULL,
            amount_home   REAL NOT NULL,
            created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    return connection


def add_trip(user_id: int, home_country: str, home_currency: str,
             abroad_country: str, abroad_currency: str, rate: float,
             start_amount_home: float, days: int, cross_currency: str | None = None,
             rate_is_manual: bool = False) -> int:
    """Создаёт путешествие (сделав его активным) и возвращает id.

    rate_is_manual=True — курс задан пользователем как фактический обменный:
    он фиксируется в manual_rate и траты считаются по нему."""
    connection = _connect()
    try:
        connection.execute(
            "UPDATE trips SET is_active = 0 WHERE user_id = ?", (user_id,)
        )
        cursor = connection.execute(
            """
            INSERT INTO trips (user_id, home_country, home_currency,
                               abroad_country, abroad_currency, rate,
                               balance_home, balance_abroad, is_active, days, created_at,
                               cross_currency, manual_rate)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
            """,
            (
                user_id, home_country, home_currency,
                abroad_country, abroad_currency, rate,
                start_amount_home, start_amount_home / rate,
                days, datetime.now().isoformat(timespec="seconds"),
                cross_currency, float(rate) if rate_is_manual else None,
            ),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        connection.close()


def trips_of(user_id: int):
    """Все путешествия пользователя, свежие сверху."""
    connection = _connect()
    try:
        return connection.execute(
            "SELECT id, home_country, home_currency, abroad_country, "
            "abroad_currency, rate, balance_home, balance_abroad, is_active, "
            "days, created_at, manual_rate, cross_currency "
            "FROM trips WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    finally:
        connection.close()


def active_trip(user_id: int):
    """Активное путешествие или None. Индексы:
    0 id, 1 home_country, 2 home_currency, 3 abroad_country, 4 abroad_currency,
    5 rate, 6 balance_home, 7 balance_abroad, 8 manual_rate, 9 days, 10 created_at,
    11 cross_currency
    """
    connection = _connect()
    try:
        return connection.execute(
            "SELECT id, home_country, home_currency, abroad_country, "
            "abroad_currency, rate, balance_home, balance_abroad, manual_rate, "
            "days, created_at, cross_currency "
            "FROM trips WHERE user_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
    finally:
        connection.close()


def set_active(trip_id: int, user_id: int) -> None:
    """Переключает активное путешествие."""
    connection = _connect()
    try:
        connection.execute(
            "UPDATE trips SET is_active = 0 WHERE user_id = ?", (user_id,)
        )
        connection.execute(
            "UPDATE trips SET is_active = 1 WHERE id = ? AND user_id = ?",
            (trip_id, user_id),
        )
        connection.commit()
    finally:
        connection.close()


def update_rate(user_id: int, rate: float, manual: bool = True) -> None:
    """Курс активного путешествия: manual=True — режим тестирования,
    manual=False — вернуться к реальному курсу (manual_rate сбрасывается)."""
    connection = _connect()
    try:
        trip = active_trip(user_id)
        if trip is None:
            return
        connection.execute(
            "UPDATE trips SET rate = ?, balance_abroad = balance_home / ?, manual_rate = ? "
            "WHERE id = ?",
            (rate, rate, rate if manual else None, trip[0]),
        )
        connection.commit()
    finally:
        connection.close()


def add_expense(user_id: int, amount_abroad: float, rate: float, category: str = "без категории"):
    """Расход по переданному курсу, с категорией. Возвращает (updated_trip, amount_home)."""
    connection = _connect()
    try:
        trip = active_trip(user_id)
        if trip is None:
            return None, None
        amount_home = amount_abroad * rate
        connection.execute(
            "UPDATE trips SET balance_home = balance_home - ?, "
            "balance_abroad = balance_abroad - ? WHERE id = ?",
            (amount_home, amount_abroad, trip[0]),
        )
        connection.execute(
            "INSERT INTO expenses (trip_id, amount_abroad, amount_home, category, rate, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (trip[0], amount_abroad, amount_home, category, rate,
             datetime.now().isoformat(sep=" ", timespec="seconds")),
        )
        connection.commit()
        updated = active_trip(user_id)
        return updated, amount_home
    finally:
        connection.close()


def expenses_of(user_id: int, limit: int = 10):
    """Расходы активного путешествия, свежие сверху: (abroad, home, created, category, rate)."""
    connection = _connect()
    try:
        trip = active_trip(user_id)
        if trip is None:
            return []
        return connection.execute(
            "SELECT amount_abroad, amount_home, created_at, category, rate "
            "FROM expenses WHERE trip_id = ? ORDER BY id DESC LIMIT ?",
            (trip[0], limit),
        ).fetchall()
    finally:
        connection.close()


def rates_history(trip_id: int, limit: int = 20):
    """Курсы на момент трат поездки (по хронологии): [(rate, created_at), ...]."""
    connection = _connect()
    try:
        rows = connection.execute(
            "SELECT rate, created_at FROM expenses WHERE trip_id = ? AND rate IS NOT NULL "
            "ORDER BY id ASC LIMIT ?",
            (trip_id, limit),
        ).fetchall()
        return [(row[0], row[1]) for row in rows]
    finally:
        connection.close()


def category_totals(trip_id: int):
    """Суммы трат в валюте места по категориям поездки."""
    connection = _connect()
    try:
        return connection.execute(
            "SELECT COALESCE(category, 'без категории') AS cat, SUM(amount_abroad) "
            "FROM expenses WHERE trip_id = ? GROUP BY cat ORDER BY 2 DESC",
            (trip_id,),
        ).fetchall()
    finally:
        connection.close()


def today_spent(trip_id: int):
    """Сколько валюты места потрачено сегодня (по ЛОКАЛЬНЫМ датам, не UTC)."""
    connection = _connect()
    try:
        local_today = datetime.now().strftime("%Y-%m-%d")
        row = connection.execute(
            "SELECT SUM(amount_abroad) FROM expenses WHERE trip_id = ? "
            "AND SUBSTR(created_at, 1, 10) = ?",
            (trip_id, local_today),
        ).fetchone()
        return float(row[0] or 0.0)
    finally:
        connection.close()


def elapsed_days(trip) -> int:
    """Сколько полных дней прошло с приезда (0 = сегодня)."""
    created = trip[10]
    if not created:
        return 0
    try:
        start = datetime.fromisoformat(created)
        return max(0, (datetime.now() - start).days)
    except ValueError:
        return 0


def now_text() -> str:
    """Текущее время для сообщений (одна точка для всего проекта)."""
    return datetime.now().strftime("%d.%m %H:%M")
