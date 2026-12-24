"""
Живой каталог схемы базы данных: таблицы, колонки и внешние ключи.

ЗАЧЕМ ЭТОТ ФАЙЛ
  Конструктор не зашивает названия таблиц в планировщик — он сам спрашивает у SQLite,
  какие таблицы, колонки и связи в ней есть. Сами записи (товары, суммы) не читаются,
  только устройство схемы через служебные запросы PRAGMA.

ТРИ МОДЕЛИ СХЕМЫ:
  Column    одна колонка: имя, тип, является ли ключом/ссылкой, содержит ли числа.
  Table     таблица или представление (view) с набором своих колонок.
  Catalog   вся схема целиком: сам читает себя из базы (from_connection) и строит
            карту связей для планировщика (build_link_map).

Точка останова: Catalog.from_connection()
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from join_planner import LinkMap, TableLink

# Если объявленный тип колонки содержит одно из этих слов, в ней числа.
NUMERIC_TYPE_WORDS = ("INT", "REAL", "NUM", "FLOA", "DOUB", "DEC")


# ================================================================ модели схемы
@dataclass(frozen=True)
class Column:
    """Одна колонка таблицы или представления."""

    name: str
    type: str       # тип из CREATE TABLE; у представлений (VIEW) обычно пустой
    is_key: bool    # True для PK или FK — номера накладных бессмысленно суммировать

    @property
    def is_numeric(self) -> bool:
        """Считать ли, что в колонке лежат числа (разрешён ли SUM/AVG)."""
        # У вычисляемых колонок представлений тип пустой — считаем их числовыми.
        # Упрощение неверно для текстовой колонки v_payments.direction, но это только для UI.
        if self.type == "":
            return True
        return any(word in self.type.upper() for word in NUMERIC_TYPE_WORDS)


@dataclass(frozen=True)
class Table:
    """Таблица или представление вместе с кортежем своих колонок."""

    name: str
    kind: str       # "table" или "view"
    columns: tuple[Column, ...]

    def column(self, name: str) -> Column | None:
        for col in self.columns:
            if col.name == name:
                return col
        return None

    def column_names(self) -> set[str]:
        return {col.name for col in self.columns}


@dataclass
class Catalog:
    """Полная карта таблиц и связей открытой базы данных."""

    tables: dict[str, Table]
    links: list[TableLink]

    @classmethod
    def from_connection(
        cls,
        conn: sqlite3.Connection,
        view_links: list[TableLink] | tuple[TableLink, ...] = (),
    ) -> Catalog:
        """Расспросить SQLite об устройстве базы и собрать Catalog.

        Обычные связи база помнит сама (REFERENCES), а связи представлений (VIEW)
        SQLite не хранит — их передаём вручную через view_links из erp_labels.py.
        """
        tables: dict[str, Table] = {}
        links: list[TableLink] = []

        for name, kind in _list_tables(conn):
            foreign_keys = _ask(conn, "foreign_key_list", name)
            columns = _read_columns(conn, name, foreign_keys)
            tables[name] = Table(name, kind, columns)
            for fk in foreign_keys:
                links.append(_to_link(name, fk))

        links.extend(view_links)
        return cls(tables, links)

    def table(self, name: str) -> Table | None:
        return self.tables.get(name)

    def column(self, table_name: str, column_name: str) -> Column | None:
        found = self.tables.get(table_name)
        return found.column(column_name) if found else None

    def build_link_map(self, labels: dict[str, tuple[str, str]]) -> LinkMap:
        """Передать связи планировщику (join_planner), не забыв про одинокие таблицы."""
        return LinkMap(self.links, labels, extra_tables=set(self.tables))


# ================================================================ функции совместимости
def read_catalog(
    conn: sqlite3.Connection,
    view_links: list[TableLink] | tuple[TableLink, ...] = (),
) -> Catalog:
    return Catalog.from_connection(conn, view_links)


def build_link_map(catalog: Catalog, labels: dict[str, tuple[str, str]]) -> LinkMap:
    return catalog.build_link_map(labels)


# ================================================================ опрос SQLite (детали)
def _list_tables(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """Список (имя, вид) из системной таблицы sqlite_master."""
    return conn.execute(
        "SELECT name, type FROM sqlite_master "
        "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
        "ORDER BY type DESC, name"
    ).fetchall()


def _ask(conn: sqlite3.Connection, question: str, table: str) -> list[sqlite3.Row]:
    """Служебный вопрос PRAGMA к SQLite с доступом к полям по имени (row['type'])."""
    cursor = conn.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute(f'PRAGMA {question}("{table}")').fetchall()


def _read_columns(
    conn: sqlite3.Connection,
    table: str,
    foreign_keys: list[sqlite3.Row],
) -> tuple[Column, ...]:
    referring = {fk["from"] for fk in foreign_keys}
    columns = []
    for row in _ask(conn, "table_info", table):
        is_key = row["pk"] > 0 or row["name"] in referring
        columns.append(Column(row["name"], row["type"] or "", is_key))
    return tuple(columns)


def _to_link(table: str, fk: sqlite3.Row) -> TableLink:
    owner = fk["table"]
    return TableLink(
        detail_table=table,
        owner_table=owner,
        fk_column=fk["from"],
        explanation=f"у каждой записи «{table}» ровно одна запись «{owner}»",
        owner_column=fk["to"] or "id",
    )