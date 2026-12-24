"""
ДВИЖОК КОНСТРУКТОРА ЗАПРОСОВ (БЕЗ HTTP И БРАУЗЕРА)

ТОЧНОЕ МЕСТО ЭТОГО ФАЙЛА В СИСТЕМЕ
  BuilderServer       (builder_server.py)   слушает порт HTTP и разговаривает с браузером.
  BuilderDispatcher   (этот файл)           связывает компилятор, схему и базу под 5 задач.
  QueryCompiler       (query_compiler.py)   только переводит QuerySpec в SQL (в базу не ходит).
  LockedDatabase      (database.py)         только выполняет SQL в SQLite под замком потоков.

ЗАЧЕМ ЭТОТ КЛАСС НУЖЕН ОТДЕЛЬНО
  1. Чтобы сетевой builder_server.py не превращался в свалку из HTTP, SQL и словарей UI.
  2. Чтобы автотесты (check_sql_text.py) и отладчик могли управлять всем конструктором
     напрямую в Python, вообще не поднимая веб-сервер и сеть.

ТРИ ОБЯЗАННОСТИ ДВИЖКА
  1. Выполнить запрос из конструктора (execute_spec).
  2. Проверить формулу или выполнить ручной SELECT (check_expression, execute_raw_sql).
  3. Подсказать значения и описать схему для экрана (suggest_values, describe_schema).

Точка останова: BuilderDispatcher.execute_spec() — здесь виден весь путь одного клика.
"""
from __future__ import annotations

# 1. База и устройство схемы: соединение под замком, таблицы и русские подписи.
import sqlite3
import erp_labels
import schema_catalog
from database import LockedDatabase, open_database

# 2. Ядро конструктора: разбор выбора, компиляция в дерево и форматирование SQL.
from query_spec import (
    AGGREGATES,
    FILTER_OPERATORS,
    MAX_ROWS,
    REPEAT_SAFE_AGGREGATES,
    SpecError,
    compile_expression,
    spec_from_dict,
)
from query_compiler import compile_spec
from relational_algebra import format_tree, tables_in
from sql_text import inline_params, quote_identifier

MAX_SUGGESTIONS = 40

OPERATOR_TITLES = {
    "=": "равно",
    "<>": "не равно",
    "<": "меньше",
    "<=": "меньше или равно",
    ">": "больше",
    ">=": "больше или равно",
    "contains": "содержит",
    "starts": "начинается с",
    "empty": "пусто",
    "not_empty": "не пусто",
}


class BuilderDispatcher:
    """Главный координатор конструктора: соединяет QuerySpec, компилятор и базу под замком."""

    def __init__(self, db: LockedDatabase, catalog: schema_catalog.Catalog, link_map) -> None:
        self.db = db
        self.catalog = catalog
        self.link_map = link_map

    @classmethod
    def open_default(cls) -> BuilderDispatcher:
        """Собрать готовый движок на учебной базе в памяти."""
        conn = open_database()
        catalog = schema_catalog.read_catalog(conn, erp_labels.VIEW_LINKS)
        link_map = schema_catalog.build_link_map(catalog, erp_labels.TABLE_LABELS)
        return cls(LockedDatabase(conn, MAX_ROWS), catalog, link_map)

    def close(self) -> None:
        self.db.close()

    # ================================================================ 1. запрос из конструктора
    def execute_spec(self, raw_data: dict) -> dict:
        """Главный конвейер: выбор пользователя (dict) -> QuerySpec -> SQL -> строки."""
        # Шаг 1. Превращаем сырой словарь из браузера в строгую модель QuerySpec.
        try:
            spec = spec_from_dict(raw_data)
        except SpecError as problem:
            return {"ok": False, "error": str(problem)}

        # Шаг 2. Проверяем связи, строим дерево и SQL. База здесь ещё не тронута.
        compiled = compile_spec(spec, self.catalog, self.link_map, erp_labels.COLUMN_LABELS)
        if not compiled.ok:
            return {"ok": False, "error": compiled.refusal}

        # Шаг 3. Выполняем параметризованный SQL в SQLite под защитой замка.
        # Если база вернёт ошибку, прикладываем SQL — так проще понять причину на странице.
        try:
            result = self.db.fetch(compiled.sql, compiled.params)
        except sqlite3.Error as problem:
            return {
                "ok": False,
                "error": f"База не смогла выполнить запрос: {problem}",
                "sql": compiled.sql,
            }

        headers, rows = (result.headers, result.rows) if result else ([], [])

        # Шаг 4. Готовим полный ответ для всех вкладок интерфейса:
        #   - sql и runnable_sql: безопасный шаблон с «?» и читаемый SQL со значениями;
        #   - tree_raw и tree: дерево до и после спуска фильтров (видно оптимизацию);
        #   - used_tables: список таблиц для подсветки на SVG-карте связей.
        return {
            "ok": True,
            "headers": headers,
            "rows": rows,
            "sql": compiled.sql,
            "runnable_sql": inline_params(compiled.sql, compiled.params),
            "params": compiled.params,
            "notes": compiled.notes,
            "tree_raw": format_tree(compiled.raw_tree),
            "tree": format_tree(compiled.tree),
            "used_tables": sorted(tables_in(compiled.tree)),
        }

    # ================================================================ 2. формулы и ручной SQL
    def check_expression(self, expression: str, table: str) -> dict:
        """Живая проверка формулы под ячейкой (✓ / ✗): только разбор AST, без похода в базу."""
        try:
            compile_expression(expression, self.catalog, table)
            return {"ok": True}
        except SpecError as problem:
            return {"ok": False, "error": str(problem)}

    def execute_raw_sql(self, sql_text: str) -> dict:
        """Выполнить запрос, написанный вручную во вкладке «SQL» (только чтение)."""
        # Убираем лишнюю точку с запятой в конце — люди часто копируют запросы с ней.
        sql = (sql_text or "").strip().rstrip(";").strip()
        if not sql:
            return {"ok": False, "error": "Введите SQL-запрос (SELECT ...)."}

        # Два рубежа защиты:
        #   1) не пускаем команды изменения данных ещё до обращения к базе;
        #   2) сама БД открыта в режиме PRAGMA query_only = ON (database.py).
        if self._first_sql_keyword(sql) not in ("SELECT", "WITH", "EXPLAIN"):
            return {"ok": False, "error": "Разрешены только запросы на чтение (SELECT или WITH)."}

        try:
            result = self.db.fetch(sql)
        except sqlite3.Error as problem:
            return {"ok": False, "error": f"Ошибка SQL: {problem}"}

        if result is None:
            return {"ok": False, "error": "Запрос не вернул таблицу."}

        return {"ok": True, "headers": result.headers, "rows": result.rows, "sql": sql}

    @staticmethod
    def _first_sql_keyword(sql: str) -> str:
        """Пропустить комментарии (-- и /* */) и скобки в начале, чтобы узнать саму команду."""
        rest = sql.lstrip()
        while rest.startswith(("--", "/*")):
            end = "\n" if rest.startswith("--") else "*/"
            rest = rest.partition(end)[2].lstrip()
        words = rest.lstrip("(").split(None, 1)
        return words[0].upper() if words else ""

    # ================================================================ 3. паспорт схемы и подсказки для UI
    def suggest_values(self, table: str, column: str) -> list:
        """Подсказать уникальные значения колонки для выпадающего фильтра."""
        if self.catalog.column(table, column) is None:
            return []

        q_table = quote_identifier(table)
        q_column = quote_identifier(column)

        # Просим на 1 строку больше порога: если пришла 41-я строка — значений слишком много,
        # выпадающий список будет неудобным, поэтому возвращаем пусто.
        sql = (
            f"SELECT DISTINCT {q_column} FROM {q_table} "
            f"WHERE {q_column} IS NOT NULL "
            f"ORDER BY 1 LIMIT {MAX_SUGGESTIONS + 1}"
        )
        result = self.db.fetch(sql, limit=MAX_SUGGESTIONS + 1)
        values = [row[0] for row in result.rows] if result else []
        return values if len(values) <= MAX_SUGGESTIONS else []

    def describe_schema(self) -> dict:
        """Собрать всё, что нужно браузеру при открытии страницы: таблицы, связи и списки."""
        # 1. Левая палитра: таблицы и колонки с русскими подписями.
        tables = [self._describe_table(t) for t in self.catalog.tables.values()]

        # 2. Связи нужны странице, чтобы нарисовать интерактивную SVG-карту справа.
        links = [
            {"detail": link.detail_table, "owner": link.owner_table, "fk": link.fk_column}
            for link in self.catalog.links
        ]

        # 3. Агрегаты: пометка repeat_safe подсказывает UI, какие итоги не боятся дублей строк.
        aggregates = [
            {"id": code, "title": title, "repeat_safe": code in REPEAT_SAFE_AGGREGATES}
            for code, (_, title) in AGGREGATES.items()
        ]

        # 4. Операторы фильтров: флаг needs_value говорит UI, прятать ли поле ввода (для «пусто»).
        operators = [
            {"id": code, "title": OPERATOR_TITLES[code], "needs_value": needs_value}
            for code, (_, needs_value) in FILTER_OPERATORS.items()
        ]

        return {
            "tables": tables,
            "links": links,
            "aggregates": aggregates,
            "operators": operators,
            "max_rows": MAX_ROWS,
        }

    def _describe_table(self, table: schema_catalog.Table) -> dict:
        _, plural_label = self.link_map.labels.get(table.name, (table.name, table.name))
        columns = [
            {
                "name": col.name,
                "label": erp_labels.COLUMN_LABELS.get(col.name, col.name),
                "type": col.type,
                "key": col.is_key,
                "numeric": col.is_numeric,
            }
            for col in table.columns
        ]
        return {
            "name": table.name,
            "kind": table.kind,
            "label": plural_label,
            "columns": columns,
        }