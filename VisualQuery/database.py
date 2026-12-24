"""
Учебная база в памяти и потокобезопасный доступ к ней.

ЗАЧЕМ БАЗА В ОПЕРАТИВНОЙ ПАМЯТИ
  В папке проекта нет готового файла БД — при каждом запуске SQLite заново
  выполняет сценарий data/schema_seed.sql в памяти. Учебные данные всегда
  чистые и одинаковые, их нельзя случайно испортить.

ТРИ ВЕЩИ В ЭТОМ ФАЙЛЕ:
  1. open_database() / export_database() — создание базы в памяти (read-only) или файлом.
  2. Расширение SQLite функциями Python — встроенный LOWER не знает кириллицу.
  3. LockedDatabase / QueryResult — сейф с замком: потоки HTTP читают базу по очереди.

Точка останова: _lower() (сработает при фильтре «содержит» в конструкторе).
"""
from __future__ import annotations

import math
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
SEED_SCRIPT = DATA_DIR / "schema_seed.sql"


# ================================================================ 1. потокобезопасный сейф
@dataclass(frozen=True)
class QueryResult:
    """Ответ базы на SELECT: имена колонок и готовые строки."""
    headers: list[str]
    rows: list[list]


class LockedDatabase:
    """Охраняет единственное соединение SQLite :memory: от одновременного доступа потоков.

    Соединение и замок спрятаны внутри: выполнить SQL в обход очереди невозможно.
    """

    def __init__(self, connection: sqlite3.Connection, max_rows: int = 500) -> None:
        self._conn = connection
        self._max_rows = max_rows
        self._lock = threading.Lock()

    def fetch(
        self,
        sql: str,
        params: list | tuple = (),
        limit: int | None = None,
    ) -> QueryResult | None:
        """Выполнить SQL под замком и вернуть строки. None — команда не вернула таблицу."""
        row_limit = self._max_rows if limit is None else limit
        with self._lock:
            cursor = self._conn.execute(sql, params)
            if cursor.description is None:
                return None
            headers = [col[0] for col in cursor.description]
            # Забираем строки внутри lock, пока курсор не перехватил другой поток.
            rows = [list(row) for row in cursor.fetchmany(row_limit)]
        return QueryResult(headers, rows)

    def close(self) -> None:
        self._conn.close()


# ================================================================ 2. создание и экспорт базы
def open_database() -> sqlite3.Connection:
    """Создать базу в памяти, доучить SQLite нужным функциям и запретить запись."""
    # Соединение одно на несколько потоков сервера; очередь держит LockedDatabase.
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    _fill(conn)
    _register_functions(conn)
    # Ставим query_only последним: после этого база физически закрыта для изменений.
    conn.execute("PRAGMA query_only = ON")
    return conn


def export_database(db_path: Path | None = None) -> Path:
    """Записать базу файлом data/erp.db для просмотра в DB Browser или VS Code."""
    target = Path(db_path) if db_path else DATA_DIR / "erp.db"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    conn = sqlite3.connect(target)
    try:
        _fill(conn)
    finally:
        conn.close()
    return target


def _fill(conn: sqlite3.Connection) -> None:
    conn.executescript(SEED_SCRIPT.read_text(encoding="utf-8"))


# ================================================================ 3. функции Python для SQL
# NULL из SQLite приходит в Python как None и должен оставаться None.
def _lower(value):
    return value.lower() if isinstance(value, str) else value


def _floor(x):
    return None if x is None else math.floor(x)


def _ceil(x):
    return None if x is None else math.ceil(x)


def _sign(x):
    return None if x is None else (x > 0) - (x < 0)


SQL_FUNCTIONS = {
    "LOWER": _lower,   # встроенный LOWER в SQLite работает только с латиницей
    "FLOOR": _floor,
    "CEIL": _ceil,
    "SIGN": _sign,
}


def _register_functions(conn: sqlite3.Connection) -> None:
    for sql_name, func in SQL_FUNCTIONS.items():
        # 1 — число аргументов; deterministic=True разрешает использовать функцию в индексах и кэше.
        conn.create_function(sql_name, 1, func, deterministic=True)


if __name__ == "__main__":
    print(f"База записана: {export_database()}")