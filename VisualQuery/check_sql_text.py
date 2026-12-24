"""
Проверка защиты текста SQL: кавычки и «?» в данных пользователя не меняют смысл запроса.
Запуск: python check_sql_text.py
"""
from __future__ import annotations

import sys

import erp_labels
import schema_catalog
from builder_dispatcher import BuilderDispatcher
from database import LockedDatabase, open_database

NAME = {"table": "items", "column": "name"}
QTY = {"table": "doc_lines", "column": "qty", "aggregate": "SUM", "sort": "desc"}


def main() -> int:
    _use_utf8_console()
    conn = open_database()
    try:
        catalog = schema_catalog.read_catalog(conn, erp_labels.VIEW_LINKS)
        links = schema_catalog.build_link_map(catalog, erp_labels.TABLE_LABELS)
        dispatcher = BuilderDispatcher(LockedDatabase(conn), catalog, links)

        # 1. Вредоносная кавычка в значении не должна пробить строку и добавить новый столбец.
        evil_filter = {"table": "items", "column": "name", "op": "=", "value": 'x", 777 AS "y'}
        _verify(dispatcher, "кавычка в значении не добавляет столбец",
                {"fields": [NAME, {**QTY, "conditions": [evil_filter]}]}, expected_columns=2)

        # 2. Двойные кавычки в формуле должны корректно превратиться в SQL-строку.
        _verify(dispatcher, "двойные кавычки в формуле",
                {"fields": [{**NAME, "expression": 'coalesce(name, "нет")', "sort": "asc"}]},
                expected_columns=1)

        # 3. Знак «?» внутри строкового литерала не должен сбивать подстановку параметров.
        _verify(dispatcher, "знак ? внутри строки формулы",
                {"fields": [{**NAME, "expression": "coalesce(name, '?')"}],
                 "filters": [{**NAME, "op": "contains", "value": "мол"}]},
                expected_columns=1)
    finally:
        conn.close()
    return 0


def _verify(dispatcher: BuilderDispatcher, title: str, spec: dict, expected_columns: int) -> None:
    result = dispatcher.execute_spec(spec)
    assert result["ok"], (title, result)
    assert len(result["headers"]) == expected_columns, (title, result["headers"])

    # Запрос «для чтения человеком» (runnable_sql) обязан давать тот же ответ, что и параметризованный.
    shown = dispatcher.execute_raw_sql(result["runnable_sql"])
    assert shown["ok"] and shown["rows"] == result["rows"], (title, shown)
    print("[ОК]", title)


def _use_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    raise SystemExit(main())