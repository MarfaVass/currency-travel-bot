# -*- coding: utf-8 -*-
"""API-модуль exchangerate.host: курсы в реальном времени и конвертация (урок VPd05).

Отдельный модуль — по требованию архитектуры: бот не знает про HTTP,
он работает только с функциями отсюда.

Документация: /live (source, currencies), /convert (from, to, amount).
"""

import os

import requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("CURRENCY_API_KEY")

LIVE_URL = "https://api.exchangerate.host/live"
CONVERT_URL = "https://api.exchangerate.host/convert"
TIMEOUT = 10  # секунд
NETWORK_FAIL = "⏳ Сервис курсов не отвечает. Попробуй ещё раз через минуту."
RATE_LIMIT = "⏳ Минутный лимит запросов тарифа — подожди минуту и повтори"

# Популярные направления: страна -> список официальных/фактических валют
# (у части стран их две — бот предложит выбрать)
COUNTRY_CURRENCIES = {
    "россия": ["RUB"],
    "беларусь": ["BYN"],
    "казахстан": ["KZT"],
    "украина": ["UAH"],
    "узбекистан": ["UZS"],
    "киргизия": ["KGS"],
    "азербайджан": ["AZN"],
    "армения": ["AMD"],
    "грузия": ["GEL"],
    "молдова": ["MDL"],
    "таджикистан": ["TJS"],
    "туркменистан": ["TMT"],
    "турция": ["TRY"],
    "кипр": ["EUR"],
    "австрия": ["EUR"],
    "бельгия": ["EUR"],
    "болгария": ["EUR"],
    "венгрия": ["HUF"],
    "германия": ["EUR"],
    "греция": ["EUR"],
    "дания": ["DKK"],
    "ирландия": ["EUR"],
    "испания": ["EUR"],
    "италия": ["EUR"],
    "латвия": ["EUR"],
    "литва": ["EUR"],
    "мальта": ["EUR"],
    "нидерланды": ["EUR"],
    "норвегия": ["NOK"],
    "польша": ["PLN"],
    "португалия": ["EUR"],
    "румыния": ["RON"],
    "сербия": ["RSD"],
    "словакия": ["EUR"],
    "словения": ["EUR"],
    "финляндия": ["EUR"],
    "франция": ["EUR"],
    "хорватия": ["EUR"],
    "черногория": ["EUR"],
    "чехия": ["CZK"],
    "швейцария": ["CHF"],
    "швеция": ["SEK"],
    "эстония": ["EUR"],
    "великобритания": ["GBP"],
    "англия": ["GBP"],
    "исраиль": ["ILS"],
    "оаэ": ["AED"],
    "оаэ эмираты": ["AED"],
    "эмираты": ["AED"],
    "саудовская аравия": ["SAR"],
    "катар": ["QAR"],
    "египет": ["EGP"],
    "марокко": ["MAD"],
    "тунис": ["TND"],
    "иордания": ["JOD"],
    "мальдивы": ["MVR"],
    "шри ланка": ["LKR"],
    "цейлон": ["LKR"],
    "тайланд": ["THB"],
    "таиланд": ["THB"],
    "вьетнам": ["VND"],
    "камбоджа": ["KHR"],
    "малайзия": ["MYR"],
    "сингапур": ["SGD"],
    "индонезия": ["IDR"],
    "бали": ["IDR"],
    "филиппины": ["PHP"],
    "китай": ["CNY"],
    "гонконг": ["HKD"],
    "макао": ["MOP"],
    "япония": ["JPY"],
    "южная корея": ["KRW"],
    "корея": ["KRW"],
    "индия": ["INR"],
    "непал": ["NPR"],
    "монголия": ["MNT"],
    "сша": ["USD"],
    "канада": ["CAD"],
    "мексика": ["MXN"],
    "куба": ["CUP", "USD"],
    "панама": ["USD", "PAB"],
    "зимбабве": ["ZWL", "USD"],
    "сальвадор": ["USD"],
    "доминикана": ["DOP"],
    "ямайка": ["JMD"],
    "багамы": ["BSD"],
    "бразилия": ["BRL"],
    "аргентина": ["ARS"],
    "чили": ["CLP"],
    "перу": ["PEN"],
    "колумбия": ["COP"],
    "уругвай": ["UYU"],
    "юар": ["ZAR"],
    "южная африка": ["ZAR"],
    "австралия": ["AUD"],
    "новая зеландия": ["NZD"],
    "танзания": ["TSH", "TZS"],
    "занзибар": ["TZS"],
    "кения": ["KES"],
    "эфиопия": ["ETB"],
}


def _error_text(data: dict) -> str:
    """Приятный текст ошибки apilayer-формата (success=false, коды из документации)."""
    error = data.get("error", {})
    code = error.get("code")
    error_type = (error.get("type") or "").lower()
    if "rate_limit" in error_type:
        return "⏳ Лимит запросов тарифа на минуту — подожди чуть-чуть и повтори"
    if code == 101:
        return "[!] Ключ exchangerate.host недействителен — проверь CURRENCY_API_KEY в .env"
    if code == 104:
        return "[!] Месячный лимит запросов исчерпан (бесплатный тариф: 100/месяц)"
    if code == 105:
        return "[!] На текущем тарифе этот запрос недоступен (нужен план выше)"
    if code == 106:
        return "[!] По этим валютам ничего не нашлось — проверь коды (EUR, USD, CNY...)"
    if code in (201, 202):
        return "[!] Неверный код валюты — напиши его по-английски (EUR, USD, CNY...)"
    return f"[!] Сервис ответил ошибкой: {error.get('message', 'нет данных')}"


def currency_for_country(country: str) -> list[str]:
    """Страна -> список официальных валют (несколько у мультивалютных). Синонимы тоже."""
    query = country.strip().lower().replace("ё", "е")
    return COUNTRY_CURRENCIES.get(query, [])


def suggest_countries(query: str, limit: int = 4) -> list[str]:
    """Близкие страны для подсказки кнопками (когда прямого совпадения нет)."""
    import difflib
    query = query.strip().lower().replace("ё", "е")
    matches = difflib.get_close_matches(query, COUNTRY_CURRENCIES.keys(), n=limit, cutoff=0.4)
    if not matches:
        matches = [name for name in COUNTRY_CURRENCIES if name.startswith(query[:3])][:limit]
    return matches


def get_current_rate(source: str = "USD", currencies: list[str] | None = None):
    """Курсы в реальном времени: source -> {валюта: курс}. Возвращает dict | текст ошибки."""
    if not API_KEY:
        return "[!] Нет ключа CURRENCY_API_KEY в файле .env"
    currencies = currencies or ["EUR", "GBP", "JPY"]
    try:
        response = requests.get(
            LIVE_URL,
            params={
                "access_key": API_KEY,
                "source": source,
                "currencies": ",".join(currencies),
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException:
        return NETWORK_FAIL
    if response.status_code == 429:
        return RATE_LIMIT
    if response.status_code == 400:
        return "[!] Неверный код валюты — напиши его ISO-кодом: MAD, MOP, BHD, EUR..."
    if response.status_code != 200:
        return f"[!] exchangerate.host код {response.status_code}"
    try:
        data = response.json()
    except ValueError:
        return "⏳ Сервис вернул ответ не в JSON — подожди минуту и повтори"
    if not data.get("success", True):
        return _error_text(data)
    # /live отдаёт парные ключи вида "RUBCNY"; убираем префикс-source
    source_used = data.get("source") or source.upper()
    quotes = {}
    for key, value in data.get("quotes", {}).items():
        if isinstance(value, (int, float)) and key.startswith(source_used):
            quotes[key[len(source_used):]] = value
    return quotes


def convert_currency(amount: float, from_currency: str, to_currency: str):
    """Конвертация: amount -> сумма в to_currency | текст ошибки."""
    if not API_KEY:
        return "[!] Нет ключа CURRENCY_API_KEY в файле .env"
    try:
        response = requests.get(
            CONVERT_URL,
            params={
                "access_key": API_KEY,
                "from": from_currency,
                "to": to_currency,
                "amount": amount,
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException:
        return NETWORK_FAIL
    if response.status_code == 429:
        return RATE_LIMIT
    if response.status_code != 200:
        return f"[!] exchangerate.host код {response.status_code}"
    try:
        data = response.json()
    except ValueError:
        return "⏳ Сервис вернул ответ не в JSON — подожди минуту и повтори"
    if not data.get("success", True):
        return _error_text(data)
    result = data.get("result")
    if result is None:
        return "[!] Не смогла конвертировать эти валюты — проверь коды (EUR, USD, CNY...)"
    return float(result)


# --- Красивый CLI ---------------------------------------------------------------

import colorama  # noqa: E402

colorama.just_fix_windows_console()

CYAN, YELLOW, DIM, RESET = "\033[96m", "\033[93m", "\033[2m", "\033[0m"
GREEN, RED, BOLD = "\033[92m", "\033[91m", "\033[1m"


def _paint(text: str, color: str) -> str:
    return f"{color}{text}{RESET}"


def _box_line(text: str = "", width: int = 46) -> str:
    """Строка рамки: │ текст, выровненный до ширины │"""
    visible = len(text)
    return f"{DIM}│{RESET}{text}{' ' * (width - visible)}{DIM}│{RESET}"


def print_rates_cli(source: str = "RUB", currencies: list[str] | None = None,
                    convert_amount: float = 1000) -> None:
    """Красивая сводка курсов в рамке."""
    currencies = currencies or ["CNY", "EUR", "USD"]
    width = 52
    title = " 💱 Путеводный кошелёк · exchangerate.host "
    print()
    print(_paint("╭" + "─" * (width - 2) + "╮", DIM))
    print(_box_line(_paint(title, CYAN + BOLD), width))
    print(_paint("╰" + "─" * (width - 2) + "╯", DIM))

    result = get_current_rate(source, currencies)
    if isinstance(result, str):
        print(_box_line(_paint(result, RED), width))
    else:
        print(_box_line(f" Курсы 1 {source} =", width))
        for code, value in result.items():
            print(_box_line(f"   • {code}: {_paint(f'{value:.6f}', GREEN)}", width))
    print(_paint("─" * width, DIM))
    print()


def cli_check() -> None:
    """Интерактивная проверка модуля в терминале: живые запросы по твоему выбору."""
    print()
    print(_paint(" 💱 ПРОВЕРКА МОДУЛЯ exchangerate.host ", CYAN + BOLD))
    print(_paint(" ──────────────────────────────────────────────", DIM))
    while True:
        print(_paint(" Что проверяем?", CYAN))
        print("   1 — курсы по базовой валюте (живой /live)")
        print("   2 — конвертация суммы (живой /convert)")
        print("   3 — кросс-курс через промежуточную валюту")
        print("   0 — выход")
        choice = input(_paint(" Выбор: ", YELLOW)).strip()

        if choice == "0":
            print(_paint(" Пока! ✈️", DIM))
            break
        elif choice == "1":
            source = input(" Базовая валюта (напр., RUB): ").strip().upper() or "RUB"
            raw = input(" Какие валюты через запятую (напр., CNY,EUR,USD): ").strip()
            currencies = [code.strip().upper() for code in raw.split(",") if code.strip()] or ["CNY", "EUR", "USD"]
            print_rates_cli(source, currencies)
        elif choice == "2":
            try:
                amount = float(input(" Сумма: ").strip().replace(",", "."))
            except ValueError:
                print(_paint(" Нужна сумма числом, например 1000", RED)); continue
            from_code = input(" Из (напр., RUB): ").strip().upper() or "RUB"
            to_code = input(" В (напр., CNY): ").strip().upper() or "CNY"
            result = convert_currency(amount, from_code, to_code)
            if isinstance(result, str):
                print(_paint(f" {result}", RED))
            else:
                print(_paint(f" ✅ {amount:.2f} {from_code} = {result:.2f} {to_code}", GREEN))
        elif choice == "3":
            via_code = input(" Через какую валюту меняешь (напр., USD): ").strip().upper() or "USD"
            dest_code = input(" Конечная валюта (напр., TRY): ").strip().upper() or "TRY"
            pair = get_current_rate("RUB", [via_code, dest_code])
            if isinstance(pair, str):
                print(_paint(f" {pair}", RED)); continue
            leg1 = float(pair.get(via_code) or 0)
            leg2 = float(pair.get(dest_code) or 0)
            if leg1 <= 0 or leg2 <= 0:
                print(_paint(f" Пар не нашли: ответ {pair}", RED)); continue
            print(_paint(f" 🔀 Кросс-курс через {via_code} (чистая математика):", CYAN))
            print(f"   1️⃣ 1 RUB = {leg1:.4f} {via_code}")
            print(f"   2️⃣ 1 {via_code} = {leg2 / leg1:.4f} {dest_code}")
            print(f"   💵 Итог: 1 {dest_code} = {1 / leg2:.4f} RUB (это главное число)")
        else:
            print(_paint(" Нет такого пункта — 1, 2, 3 или 0", RED))


if __name__ == "__main__":
    import colorama
    colorama.just_fix_windows_console()
    cli_check()
