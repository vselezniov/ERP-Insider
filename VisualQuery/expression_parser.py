"""
Безопасный переводчик пользовательских формул в SQL через разбор дерева (AST).

ЗАЧЕМ ТАК СЛОЖНО (ВМЕСТО ПРЯМОЙ ПОДСТАНОВКИ ТЕКСТА)
  Если человек введёт вместо формулы `qty * price` вредоносный текст,
  прямая вклейка сломает или изменит SQL. Поэтому мы разбираем строку через
  стандартный Python ast.parse(..., mode="eval") — он строит только дерево
  выражений (без циклов, импортов и присваиваний), а наш _Translator
  собирает SQL заново строго по белому списку операций и функций.

УРОВНИ ДЕТАЛИЗАЦИИ:
  1. parse_expression()   вход: проверяет длину и синтаксис, запускает _Translator.
  2. _Translator          паттерн «Посетитель»: спускается к листьям (колонка, число,
                          строка) и на подъёме склеивает готовый SQL.
  3. Белые списки         FUNCTIONS, ARITHMETIC, COMPARISONS — всё прочее отклоняется.

Точка останова: parse_expression().
"""
from __future__ import annotations

import ast
import math
from dataclasses import dataclass

from sql_text import quote_literal

MAX_EXPRESSION_LENGTH = 400
MAX_STRING_LENGTH = 60


class ExpressionError(ValueError):
    """Формула отклонена; текст объясняет человеку причину."""


@dataclass(frozen=True)
class Arity:
    """Допустимое число аргументов функции."""
    min_args: int
    max_args: int

    def check(self, func_name: str, count: int) -> None:
        if not self.min_args <= count <= self.max_args:
            raise ExpressionError(
                f"Функция «{func_name}» принимает от {self.min_args} до {self.max_args} "
                f"аргументов, а передано {count}."
            )


# ================================================================ белый список языка формул
FUNCTIONS: dict[str, Arity] = {
    "substr": Arity(2, 3), "lower": Arity(1, 1), "upper": Arity(1, 1),
    "trim": Arity(1, 1), "length": Arity(1, 1), "round": Arity(1, 2),
    "abs": Arity(1, 1), "coalesce": Arity(2, 10), "nullif": Arity(2, 2),
    "floor": Arity(1, 1), "ceil": Arity(1, 1), "sign": Arity(1, 1),
    "iif": Arity(3, 3),
}

ARITHMETIC = {
    ast.Add: "({} + {})",
    ast.Sub: "({} - {})",
    ast.Mult: "({} * {})",
    # * 1.0 отменяет целочисленное деление, NULLIF защищает от деления на ноль.
    ast.Div: "({} * 1.0 / NULLIF({}, 0))",
}
SIGNS = {ast.USub: "(-{})", ast.UAdd: "{}"}
COMPARISONS = {
    ast.Eq: "=", ast.NotEq: "<>", ast.Lt: "<",
    ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
}
CONNECTIVES = {ast.And: " AND ", ast.Or: " OR "}


# ================================================================ вход
def parse_expression(
    text: str,
    allowed_columns: set[str],
    table: str,
    other_tables: dict[str, set[str]] | None = None,
    used_tables: set[str] | None = None,
) -> str:
    """Превратить формулу в SQL-фрагмент или бросить ExpressionError."""
    if not text or not text.strip():
        raise ExpressionError("Пустое выражение.")
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(f"Выражение длиннее {MAX_EXPRESSION_LENGTH} символов.")

    try:
        # mode="eval" допускает только выражение, отсекая команды вроде import или циклов.
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError as problem:
        raise ExpressionError(f"Синтаксическая ошибка: {problem.msg}") from None
    except (RecursionError, MemoryError, ValueError):
        raise ExpressionError("Слишком сложное выражение.") from None

    translator = _Translator(table, allowed_columns, other_tables or {})
    try:
        sql = translator.value(tree.body)
    except RecursionError:
        raise ExpressionError("Слишком глубокая вложенность скобок.") from None

    # Сообщаем внешнему коду о чужих таблицах только если разбор полностью успешен.
    if used_tables is not None:
        used_tables.update(translator.used_tables)
    return sql


# ================================================================ обход дерева (паттерн «Посетитель»)
class _Translator:
    """Спускается по AST до колонок и чисел, а на подъёме склеивает куски SQL."""

    def __init__(
        self,
        table: str,
        columns: set[str],
        other_tables: dict[str, set[str]],
    ) -> None:
        self.table = table
        self.columns = columns
        self.other_tables = other_tables
        self.used_tables: set[str] = set()

    def value(self, node: ast.expr) -> str:
        """Диспетчер по имени класса узла: ast.BinOp -> self._BinOp, ast.Call -> self._Call."""
        handler = getattr(self, f"_{type(node).__name__}", None)
        if handler is None:
            raise ExpressionError(
                f"Неподдерживаемая конструкция: {type(node).__name__}. "
                f"Допустимы колонки, числа, + − × ÷ и функции из белого списка."
            )
        return handler(node)

    # ------------------------------------------------------------ листья дерева
    def _Constant(self, node: ast.Constant) -> str:
        val = node.value
        if isinstance(val, str):
            if len(val) > MAX_STRING_LENGTH or any(ord(ch) < 32 for ch in val):
                raise ExpressionError(
                    f"Строка длиннее {MAX_STRING_LENGTH} символов или с управляющими знаками."
                )
            return quote_literal(val)
        # bool в Python наследует от int, поэтому отсекаем его раньше числовой ветки.
        if isinstance(val, bool):
            raise ExpressionError("Логические значения (True/False) не поддерживаются.")
        if isinstance(val, (int, float)):
            if isinstance(val, float) and not math.isfinite(val):
                raise ExpressionError("Недопустимое число (бесконечность или NaN).")
            return repr(val)
        raise ExpressionError("Поддерживаются только числа и строки в кавычках.")

    def _Name(self, node: ast.Name) -> str:
        if node.id not in self.columns:
            raise ExpressionError(
                f"Колонка «{node.id}» не найдена в таблице «{self.table}». "
                f"Доступные колонки: {', '.join(sorted(self.columns))}."
            )
        return f"{self.table}.{node.id}"

    def _Attribute(self, node: ast.Attribute) -> str:
        owner = node.value.id if isinstance(node.value, ast.Name) else None
        if owner not in self.other_tables or node.attr not in self.other_tables[owner]:
            raise ExpressionError("Ссылка должна быть вида таблица.колонка, например docs.doc_type.")
        # Фиксируем чужую таблицу: планировщик должен будет добавить её в JOIN.
        self.used_tables.add(owner)
        return f"{owner}.{node.attr}"

    # ------------------------------------------------------------ ветви дерева
    def _BinOp(self, node: ast.BinOp) -> str:
        left, right = self.value(node.left), self.value(node.right)
        template = ARITHMETIC.get(type(node.op))
        if template is None:
            raise ExpressionError(
                f"Операция «{type(node.op).__name__}» не поддерживается. Доступны: +, −, ×, ÷."
            )
        return template.format(left, right)

    def _UnaryOp(self, node: ast.UnaryOp) -> str:
        operand = self.value(node.operand)
        template = SIGNS.get(type(node.op))
        if template is None:
            raise ExpressionError("Доступен только унарный минус (−x) и плюс (+x).")
        return template.format(operand)

    def _Call(self, node: ast.Call) -> str:
        name = self._validate_call(node)
        if name == "iif":
            test, then_expr, else_expr = node.args
            return (
                f"CASE WHEN {self._condition(test)} "
                f"THEN {self.value(then_expr)} "
                f"ELSE {self.value(else_expr)} END"
            )
        args_sql = ", ".join(self.value(arg) for arg in node.args)
        return f"{name}({args_sql})"

    def _validate_call(self, node: ast.Call) -> str:
        if not isinstance(node.func, ast.Name):
            raise ExpressionError("Функцию можно вызвать только по имени, например: lower(name).")
        name = node.func.id.lower()
        arity = FUNCTIONS.get(name)
        if arity is None:
            raise ExpressionError(
                f"Функция «{node.func.id}» не разрешена. Доступные: {', '.join(sorted(FUNCTIONS))}."
            )
        if node.keywords:
            raise ExpressionError("Именованные аргументы не поддерживаются.")
        arity.check(name, len(node.args))
        return name

    # ------------------------------------------------------------ условия внутри iif(...)
    def _condition(self, node: ast.expr) -> str:
        if isinstance(node, ast.Compare):
            return self._comparison(node)
        if isinstance(node, ast.BoolOp):
            connector = CONNECTIVES.get(type(node.op))
            if connector is None:
                raise ExpressionError("Поддерживаются только логические связки and и or.")
            parts = (self._condition(part) for part in node.values)
            return f"({connector.join(parts)})"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return f"(NOT {self._condition(node.operand)})"
        raise ExpressionError("Условие должно быть сравнением: например, doc_type == 'IN'.")

    def _comparison(self, node: ast.Compare) -> str:
        if len(node.ops) != 1:
            raise ExpressionError("Цепочки сравнений (a < b < c) не поддерживаются: используйте and.")
        operator = COMPARISONS.get(type(node.ops[0]))
        if operator is None:
            raise ExpressionError("В условии доступны: == != < <= > >=.")
        return f"({self.value(node.left)} {operator} {self.value(node.comparators[0])})"