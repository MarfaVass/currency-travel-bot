# -*- coding: utf-8 -*-
"""SQLite-хранилище «миникошелька»: путешествия, балансы, расходы.

Каждый пользователь видит только свои путешествия; активное хранится отдельно.
"""

import os
import sqlite3
from datetime import datetime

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
            is_active       INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    try:
        connection.execute("ALTER TABLE trips ADD COLUMN manual_rate REAL")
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
             start_amount_home: float) -> int:
    """Создаёт путешествие (сделав его активным) и возвращает id."""
    connection = _connect()
    try:
        connection.execute(
            "UPDATE trips SET is_active = 0 WHERE user_id = ?", (user_id,)
        )
        cursor = connection.execute(
            """
            INSERT INTO trips (user_id, home_country, home_currency,
                               abroad_country, abroad_currency, rate,
                               balance_home, balance_abroad, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                user_id, home_country, home_currency,
                abroad_country, abroad_currency, rate,
                start_amount_home, start_amount_home / rate,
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
            "abroad_currency, rate, balance_home, balance_abroad, is_active, manual_rate "
            "FROM trips WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    finally:
        connection.close()


def active_trip(user_id: int):
    """Активное путешествие или None."""
    connection = _connect()
    try:
        return connection.execute(
            "SELECT id, home_country, home_currency, abroad_country, "
            "abroad_currency, rate, balance_home, balance_abroad, manual_rate "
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


def add_expense(user_id: int, amount_abroad: float, rate: float):
    """Добавляет расход по переданному курсу; возвращает (updated_trip, amount_home).

    rate передаёт вызывающий (бот): реальный с /live или ручной тестовый.
    """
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
            "INSERT INTO expenses (trip_id, amount_abroad, amount_home) VALUES (?, ?, ?)",
            (trip[0], amount_abroad, amount_home),
        )
        connection.commit()
        updated = active_trip(user_id)
        return updated, amount_home
    finally:
        connection.close()


def expenses_of(user_id: int, limit: int = 10):
    """Расходы активного путешествия, свежие сверху."""
    connection = _connect()
    try:
        trip = active_trip(user_id)
        if trip is None:
            return []
        return connection.execute(
            "SELECT amount_abroad, amount_home, created_at FROM expenses "
            "WHERE trip_id = ? ORDER BY id DESC LIMIT ?",
            (trip[0], limit),
        ).fetchall()
    finally:
        connection.close()


def now_text() -> str:
    """Текущее время для сообщений (одна точка для всего проекта)."""
    return datetime.now().strftime("%d.%m %H:%M")
