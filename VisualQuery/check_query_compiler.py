"""
Самопроверка ядра конструктора: контрольные задачи 1..11 (data/expected.json),
защитные отказы, вычисляемые столбцы, WITH base и склейка веток Fan Trap.

Запуск: python check_query_compiler.py
"""
from __future__ import annotations

import json
import sys

import erp_labels as es
import schema_catalog as sc
from database import DATA_DIR, open_database
from query_compiler import Compiled, compile_spec
from query_spec import spec_from_dict


# ================================================================ короткие конструкторы для тестов
def F(table, column, **extra):
    return {"table": table, "column": column, **extra}


def where(table, column, op, value):
    return {"table": table, "column": column, "op": op, "value": value}


def doc_type(value, sign="+"):
    return {**where("docs", "doc_type", "=", value), "sign": sign}


# Остаток считается плоским запросом без представлений: IN с «+», OUT с «−».
STOCK = dict(aggregate="SUM", conditions=[doc_type("IN"), doc_type("OUT", "-")])
NOV = [where("docs", "doc_date", ">=", "2026-11-01"), where("docs", "doc_date", "<", "2026-12-01")]
DEC = [where("docs", "doc_date", ">=", "2026-12-01"), where("docs", "doc_date", "<", "2027-01-01")]
QTY = F("doc_lines", "qty", aggregate="SUM")
MONEY = dict(aggregate="SUM", expression="qty * price")

TASKS = {
    "1": {"fields": [F("warehouses", "name"), F("items", "name"), F("doc_lines", "qty", **STOCK)]},
    "2": {"fields": [F("items", "name"), F("doc_lines", "qty", **STOCK)],
          "filters": [where("items", "category", "=", "молоко"), where("items", "brand", "=", "JLC"),
                      where("warehouses", "name", "=", "Кишинёв-Центр")]},
    "3": {"fields": [F("items", "name"), QTY],
          "filters": [where("docs", "doc_type", "=", "IN"), where("partners", "name", "=", "JLC")] + NOV},
    "4": {"fields": [F("items", "name"), QTY],
          "filters": [where("docs", "doc_type", "=", "OUT"), where("warehouses", "name", "=", "Буюканы")] + DEC},
    "5": {"fields": [F("partners", "name"), F("doc_lines", "qty", **MONEY)],
          "filters": [where("docs", "doc_type", "=", "IN")]},
    "6": {"fields": [F("items", "name"), F("doc_lines", "qty", aggregate="SUM", sort="desc")],
          "filters": [where("docs", "doc_type", "=", "OUT")] + NOV, "limit": 3},
    "7": {"fields": [F("items", "name"), F("doc_lines", "qty", **STOCK)],
          "filters": [{**where("doc_lines", "qty", "<", "20"), "measure": 1}]},
    "8": {"fields": [F("items", "category"), F("doc_lines", "qty", **STOCK)],
          "filters": [where("warehouses", "name", "=", "Бельцы")]},
    "9": {"fields": [F("items", "name"), F("doc_lines", "qty", **MONEY, conditions=[doc_type("IN")]),
                     F("doc_lines", "qty", **STOCK)]},
    "11": {"fields": [F("partners", "name"), F("doc_lines", "qty", **MONEY),
                      F("payments", "amount", aggregate="SUM")],
           "filters": [where("docs", "doc_type", "=", "IN")]},
}

REFUSALS = {
    "остаток по партнёрам: связи нет":
        {"fields": [F("partners", "name"), F("v_stock_balance", "balance_qty", aggregate="SUM")]},
    "список из двух независимых таблиц":
        {"fields": [F("doc_lines", "qty"), F("payments", "amount")]},
    "сумма по тексту":
        {"fields": [F("items", "name", aggregate="SUM")]},
    "выдуманная колонка":
        {"fields": [F("items", "name; DROP TABLE items")]},
    "минус у среднего":
        {"fields": [F("items", "name"), F("doc_lines", "qty", aggregate="AVG", conditions=[doc_type("IN", "-")])]},
    "фильтр по показателю без итога":
        {"fields": [F("items", "name")], "filters": [{**where("items", "name", "=", "x"), "measure": 0}]},
    "неверный substr":
        {"fields": [F("docs", "doc_date", expression="substr(doc_date)")]},
    "чужая колонка в выражении":
        {"fields": [F("docs", "doc_date", expression="qty * 2")]},
    "вызов вне белого списка":
        {"fields": [F("docs", "doc_date", expression="load_extension(doc_no)")]},
    "условие вне iif":
        {"fields": [F("docs", "doc_date", expression="doc_no == 'a'")]},
}


# ================================================================ точка входа
def main() -> int:
    _use_utf8_console()
    suite = _CompilerSuite.open()
    try:
        _check_expected_tasks(suite)
        _check_refusals(suite)
        _check_computed_and_cte(suite)
        _check_expressions_and_params(suite)
        _check_union_and_catalog(suite)
    finally:
        suite.conn.close()

    print(f"\nИТОГ: {'всё прошло' if not suite.failures else f'расхождений: {suite.failures}'}")
    return 1 if suite.failures else 0


# ================================================================ стенд для прогона проверок
class _CompilerSuite:
    """Общий контекст проверок: держит базу, каталог и счётчик сбоев."""

    def __init__(self, conn, catalog, link_map) -> None:
        self.conn = conn
        self.catalog = catalog
        self.link_map = link_map
        self.failures = 0

    @classmethod
    def open(cls) -> _CompilerSuite:
        conn = open_database()
        catalog = sc.read_catalog(conn, es.VIEW_LINKS)
        link_map = sc.build_link_map(catalog, es.TABLE_LABELS)
        return cls(conn, catalog, link_map)

    def compile(self, data: dict) -> Compiled:
        return compile_spec(spec_from_dict(data), self.catalog, self.link_map, es.COLUMN_LABELS)

    def fetch(self, compiled: Compiled) -> list[tuple] | None:
        if not compiled.ok:
            return None
        return self.conn.execute(compiled.sql, compiled.params).fetchall()

    def record(self, title: str, passed: bool, detail: str = "") -> None:
        self.failures += not passed
        suffix = f": {detail}" if (not passed and detail) else ""
        print(f"[{'ОК' if passed else 'СБОЙ'}] {title}{suffix}")


def _rounded(rows: list[tuple]) -> list[tuple]:
    return [tuple(round(v, 6) if isinstance(v, (int, float)) else v for v in row) for row in rows]


# ================================================================ 1. задачи 1..11 против expected.json
def _check_expected_tasks(suite: _CompilerSuite) -> None:
    expected = json.loads((DATA_DIR / "expected.json").read_text(encoding="utf-8"))
    for number, data in TASKS.items():
        compiled = suite.compile(data)
        entry = expected[number]
        want = _rounded(entry.get("rows") or entry["split_rows"])
        raw_got = suite.fetch(compiled)
        got = _rounded(raw_got) if raw_got is not None else None

        if got is None:
            passed = False
        elif entry.get("ordered"):
            passed = got == want
        else:
            passed = sorted(got, key=repr) == sorted(want, key=repr)

        suite.record(f"задача {number}", passed, str(got or compiled.refusal))


# ================================================================ 2. защитные отказы
def _check_refusals(suite: _CompilerSuite) -> None:
    for title, data in REFUSALS.items():
        compiled = suite.compile(data)
        suite.record(f"отказ: {title}", not compiled.ok)


# ================================================================ 3. вычисляемые столбцы и WITH base
def _check_computed_and_cte(suite: _CompilerSuite) -> None:
    debt = suite.compile({
        "fields": [F("partners", "name"), F("doc_lines", "qty", **MONEY, alias="Приход"),
                   F("payments", "amount", aggregate="SUM", alias="Оплачено")],
        "filters": [where("docs", "doc_type", "=", "IN")],
        "computed": [{"left": 1, "op": "-", "right": 2, "alias": "Долг"}],
    })
    debt_rows = dict((r[0], r[3]) for r in suite.fetch(debt)) if debt.ok else {}
    suite.record("вычисляемый показатель: долг поставщикам",
                 debt_rows == {"JLC": 475.0, "Alba": 0.0, "OM": 1545.0, "Floris": 1260.0})

    debt_first = suite.compile({
        "fields": [F("partners", "name"), F("doc_lines", "qty", **MONEY, alias="Приход"),
                   F("payments", "amount", aggregate="SUM", alias="Оплачено")],
        "filters": [where("docs", "doc_type", "=", "IN")],
        "computed": [{"left": 1, "op": "-", "right": 2, "alias": "Долг", "before": 1}],
    })
    if debt_first.ok:
        cur = suite.conn.execute(debt_first.sql, debt_first.params)
        cols_ok = [d[0] for d in cur.description] == ["название", "Долг", "Приход", "Оплачено"]
        vals_ok = dict((r[0], r[1]) for r in cur.fetchall()) == {"JLC": 475.0, "Alba": 0.0, "OM": 1545.0, "Floris": 1260.0}
        passed = cols_ok and vals_ok
    else:
        passed = False
    suite.record("произвольный порядок вычисляемого столбца (before=1)", passed)

    # Когда каждый скрытый итог используется только 1 раз в формуле, лишний WITH base не нужен.
    s2 = suite.compile({
        "fields": [
            F("warehouses", "name", alias="Склад"),
            F("items", "name", alias="Товар"),
            F("doc_lines", "qty", aggregate="SUM", expression="qty * price",
              conditions=[doc_type("OUT")], hidden=True, alias="Выручка"),
            F("doc_lines", "qty", aggregate="SUM", expression="qty * price",
              conditions=[doc_type("IN")], hidden=True, alias="Закупки"),
            F("doc_lines", "qty", aggregate="SUM",
              expression="iif(docs.doc_type == 'IN', qty, -qty)", alias="Остаток, шт"),
        ],
        "filters": [where("warehouses", "name", "=", "Буюканы")],
        "computed": [{"left": 2, "op": "-", "right": 3, "alias": "Денежный баланс",
                      "sort": "desc", "before": 4}],
    })
    s2_rows = suite.fetch(s2)
    suite.record("плоский SQL для вычисляемого столбца на одной таблице",
                 s2.ok and "WITH " not in s2.sql
                 and s2_rows == [("Буюканы", "Творог ванильный JLC 200 г", 105.0, 0.0),
                                 ("Буюканы", "Молоко 2,5% JLC 1 л", -147.5, 15.0)])

    # Когда итог выводится и сам, и в формуле, он считается один раз в WITH base.
    cte_clean = suite.compile({
        "fields": [
            F("warehouses", "name", alias="Склад"),
            F("items", "name", alias="Товар"),
            F("doc_lines", "qty", aggregate="SUM", conditions=[doc_type("OUT")], alias="Продано"),
            F("doc_lines", "qty", aggregate="SUM", expression="qty * price",
              conditions=[doc_type("OUT")], alias="Выручка"),
        ],
        "filters": [where("warehouses", "name", "=", "Бельцы"), where("items", "sku", "=", "ML-JLC-25")],
        "computed": [{"left": 3, "op": "/", "right": 2, "alias": "Ср. цена продажи"}],
    })
    cte_rows = suite.fetch(cte_clean)
    suite.record("чистый WITH base при повторном использовании показателя",
                 cte_clean.ok and "WITH base AS (" in cte_clean.sql and "LEFT JOIN" not in cte_clean.sql
                 and cte_rows == [("Бельцы", "Молоко 2,5% JLC 1 л", 0.0, 0.0, None)])


# ================================================================ 4. формулы, представления и параметры «?»
def _check_expressions_and_params(suite: _CompilerSuite) -> None:
    years = suite.compile({
        "fields": [F("docs", "doc_date", expression="substr(doc_date, 1, 4)")],
        "distinct": True,
    })
    got_years = suite.fetch(years)
    suite.record("DISTINCT substr(doc_date, 1, 4)", got_years == [("2026",)], str(got_years or years.refusal))

    monthly = suite.compile({
        "fields": [F("docs", "doc_date", expression="substr(doc_date, 1, 7)"), QTY],
        "filters": [where("docs", "doc_type", "=", "IN")],
    })
    got_mon = sorted(suite.fetch(monthly)) if monthly.ok else None
    suite.record("приход по месяцам (substr 1..7)", got_mon == [("2026-11", 510.0), ("2026-12", 25.0)],
                 str(got_mon or monthly.refusal))

    by_view = suite.conn.execute(
        "SELECT w.name, i.name, b.balance_qty FROM v_stock_balance b "
        "JOIN warehouses w ON w.id=b.warehouse_id JOIN items i ON i.id=b.item_id"
    ).fetchall()

    by_expr = suite.compile({"fields": [
        F("warehouses", "name"), F("items", "name"),
        F("doc_lines", "qty", aggregate="SUM", expression="qty", conditions=[doc_type("IN"), doc_type("OUT", "-")]),
    ]})
    got_expr = suite.fetch(by_expr)
    suite.record("остаток по условиям +/− = остаток из представления",
                 got_expr is not None and sorted(got_expr, key=repr) == sorted(by_view, key=repr))

    one = suite.compile({"fields": [
        F("warehouses", "name"), F("items", "name"),
        F("doc_lines", "qty", aggregate="SUM", expression="iif(docs.doc_type == 'IN', qty, -qty)"),
    ]})
    got_one = suite.fetch(one)
    suite.record("остаток формулой iif(docs.doc_type == 'IN', qty, -qty) = представление",
                 got_one is not None and sorted(got_one, key=repr) == sorted(by_view, key=repr),
                 str(got_one or one.refusal))

    bad = suite.compile({"fields": [F("doc_lines", "qty", aggregate="SUM", expression="payments.amount")]})
    suite.record("отказ: формула ссылается на несвязанную таблицу", not bad.ok)

    nullif_ok = suite.compile({
        "fields": [F("items", "name"), F("doc_lines", "qty", aggregate="SUM", expression="nullif(qty, 100)")],
        "filters": [where("docs", "doc_type", "=", "IN"), where("items", "sku", "=", "ML-JLC-25")],
    })
    got_nullif = suite.fetch(nullif_ok)
    suite.record("nullif(qty, 100)", got_nullif == [("Молоко 2,5% JLC 1 л", 75.0)],
                 str(got_nullif or nullif_ok.refusal))

    param_order = suite.compile({
        "fields": [
            F("items", "name"),
            F("doc_lines", "qty", aggregate="MIN", conditions=[doc_type("IN")]),
            F("doc_lines", "qty", aggregate="SUM", conditions=[doc_type("OUT")]),
        ],
        "filters": [where("items", "sku", "=", "ML-JLC-25")],
    })
    got_order = suite.fetch(param_order)
    suite.record("порядок параметров MIN(repeat_safe) + SUM",
                 got_order == [("Молоко 2,5% JLC 1 л", 25.0, 75.0)],
                 str(got_order or param_order.refusal))


# ================================================================ 5. склейка UNION и инвариант схемы
def _check_union_and_catalog(suite: _CompilerSuite) -> None:
    # Временно снимаем защиту только для этого теста, чтобы добавить контрагента с оплатой,
    # но вообще без строк в doc_lines — и убедиться, что вторая ветка не потеряется.
    suite.conn.execute("PRAGMA query_only = OFF")
    try:
        suite.conn.execute("INSERT INTO partners (id, name, partner_type, idno) VALUES (99, 'Без накладных', 'SUPPLIER', '999')")
        suite.conn.execute("INSERT INTO docs (id, doc_no, doc_type, doc_date, warehouse_id, partner_id) "
                           "VALUES (999, 'X-1', 'IN', '2026-12-10', 1, 99)")
        suite.conn.execute("INSERT INTO payments (id, doc_id, pay_date, amount) VALUES (999, 999, '2026-12-11', 7)")
    finally:
        suite.conn.execute("PRAGMA query_only = ON")

    lost = suite.compile({
        "fields": [F("partners", "name"), F("doc_lines", "qty", **MONEY), F("payments", "amount", aggregate="SUM")],
    })
    rows = {r[0]: r[1:] for r in suite.fetch(lost)} if lost.ok else {}
    suite.record("склейка: группа только из второй ветки сохраняется",
                 rows.get("Без накладных") == (0, 7.0), str(rows.get("Без накладных")))

    actual_links = {(l.detail_table, l.owner_table, l.fk_column) for l in suite.catalog.links}
    expected_links = {(l.detail_table, l.owner_table, l.fk_column) for l in es.VIEW_LINKS + [
        l for l in suite.catalog.links if not l.detail_table.startswith("v_")
    ]}
    suite.record("связи представлений описаны, остальные прочитаны из базы", actual_links == expected_links)


def _use_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    raise SystemExit(main())