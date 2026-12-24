"""
Защита текста SQL и подстановка параметров «?» для показа человеку.

ЗАЧЕМ ДВОЙНЫЕ КАВЫЧКИ И УДВОЕНИЕ АПОСТРОФА
  Если просто вклеить в SQL текст пользователя вроде «x' OR '1'='1»,
  кавычка закроет строку и остаток станет командой (SQL-инъекция).
  В SQL кавычка внутри текста удваивается, а для имён таблиц и колонок
  используются двойные кавычки (quote_identifier).

  Для реального выполнения значения в SQL вообще не вклеиваются — база
  получает шаблон с «?» и список параметров раздельно. inline_params()
  нужна лишь чтобы показать готовый читаемый запрос на вкладке «SQL».

Точка останова: inline_params().
"""
from __future__ import annotations

import re

# Порядок в регулярке важен: сначала целиком строковые литералы и идентификаторы,
# чтобы знак «?» внутри текста вроде coalesce(name, '?') не считался местом параметра.
_TOKEN = re.compile(
    r"'(?:[^']|'')*'"      # строковый литерал
    r'|"(?:[^"]|"")*"'      # имя колонки/таблицы в кавычках
    r"|\?"                  # место параметра
)


def quote_literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def inline_params(sql: str, params: list) -> str:
    """Подставить значения вместо «?» только для удобного чтения и копирования."""
    values = iter(params)

    def replace(match: re.Match) -> str:
        token = match.group()
        return _literal(next(values)) if token == "?" else token

    return _TOKEN.sub(replace, sql)


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, int):
        return str(value)
    return quote_literal(str(value))