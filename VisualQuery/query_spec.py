"""
Что такое «запрос» в конструкторе. Первый файл ядра на пути отладчика.

Человек на странице не пишет SQL — он выбирает колонки, итоги, условия и формулы.
Этот модуль превращает сырой JSON из браузера в строгие объекты, которые сами умеют
разобрать себя из словаря (from_dict) и проверить свой смысл по схеме (validate).

Путь данных:
  JSON (dict) -> QuerySpec.from_dict() -> spec.validate(catalog) -> query_compiler

Приёмы ООП в этом файле:
  * Замороженные объекты-значения (frozen dataclass) — после создания запрос нельзя
    случайно испортить по дороге через планировщик и компилятор.
  * Самодостаточные модели — вместо магического перебора __dataclass_fields__ каждый
    класс явно читает и проверяет сам себя.
  * Белые списки (AGGREGATES, FILTER_OPERATORS, FORMULA_OPERATORS) — в SQL не попадёт ничего лишнего.

Точка останова: QuerySpec.from_dict() и QuerySpec.validate().
"""
from __future__ import annotations

from dataclasses import dataclass

from expression_parser import ExpressionError, parse_expression
from schema_catalog import Catalog, Column

# Итоги: код -> (шаблон SQL, русское название).
AGGREGATES = {
    "SUM": ("SUM({})", "Сумма"),
    "AVG": ("AVG({})", "Среднее"),
    "MIN": ("MIN({})", "Минимум"),
    "MAX": ("MAX({})", "Максимум"),
    "COUNT": ("COUNT({})", "Количество"),
    "COUNT_DISTINCT": ("COUNT(DISTINCT {})", "Разных"),
}
# Эти итоги не искажаются, если JOIN размножил строки (подробнее: docs/FAN_TRAP.txt).
REPEAT_SAFE_AGGREGATES = {"MIN", "MAX", "COUNT_DISTINCT"}
NUMERIC_ONLY_AGGREGATES = {"SUM", "AVG"}

FORMULA_OPERATORS = ("+", "-", "*", "/")
# Условия: код -> (шаблон SQL, нужно ли значение от пользователя).
FILTER_OPERATORS = {
    "=": ("{} = ?", True),
    "<>": ("{} <> ?", True),
    "<": ("{} < ?", True),
    "<=": ("{} <= ?", True),
    ">": ("{} > ?", True),
    ">=": ("{} >= ?", True),
    "contains": ("LOWER({}) LIKE ? ESCAPE '\\'", True),
    "starts": ("LOWER({}) LIKE ? ESCAPE '\\'", True),
    "empty": ("{} IS NULL", False),
    "not_empty": ("{} IS NOT NULL", False),
}
# Для итогов (HAVING) поиск по подстроке не имеет смысла.
MEASURE_FILTER_OPERATORS = ("=", "<>", "<", "<=", ">", ">=", "empty", "not_empty")
MAX_ROWS = 500


class SpecError(ValueError):
    """Запрос собран неверно (текст ошибки предназначен для человека на странице)."""


# ================================================================ части запроса
@dataclass(frozen=True)
class FilterSpec:
    """Одно условие «колонка оператор значение»: фильтр строк/групп или ветвь условной суммы."""

    table: str
    column: str
    op: str                     # ключ из FILTER_OPERATORS
    value: str = ""
    measure: int | None = None  # номер поля в QuerySpec.fields для HAVING; None = WHERE
    sign: str = "+"             # только в условной сумме: "+" прибавить, "-" вычесть
    expression: str | None = None  # что складывать в этой ветви (если отличается от поля)

    @property
    def is_having(self) -> bool:
        """Фильтр накладывается на уже посчитанный итог (HAVING), а не на строки (WHERE)."""
        return self.measure is not None

    @classmethod
    def from_dict(cls, raw: dict) -> FilterSpec:
        if not isinstance(raw, dict):
            raise TypeError("условие должно быть словарём")

        sign = raw.get("sign", "+")
        if sign not in ("+", "-"):
            sign = "+"

        return cls(
            table=_none_if_blank(raw["table"]),
            column=_none_if_blank(raw["column"]),
            op=_none_if_blank(raw["op"]),
            # Пустую строку в value сохраняем как "" — это поймает проверка «не задано значение».
            value=raw["value"] if "value" in raw else "",
            measure=_int_or_none(raw.get("measure")),
            sign=sign,
            expression=_none_if_blank(raw.get("expression")),
        )

    def validate_basics(self, catalog: Catalog) -> None:
        """Проверить таблицу, колонку, оператор и наличие значения."""
        _require_column(catalog, self.table, self.column)
        if self.op not in FILTER_OPERATORS:
            raise SpecError(f"Неизвестное условие «{self.op}».")
        _, needs_value = FILTER_OPERATORS[self.op]
        if needs_value and self.value == "":
            raise SpecError(f"В условии по «{self.column}» не задано значение.")

    def validate_as_query_filter(self, catalog: Catalog, fields: tuple[FieldSpec, ...]) -> None:
        """Проверить фильтр из блока «Фильтры» (WHERE или HAVING)."""
        self.validate_basics(catalog)
        if not self.is_having:
            return
        if not (0 <= self.measure < len(fields)) or not fields[self.measure].is_measure:
            raise SpecError("Фильтр по показателю ссылается на поле без итога.")
        if self.op not in MEASURE_FILTER_OPERATORS:
            raise SpecError("Для показателя доступны сравнения (=, <>, <, <=, >, >=) и «пусто».")

    def validate_as_measure_branch(self, catalog: Catalog, parent_field: FieldSpec) -> None:
        """Проверить слагаемое условного учёта внутри итогового поля (CASE WHEN)."""
        if self.is_having:
            raise SpecError("Внутри условия показателя нельзя ссылаться на другой показатель.")
        if self.sign not in ("+", "-"):
            raise SpecError(f"Знак условия «{self.sign}» не поддерживается (используйте + или −).")
        if self.sign == "-" and parent_field.aggregate != "SUM":
            raise SpecError("Знак «−» имеет смысл только для суммы: остальные итоги не вычитаются.")

        self.validate_basics(catalog)
        _check_expression(self.expression, catalog, parent_field.table,
                          f"в выражении условия по «{self.column}»")


@dataclass(frozen=True)
class FieldSpec:
    """Один столбец конструктора: группировка (без aggregate) или показатель (с aggregate)."""

    table: str
    column: str
    aggregate: str | None = None
    expression: str | None = None
    conditions: tuple[FilterSpec, ...] = ()
    hidden: bool = False        # нужен только как слагаемое формулы, в таблицу не выводится
    alias: str | None = None
    sort: str | None = None     # "asc", "desc" или None

    @property
    def is_measure(self) -> bool:
        return self.aggregate is not None

    @property
    def is_repeat_safe(self) -> bool:
        """Итог не портится, если JOIN повторил строки (MIN, MAX, COUNT DISTINCT)."""
        return self.aggregate in REPEAT_SAFE_AGGREGATES

    @classmethod
    def from_dict(cls, raw: dict) -> FieldSpec:
        if not isinstance(raw, dict):
            raise TypeError("описание поля должно быть словарём")

        # Поддерживаем и новый список "conditions", и старое одиночное "condition".
        raw_conditions = raw.get("conditions")
        if raw_conditions is None and raw.get("condition") is not None:
            raw_conditions = [raw["condition"]]

        conditions = tuple(
            FilterSpec.from_dict(item)
            for item in (raw_conditions or [])
            if isinstance(item, dict)
        )
        return cls(
            table=_none_if_blank(raw["table"]),
            column=_none_if_blank(raw["column"]),
            aggregate=_none_if_blank(raw.get("aggregate")),
            expression=_none_if_blank(raw.get("expression")),
            conditions=conditions,
            hidden=bool(raw.get("hidden", False)),
            alias=_none_if_blank(raw.get("alias")),
            sort=_none_if_blank(raw.get("sort")),
        )

    def validate(self, catalog: Catalog) -> None:
        column_info = _require_column(catalog, self.table, self.column)

        if self.aggregate and self.aggregate not in AGGREGATES:
            raise SpecError(f"Неизвестный итог «{self.aggregate}».")

        _check_expression(self.expression, catalog, self.table,
                          f"в выражении поля «{self.column}»")

        # Без своей формулы SUM и AVG разрешены только по числовым колонкам.
        if (self.aggregate in NUMERIC_ONLY_AGGREGATES
                and not self.expression
                and not column_info.is_numeric):
            agg_title = AGGREGATES[self.aggregate][1]
            raise SpecError(f"Итог «{agg_title}» считается только по числам, "
                            f"а «{self.column}» - не число.")

        if self.conditions:
            if not self.is_measure:
                raise SpecError("Условия меры задаются только для итогового поля.")
            for cond in self.conditions:
                cond.validate_as_measure_branch(catalog, self)

        if self.hidden:
            if not self.is_measure:
                raise SpecError("Скрывать можно только итоговые поля (слагаемые формул).")
            if self.sort:
                raise SpecError("Скрытое поле нельзя сортировать.")

        if self.sort not in (None, "asc", "desc"):
            raise SpecError("Сортировка: asc или desc.")
        if self.alias and '"' in self.alias:
            raise SpecError("В названии поля нельзя использовать двойные кавычки.")


@dataclass(frozen=True)
class ComputedSpec:
    """Формула между двумя готовыми показателями, например «приход − оплаты»."""

    left: int                   # номер левого поля в QuerySpec.fields
    op: str
    right: int                  # номер правого поля в QuerySpec.fields
    alias: str | None = None
    sort: str | None = None
    left_neg: bool = False
    right_neg: bool = False
    before: int | None = None   # перед каким полем вставить; None — в конец таблицы

    @classmethod
    def from_dict(cls, raw: dict) -> ComputedSpec:
        if not isinstance(raw, dict):
            raise TypeError("вычисляемый столбец должен быть словарём")
        return cls(
            left=int(_none_if_blank(raw["left"])),
            op=_none_if_blank(raw["op"]),
            right=int(_none_if_blank(raw["right"])),
            alias=_none_if_blank(raw.get("alias")),
            sort=_none_if_blank(raw.get("sort")),
            left_neg=bool(raw.get("left_neg", False)),
            right_neg=bool(raw.get("right_neg", False)),
            before=_int_or_none(raw.get("before")),
        )

    def validate(self, fields: tuple[FieldSpec, ...]) -> None:
        if not (0 <= self.left < len(fields)) or not (0 <= self.right < len(fields)):
            raise SpecError("Формула ссылается на несуществующее поле.")
        if not fields[self.left].is_measure or not fields[self.right].is_measure:
            raise SpecError("Формулу между полями можно строить только по итогам.")
        if self.op not in FORMULA_OPERATORS:
            raise SpecError(f"Неизвестная операция «{self.op}».")
        if self.sort not in (None, "asc", "desc"):
            raise SpecError("Сортировка: asc или desc.")
        if self.alias and '"' in self.alias:
            raise SpecError("В названии поля нельзя использовать двойные кавычки.")
        if self.before is not None and not (0 <= self.before < len(fields)):
            raise SpecError("Неверная позиция вычисляемого столбца.")


# ================================================================ запрос целиком
@dataclass(frozen=True)
class QuerySpec:
    """Запрос целиком. Таблиц и JOIN здесь нет: их подберёт join_planner."""

    fields: tuple[FieldSpec, ...]
    filters: tuple[FilterSpec, ...] = ()
    computed: tuple[ComputedSpec, ...] = ()
    distinct: bool = False
    limit: int | None = None

    @classmethod
    def from_dict(cls, data: dict) -> QuerySpec:
        """Разобрать словарь из браузера. Проверяет форму данных, а не смысл."""
        try:
            fields = tuple(FieldSpec.from_dict(item) for item in (data.get("fields") or []))
            filters = tuple(FilterSpec.from_dict(item) for item in (data.get("filters") or []))
            computed = tuple(ComputedSpec.from_dict(item) for item in (data.get("computed") or []))
            return cls(
                fields=fields,
                filters=filters,
                computed=computed,
                distinct=bool(data.get("distinct", False)),
                limit=_int_or_none(data.get("limit")),
            )
        except (AttributeError, TypeError, ValueError, KeyError) as problem:
            raise SpecError(f"Не удалось прочитать конструктор: {problem}") from problem

    def validate(self, catalog: Catalog) -> None:
        """Проверить смысл всего запроса по схеме базы."""
        if not self.fields:
            raise SpecError("Добавьте хотя бы одно поле слева.")

        visible_count = 0
        for field in self.fields:
            field.validate(catalog)
            if not field.hidden:
                visible_count += 1

        for flt in self.filters:
            flt.validate_as_query_filter(catalog, self.fields)

        for comp in self.computed:
            comp.validate(self.fields)
            visible_count += 1

        if visible_count == 0:
            raise SpecError("Скрыты все поля — в результате нечего показывать.")
        if self.limit is not None and self.limit < 1:
            raise SpecError("Ограничение числа строк должно быть положительным.")


# ================================================================ точки входа и помощники
def spec_from_dict(data: dict) -> QuerySpec:
    return QuerySpec.from_dict(data)


def validate(spec: QuerySpec, catalog: Catalog) -> None:
    spec.validate(catalog)


def compile_expression(expr: str, catalog: Catalog, table: str) -> tuple[str, set[str]]:
    """SQL выражения и набор чужих таблиц, на которые оно ссылается."""
    table_info = catalog.tables.get(table)
    if table_info is None:
        raise SpecError(f"Нет таблицы «{table}».")

    own_columns = {col.name for col in table_info.columns}
    other_tables = {t.name: {c.name for c in t.columns} for t in catalog.tables.values()}
    referenced_tables: set[str] = set()
    try:
        sql = parse_expression(expr, own_columns, table, other_tables, referenced_tables)
    except ExpressionError as problem:
        raise SpecError(str(problem)) from None
    return sql, referenced_tables - {table}


def _check_expression(expr: str | None, catalog: Catalog, table: str, context: str) -> None:
    if not expr:
        return
    try:
        compile_expression(expr, catalog, table)
    except SpecError as problem:
        raise SpecError(f"Ошибка {context}: {problem}") from None


def _require_column(catalog: Catalog, table: str, column: str) -> Column:
    found_table = catalog.tables.get(table)
    if found_table is None:
        raise SpecError(f"Нет таблицы «{table}».")
    found_column = found_table.column(column)
    if found_column is None:
        raise SpecError(f"В таблице «{table}» нет колонки «{column}».")
    return found_column


def _none_if_blank(value):
    return None if value == "" else value


def _int_or_none(value) -> int | None:
    if value in (None, ""):
        return None
    return int(value)