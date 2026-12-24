"""
Самопроверка планировщика соединений (join_planner.py) на схеме учебной ERP.
Запуск: python check_join_planner.py
"""
from __future__ import annotations

import sys

import erp_labels
import schema_catalog
from database import open_database
from join_planner import Verdict

# Формат: (описание сценария, нужные таблицы, таблицы-источники сумм, ожидаемый вердикт).
SCENARIOS = [
    ("Остатки по складам и товарам",
     {"v_stock_balance", "warehouses", "items"}, {"v_stock_balance"}, Verdict.SAFE),
    ("Строки накладных от партнёра (накладная - мост)",
     {"doc_lines", "items", "partners"}, {"doc_lines"}, Verdict.SAFE),
    ("Число накладных по складам",
     {"docs", "warehouses"}, {"docs"}, Verdict.SAFE),
    ("Приход и остаток по товарам (две детали на товаре)",
     {"v_stock_balance", "doc_lines", "items"}, {"v_stock_balance", "doc_lines"}, Verdict.FAN_TRAP),
    ("Приход и оплаты по партнёрам",
     {"doc_lines", "payments", "partners"}, {"doc_lines", "payments"}, Verdict.FAN_TRAP),
    ("Сумма из шапки при строках накладной",
     {"doc_lines", "docs"}, {"docs"}, Verdict.FOREIGN_MEASURE),
    ("Остатки по партнёру (связи нет)",
     {"v_stock_balance", "items", "partners"}, {"v_stock_balance"}, Verdict.UNRELATED),
    ("Неизвестная таблица",
     {"doc_lines", "suppliers"}, {"doc_lines"}, Verdict.UNKNOWN_TABLE),
]


def main() -> int:
    _use_utf8_console()
    conn = open_database()
    try:
        catalog = schema_catalog.read_catalog(conn, erp_labels.VIEW_LINKS)
        link_map = schema_catalog.build_link_map(catalog, erp_labels.TABLE_LABELS)
    finally:
        conn.close()

    failures = 0
    for title, needed, measures, expected in SCENARIOS:
        plan = link_map.plan_joins(needed, measures)
        passed = plan.verdict is expected
        failures += not passed
        print(f"[{'ОК' if passed else 'СБОЙ'}] {title}: {plan.verdict.value}")

    print(f"\nИТОГ: {'все сценарии прошли' if not failures else f'расхождений: {failures}'}")
    return 1 if failures else 0


def _use_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    raise SystemExit(main())