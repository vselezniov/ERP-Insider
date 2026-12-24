"""
Дерево реляционной алгебры: живые узлы, перенос фильтров и сборка SQL.

УРОВНИ ДЕТАЛИЗАЦИИ (как читать этот файл):
  1. AlgebraNode           общий контракт любого узла: умеет показать себя,
                           назвать свои таблицы, спустить фильтр и стать SQL.
  2. Восемь узлов дерева   Scan, Filter, Join, Aggregate, Having, Project,
                           SortLimit, Combine — вся логика каждого узла собрана
                           рядом с его данными (без внешних цепочек isinstance).
  3. _SelectDraft          сборочный бланк плоского SQL-запроса (внизу).

Безопасность встроена в сам набор классов: здесь нет узлов DELETE, UPDATE,
INSERT. А значения условий хранятся отдельно от шаблона с «?», чтобы
никогда не смешиваться с текстом SQL.

Точка останова: Filter.push_down_filters() — видно вживую, как фильтр
путешествует по объектам дерева к своей таблице.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from join_planner import TableLink
from sql_text import quote_identifier

SQLITE, ORACLE = "sqlite", "oracle"


# ================================================================ условие
@dataclass(frozen=True)
class Condition:
    """Параметризованное условие: шаблон SQL с '?' и отдельное значение."""

    sql: str
    value: Any

    def values(self) -> list:
        if "?" not in self.sql:
            return []
        return list(self.value) if isinstance(self.value, tuple) else [self.value]

    def shown(self) -> str:
        """Вид для человека на вкладке «Дерево» (только для показа, не для базы!)."""
        text = self.sql
        for value in self.values():
            text = text.replace("?", repr(value), 1)
        return text


# ================================================================ базовый узел
class AlgebraNode:
    """Общий предок всех узлов дерева. Задаёт 4 главных умения любого узла:
      1. children()            кто под тобой в дереве?
      2. label()               как подписать тебя для человека?
      3. used_tables()         какие таблицы участвуют в твоей ветке?
      4. push_down_filters()   как спустить фильтры ближе к таблицам?
    """

    def children(self) -> list[AlgebraNode]:
        return []

    def label(self) -> str:
        raise NotImplementedError

    def used_tables(self) -> set[str]:
        raise NotImplementedError

    def push_down_filters(self) -> AlgebraNode:
        return self

    def accept_filter(self, table: str, condition: Condition) -> AlgebraNode:
        """По умолчанию фильтр останавливается прямо над этим узлом."""
        return Filter(self, table, condition)

    def fill_select(self, draft: _SelectDraft) -> None:
        """Вписать свой вклад в бланк плоского SELECT."""
        raise NotImplementedError(f"{type(self).__name__} не участвует в плоском SELECT напрямую.")

    def attach_as_join(self, draft: _SelectDraft, link: TableLink) -> None:
        """Приклеить правую ветку Join (таблицу и её фильтры) к бланку."""
        raise NotImplementedError(f"{type(self).__name__} не может быть правой веткой Join.")

    def to_sql(self, dialect: str = SQLITE) -> tuple[str, list]:
        raise NotImplementedError(f"Из узла {type(self).__name__} нельзя напрямую собрать корень SQL.")


# ================================================================ узлы-источники (листья и связи)
@dataclass(frozen=True)
class Scan(AlgebraNode):
    """Чтение базовой таблицы или представления (лист, дно дерева)."""

    table: str

    def label(self) -> str:
        return f"Scan({self.table})"

    def used_tables(self) -> set[str]:
        return {self.table}

    def fill_select(self, draft: _SelectDraft) -> None:
        draft.base_table = self.table

    def attach_as_join(self, draft: _SelectDraft, link: TableLink) -> None:
        draft.joins.append(f"JOIN {self.table} ON {link.sql_on()}")


@dataclass(frozen=True)
class Filter(AlgebraNode):
    """Отбор строк (σ / WHERE), привязанный к конкретной таблице."""

    child: AlgebraNode
    table: str
    condition: Condition

    def children(self) -> list[AlgebraNode]:
        return [self.child]

    def label(self) -> str:
        return f"Filter[{self.table}]({self.condition.shown()})"

    def used_tables(self) -> set[str]:
        return self.child.used_tables()

    def push_down_filters(self) -> AlgebraNode:
        # Сначала оптимизируем поддерево под собой, затем просим его принять наш фильтр.
        optimized_child = self.child.push_down_filters()
        return optimized_child.accept_filter(self.table, self.condition)

    def accept_filter(self, table: str, condition: Condition) -> AlgebraNode:
        # Чужой фильтр пропускаем ниже к его таблице, а фильтр той же таблицы
        # оставляем снаружи, чтобы сохранить порядок условий.
        if self.table != table:
            return Filter(self.child.accept_filter(table, condition), self.table, self.condition)
        return Filter(self, table, condition)

    def fill_select(self, draft: _SelectDraft) -> None:
        # Сначала добавляем своё условие (сверху вниз), затем спускаемся к ребёнку.
        draft.where_conditions.append(self.condition)
        self.child.fill_select(draft)

    def attach_as_join(self, draft: _SelectDraft, link: TableLink) -> None:
        draft.where_conditions.append(self.condition)
        self.child.attach_as_join(draft, link)


@dataclass(frozen=True)
class Join(AlgebraNode):
    """Соединение по правилу 'деталь -> хозяин' (N:1, строки не размножаются)."""

    left: AlgebraNode
    right: AlgebraNode
    link: TableLink

    def children(self) -> list[AlgebraNode]:
        return [self.left, self.right]

    def label(self) -> str:
        return f"Join({self.link.sql_on()})"

    def used_tables(self) -> set[str]:
        return self.left.used_tables() | self.right.used_tables()

    def push_down_filters(self) -> AlgebraNode:
        return Join(self.left.push_down_filters(), self.right.push_down_filters(), self.link)

    def accept_filter(self, table: str, condition: Condition) -> AlgebraNode:
        # Join сам решает, в какую ветку спустить фильтр, по составу таблиц.
        if table in self.right.used_tables():
            return Join(self.left, self.right.accept_filter(table, condition), self.link)
        if table in self.left.used_tables():
            return Join(self.left.accept_filter(table, condition), self.right, self.link)
        return Filter(self, table, condition)

    def fill_select(self, draft: _SelectDraft) -> None:
        self.left.fill_select(draft)
        self.right.attach_as_join(draft, self.link)


# ================================================================ узлы обработки результата
@dataclass(frozen=True)
class Aggregate(AlgebraNode):
    """Свёртка строк в группы (γ / GROUP BY) и подсчёт итогов."""

    child: AlgebraNode
    keys: tuple[str, ...]
    aggregates: tuple[tuple[str, str], ...]

    def children(self) -> list[AlgebraNode]:
        return [self.child]

    def label(self) -> str:
        sums = ", ".join(expr for expr, _ in self.aggregates)
        if self.keys:
            return f"GroupBy({', '.join(self.keys)}) -> {sums}"
        return f"Aggregate(итого) -> {sums}"

    def used_tables(self) -> set[str]:
        return self.child.used_tables()

    def push_down_filters(self) -> AlgebraNode:
        return replace(self, child=self.child.push_down_filters())

    def fill_select(self, draft: _SelectDraft) -> None:
        draft.group_by = self.keys
        self.child.fill_select(draft)


@dataclass(frozen=True)
class Having(AlgebraNode):
    """Отбор уже свёрнутых групп по значению итога (HAVING)."""

    child: AlgebraNode
    condition: Condition

    def children(self) -> list[AlgebraNode]:
        return [self.child]

    def label(self) -> str:
        return f"Having({self.condition.shown()})"

    def used_tables(self) -> set[str]:
        return self.child.used_tables()

    def push_down_filters(self) -> AlgebraNode:
        return replace(self, child=self.child.push_down_filters())

    def fill_select(self, draft: _SelectDraft) -> None:
        draft.having_conditions.append(self.condition)
        self.child.fill_select(draft)


@dataclass(frozen=True)
class Project(AlgebraNode):
    """Выбор выходных столбцов (π / SELECT) и флага уникальности (DISTINCT)."""

    child: AlgebraNode
    columns: tuple[tuple[str, str], ...]
    params: tuple = ()
    distinct: bool = False

    def children(self) -> list[AlgebraNode]:
        return [self.child]

    def label(self) -> str:
        prefix = "DISTINCT " if self.distinct else ""
        return f"Project({prefix}{', '.join(title for _, title in self.columns)})"

    def used_tables(self) -> set[str]:
        return self.child.used_tables()

    def push_down_filters(self) -> AlgebraNode:
        return replace(self, child=self.child.push_down_filters())

    def fill_select(self, draft: _SelectDraft) -> None:
        draft.columns = list(self.columns)
        draft.distinct = self.distinct
        draft.select_params = list(self.params)
        self.child.fill_select(draft)

    def to_sql(self, dialect: str = SQLITE) -> tuple[str, list]:
        draft = _SelectDraft()
        self.fill_select(draft)
        return draft.render_sql(), draft.all_params()


@dataclass(frozen=True)
class SortLimit(AlgebraNode):
    """Финальная сортировка (ORDER BY) и обрезка числа строк (LIMIT / FETCH FIRST)."""

    child: AlgebraNode
    order_by: tuple[str, ...]
    limit: int | None = None

    def children(self) -> list[AlgebraNode]:
        return [self.child]

    def label(self) -> str:
        limit_text = f" LIMIT {self.limit}" if self.limit else ""
        return f"Sort({', '.join(self.order_by)}){limit_text}"

    def used_tables(self) -> set[str]:
        return self.child.used_tables()

    def push_down_filters(self) -> AlgebraNode:
        return replace(self, child=self.child.push_down_filters())

    def to_sql(self, dialect: str = SQLITE) -> tuple[str, list]:
        sql, params = self.child.to_sql(dialect)
        if self.order_by:
            sql += "\nORDER BY " + ", ".join(self.order_by)
        if self.limit:
            # SQLite использует LIMIT, а Oracle 12c+ — стандартный FETCH FIRST ... ROWS ONLY.
            limit_sql = (
                f"LIMIT {int(self.limit)}"
                if dialect == SQLITE
                else f"FETCH FIRST {int(self.limit)} ROWS ONLY"
            )
            sql += "\n" + limit_sql
        return sql, params


@dataclass(frozen=True)
class Combine(AlgebraNode):
    """Надстройка поверх одного базового CTE (WITH base) или нескольких ветвей Fan Trap."""

    branches: tuple[AlgebraNode, ...]
    key_count: int
    output_columns: tuple[tuple[int, str], ...]
    final_select: tuple[tuple[str, str], ...] = ()

    def children(self) -> list[AlgebraNode]:
        return list(self.branches)

    def label(self) -> str:
        if len(self.branches) == 1:
            return "BaseCTE(базовые показатели -> формулы поверх них)"
        return "Combine(независимые подсчёты, склейка по ключам)"

    def used_tables(self) -> set[str]:
        tables: set[str] = set()
        for branch in self.branches:
            tables |= branch.used_tables()
        return tables

    def push_down_filters(self) -> AlgebraNode:
        return replace(self, branches=tuple(b.push_down_filters() for b in self.branches))

    def to_sql(self, dialect: str = SQLITE) -> tuple[str, list]:
        if len(self.branches) == 1:
            return self._render_base_cte(dialect)
        return self._render_fan_trap_union(dialect)

    def _render_base_cte(self, dialect: str) -> tuple[str, list]:
        """Форма 3: один чистый WITH base AS (...) без лишних JOIN."""
        sub_sql, sub_params = self.branches[0].to_sql(dialect)
        columns = [
            expr if expr == quote_identifier(title) else f"{expr} AS {quote_identifier(title)}"
            for expr, title in self.final_select
        ]
        sql = "\n".join([
            f"WITH base AS (\n{_indent(sub_sql)}\n)",
            f"SELECT {', '.join(columns)}",
            "FROM base",
        ])
        return sql, sub_params

    def _render_fan_trap_union(self, dialect: str) -> tuple[str, list]:
        """Форма 4: каждая ветвь считается отдельно и склеивается по UNION всех ключей."""
        all_params: list = []
        ctes: list[str] = []
        for idx, branch in enumerate(self.branches):
            sub_sql, sub_params = branch.to_sql(dialect)
            ctes.append(f"b{idx} AS (\n{_indent(sub_sql)}\n)")
            all_params.extend(sub_params)

        columns = [f"{expr} AS {quote_identifier(title)}" for expr, title in self.final_select]
        lines = ["WITH " + ",\n".join(ctes)]

        if self.key_count == 0:
            # Без группировки каждая ветка возвращает ровно 1 итоговую строку.
            lines.append(f"SELECT {', '.join(columns)}")
            lines.append("FROM b0")
            for idx in range(1, len(self.branches)):
                lines.append(f"CROSS JOIN b{idx}")
            return "\n".join(lines), all_params

        key_list = ", ".join(f'"k{j}"' for j in range(self.key_count))
        union_parts = [f"    SELECT {key_list} FROM b{i}" for i in range(len(self.branches))]
        lines.append(f"SELECT {', '.join(columns)}")
        lines.append("FROM (\n" + "\n    UNION\n".join(union_parts) + "\n) keys")

        # В SQL сравнение NULL = NULL даёт UNKNOWN, поэтому пустые ключи сравниваем явно.
        for idx in range(len(self.branches)):
            key_matches = " AND ".join(
                f'(b{idx}."k{k}" = keys."k{k}" OR (b{idx}."k{k}" IS NULL AND keys."k{k}" IS NULL))'
                for k in range(self.key_count)
            )
            lines.append(f"LEFT JOIN b{idx} ON {key_matches}")

        return "\n".join(lines), all_params


# ================================================================ сборочный бланк SQL
class _SelectDraft:
    """Чистый черновик плоского SELECT-запроса.
    Узлы дерева сами заполняют нужные строки бланка без циклов «раздевания» снаружи.
    """

    def __init__(self) -> None:
        self.columns: list[tuple[str, str]] = []
        self.distinct: bool = False
        self.base_table: str = ""
        self.joins: list[str] = []
        self.where_conditions: list[Condition] = []
        self.group_by: tuple[str, ...] = ()
        self.having_conditions: list[Condition] = []
        self.select_params: list = []

    def render_sql(self) -> str:
        select_kw = "SELECT DISTINCT" if self.distinct else "SELECT"
        select_list = ", ".join(
            f"{expr} AS {quote_identifier(title)}" for expr, title in self.columns
        )
        lines = [f"{select_kw} {select_list}", f"FROM {self.base_table}"]
        lines.extend(self.joins)
        if self.where_conditions:
            lines.append("WHERE " + " AND ".join(c.sql for c in self.where_conditions))
        if self.group_by:
            lines.append("GROUP BY " + ", ".join(self.group_by))
        if self.having_conditions:
            lines.append("HAVING " + " AND ".join(c.sql for c in self.having_conditions))
        return "\n".join(lines)

    def all_params(self) -> list:
        # Порядок «?» в запросе всегда строго такой: SELECT -> WHERE -> HAVING.
        params = list(self.select_params)
        for cond in self.where_conditions:
            params.extend(cond.values())
        for cond in self.having_conditions:
            params.extend(cond.values())
        return params


# ================================================================ совместимые обёртки для остальной программы
Node = AlgebraNode


def tables_in(node: AlgebraNode) -> set[str]:
    return node.used_tables()


def push_down_filters(node: AlgebraNode) -> AlgebraNode:
    return node.push_down_filters()


def to_sql(node: AlgebraNode, dialect: str = SQLITE) -> tuple[str, list]:
    return node.to_sql(dialect)


def format_tree(node: AlgebraNode, prefix: str = "", is_last: bool = True, is_root: bool = True) -> list[str]:
    connector = "" if is_root else ("└─ " if is_last else "├─ ")
    lines = [prefix + connector + node.label()]
    child_prefix = prefix + ("" if is_root else ("   " if is_last else "│  "))
    children = node.children()
    for i, child in enumerate(children):
        lines += format_tree(child, child_prefix, i == len(children) - 1, False)
    return lines


def _indent(text: str) -> str:
    return "\n".join("    " + line for line in text.split("\n"))