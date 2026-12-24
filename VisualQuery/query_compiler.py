"""
Сердце проекта: превращает описание запроса (QuerySpec) в SQL.

УРОВНИ ДЕТАЛИЗАЦИИ:
  1. compile_spec() / QueryCompiler.compile()
     Весь путь сверху вниз за 4 шага:
       подготовить поля -> выбрать 1 из 4 форм дерева -> SortLimit -> оптимизация и SQL.
  2. Четыре формы запроса (методы _compile_* у QueryCompiler):
       1) _compile_detail_list      нет итогов:      SELECT [DISTINCT] ... JOIN ...
       2) _compile_single_group     одна таблица:    SELECT ... GROUP BY
       3) _compile_base_cte         повтор итогов:   WITH base AS (...) SELECT ...
       4) _compile_fan_trap_union   разные ветви:    WITH b0, b1 ... UNION ... LEFT JOIN
  3. CompiledField и MeasureBranch
     Заменяют разрозненные словари по индексу: каждый столбец сам хранит свой
     заголовок, SQL-формулу, параметры «?» и номер ветки.

Точка останова: QueryCompiler.compile().
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from join_planner import LinkMap, Verdict
from query_spec import (
    AGGREGATES,
    FILTER_OPERATORS,
    MAX_ROWS,
    ComputedSpec,
    FieldSpec,
    FilterSpec,
    QuerySpec,
    SpecError,
    compile_expression,
    validate,
)
from relational_algebra import (
    Aggregate,
    AlgebraNode,
    Combine,
    Condition,
    Filter,
    Having,
    Join,
    Project,
    Scan,
    SortLimit,
    push_down_filters,
    to_sql,
)
from schema_catalog import Catalog
from sql_text import quote_identifier

# Агрегаты, для которых отсутствие группы в ветке Fan Trap означает 0 (а не NULL).
ZERO_IF_MISSING_AGGREGATES = {"SUM", "COUNT", "COUNT_DISTINCT"}


class CannotCompile(Exception):
    """Запрос понятен, но выполнить его безопасно нельзя."""


@dataclass
class Compiled:
    """Готовый ответ компилятора: SQL с параметрами или причина отказа."""

    ok: bool
    refusal: str = ""
    notes: list[str] = field(default_factory=list)
    raw_tree: AlgebraNode | None = None
    tree: AlgebraNode | None = None
    sql: str = ""
    params: list = field(default_factory=list)


def compile_spec(
    spec: QuerySpec,
    catalog: Catalog,
    link_map: LinkMap,
    column_labels: dict[str, str] | None = None,
) -> Compiled:
    """Внешний вход: перехватывает предсказуемые отказы, не маскируя настоящие баги."""
    try:
        validate(spec, catalog)
        compiler = QueryCompiler(spec, catalog, link_map, column_labels or {})
        return compiler.compile()
    except (SpecError, CannotCompile) as problem:
        return Compiled(ok=False, refusal=f"Отказ: {problem}")


# ================================================================ модели планирования
@dataclass
class CompiledField:
    """Всё, что компилятор узнал об одном столбце из QuerySpec.fields."""

    index: int
    spec: FieldSpec
    title: str
    value_sql: str                  # базовая колонка или формула без агрегата
    formula_tables: set[str]        # чужие таблицы, упомянутые внутри формулы поля
    measure_sql: str = ""           # готовый SUM(...), COUNT(...) и т.д.
    measure_params: list = field(default_factory=list)
    branch_index: int | None = None # номер ветки для показателя
    key_alias: str | None = None    # "k0", "k1"... для группировки при Fan Trap

    @property
    def is_measure(self) -> bool:
        return self.spec.is_measure

    def sql_for(self, mode: str) -> tuple[str, list]:
        """Как обратиться к этому полю в финальном SELECT в зависимости от формы запроса."""
        if mode == "flat":
            if self.is_measure:
                return self.measure_sql, list(self.measure_params)
            return self.value_sql, []

        if mode == "cte":
            # Внутри WITH base итог уже посчитан — берём его по заголовку.
            return quote_identifier(self.title), []

        if mode == "combine":
            if not self.is_measure:
                return f'keys."{self.key_alias}"', []
            col = f"b{self.branch_index}.{quote_identifier(self.title)}"
            if self.spec.aggregate in ZERO_IF_MISSING_AGGREGATES:
                col = f"COALESCE({col}, 0)"
            return col, []

        raise ValueError(f"Неизвестный режим компиляции: {mode}")


@dataclass
class MeasureBranch:
    """Одна безопасная ветка подсчёта (все меры здесь не размножаются между собой)."""

    index: int
    measure_tables: set[str] = field(default_factory=set)
    fields: list[CompiledField] = field(default_factory=list)


# ================================================================ главный компилятор
class QueryCompiler:
    """Превращает проверенный QuerySpec в дерево алгебры и параметризованный SQL."""

    def __init__(
        self,
        spec: QuerySpec,
        catalog: Catalog,
        link_map: LinkMap,
        column_labels: dict[str, str],
    ) -> None:
        self.spec = spec
        self.catalog = catalog
        self.link_map = link_map
        self.column_labels = column_labels
        self.notes: list[str] = []

        # Подготавливается в начале compile().
        self.fields: list[CompiledField] = []
        self.dim_fields: list[CompiledField] = []
        self.computed_titles: list[str] = []
        self.row_conditions: list[tuple[str, Condition]] = []
        self.having_filters: list[FilterSpec] = []

    def compile(self) -> Compiled:
        """Главный сюжет компиляции: 4 шага сверху вниз."""
        # Шаг 1. Превращаем поля в объекты CompiledField, отделяем WHERE и HAVING.
        self._prepare()

        # Шаг 2. Выбираем одну из 4 форм дерева запроса.
        if not any(f.is_measure for f in self.fields) and not self.having_filters:
            tree = self._compile_detail_list()
        else:
            branches = self._split_into_branches()
            if self.having_filters and len(branches) > 1:
                raise CannotCompile(
                    "фильтр по показателю можно использовать, когда показатели берутся из "
                    "одной таблицы; здесь они из нескольких независимых таблиц."
                )
            if len(branches) > 1:
                tree = self._compile_fan_trap_union(branches)
            elif self._needs_base_cte():
                tree = self._compile_base_cte(branches[0])
            else:
                tree = self._compile_single_group(branches[0])

        # Шаг 3. Добавляем сортировку по готовым заголовкам и ограничение строк.
        raw_tree = self._wrap_sort_limit(tree)

        # Шаг 4. Спускаем фильтры как можно ближе к таблицам и печатаем SQL.
        optimized_tree = push_down_filters(raw_tree)
        sql, params = to_sql(optimized_tree)
        return Compiled(
            ok=True,
            notes=self.notes,
            raw_tree=raw_tree,
            tree=optimized_tree,
            sql=sql,
            params=params,
        )

    # ------------------------------------------------------------ шаг 1: подготовка
    def _prepare(self) -> None:
        titles = _build_field_titles(self.spec.fields, self.column_labels, self.link_map.labels)
        self.computed_titles = _build_computed_titles(self.spec.computed, titles)

        self.fields = []
        dim_counter = 0
        for idx, field_spec in enumerate(self.spec.fields):
            value_sql, formula_tables = _field_value_sql(field_spec, self.catalog)
            compiled_field = CompiledField(
                index=idx,
                spec=field_spec,
                title=titles[idx],
                value_sql=value_sql,
                formula_tables=formula_tables,
            )
            if compiled_field.is_measure:
                m_sql, m_params = self._build_measure_expr(field_spec, value_sql)
                compiled_field.measure_sql = m_sql
                compiled_field.measure_params = m_params
            else:
                compiled_field.key_alias = f"k{dim_counter}"
                dim_counter += 1
            self.fields.append(compiled_field)

        self.dim_fields = [f for f in self.fields if not f.is_measure]
        self.row_conditions = [
            (flt.table, self._build_condition(flt))
            for flt in self.spec.filters
            if not flt.is_having
        ]
        self.having_filters = [flt for flt in self.spec.filters if flt.is_having]

    # ------------------------------------------------------------ шаг 2: четыре формы дерева
    def _compile_detail_list(self) -> AlgebraNode:
        """Форма 1: плоский список строк без агрегатов."""
        needed: set[str] = set()
        for field_obj in self.fields:
            needed.add(field_obj.spec.table)
            needed |= field_obj.formula_tables
        for table, _ in self.row_conditions:
            needed.add(table)

        plan = self.link_map.plan_joins(needed, set())
        if not plan.ok:
            raise CannotCompile(plan.explanation)

        self.notes.append(plan.explanation)
        self.notes.extend(plan.steps)
        if self.spec.distinct:
            self.notes.append("Включён отбор уникальных строк (DISTINCT).")

        base = self._joined_and_filtered(plan)
        columns = tuple((f.value_sql, f.title) for f in self.fields)
        return Project(base, columns, distinct=self.spec.distinct)

    def _compile_single_group(self, branch: MeasureBranch) -> AlgebraNode:
        """Форма 2: плоская группировка GROUP BY на одной безопасной ветке."""
        tree, plan = self._build_branch_tree(branch, mode="flat")
        self.notes.append(plan.explanation)
        self.notes.extend(plan.steps)
        return tree

    def _compile_base_cte(self, branch: MeasureBranch) -> AlgebraNode:
        """Форма 3: итоги считаются один раз в WITH base, формулы поверх них берут готовые имена."""
        base_tree, plan = self._build_branch_tree(branch, mode="cte")
        self.notes.append(plan.explanation)
        self.notes.extend(plan.steps)

        final_select, _ = self._arrange_columns(mode="cte")
        return Combine(
            branches=(base_tree,),
            key_count=0,
            output_columns=(),
            final_select=final_select,
        )

    def _compile_fan_trap_union(self, branches: list[MeasureBranch]) -> AlgebraNode:
        """Форма 4: независимые ветви считаются раздельно и склеиваются по UNION ключей."""
        branch_trees = []
        for branch in branches:
            branch_tree, _ = self._build_branch_tree(branch, mode="combine")
            branch_trees.append(branch_tree)

        output_columns = tuple(
            (f.branch_index if f.branch_index is not None else 0, f.title)
            for f in self.fields
        )
        final_select, _ = self._arrange_columns(mode="combine")
        self._add_fan_trap_notes(branches)

        return Combine(
            branches=tuple(branch_trees),
            key_count=len(self.dim_fields),
            output_columns=output_columns,
            final_select=final_select,
        )

    # ------------------------------------------------------------ разбор ветвей и узлы
    def _split_into_branches(self) -> list[MeasureBranch]:
        """Разнести показатели по независимым таблицам. MIN, MAX и COUNT DISTINCT
        не портятся от повторов строк и примыкают к первой ветви.
        """
        by_table: dict[str, MeasureBranch] = {}
        repeat_safe: list[CompiledField] = []

        for f in self.fields:
            if not f.is_measure:
                continue
            if f.spec.is_repeat_safe:
                repeat_safe.append(f)
            else:
                if f.spec.table not in by_table:
                    by_table[f.spec.table] = MeasureBranch(index=len(by_table))
                branch = by_table[f.spec.table]
                branch.measure_tables.add(f.spec.table)
                branch.fields.append(f)
                f.branch_index = branch.index

        branches = list(by_table.values()) or [MeasureBranch(index=0)]
        for f in repeat_safe:
            branches[0].fields.append(f)
            f.branch_index = branches[0].index
        return branches

    def _needs_base_cte(self) -> bool:
        """Нужен ли WITH base: да, если хотя бы один итог используется >= 2 раз."""
        if not self.spec.computed:
            return False
        for f in self.fields:
            if not f.is_measure:
                continue
            shown_directly = 0 if f.spec.hidden else 1
            used_in_formulas = sum(
                1 for comp in self.spec.computed
                if comp.left == f.index or comp.right == f.index
            )
            if shown_directly + used_in_formulas >= 2:
                return True
        return False

    def _build_branch_tree(self, branch: MeasureBranch, mode: str) -> tuple[AlgebraNode, object]:
        """Собрать дерево одной ветви: Scan -> Joins -> Filters -> Aggregate -> Having -> Project."""
        branch_fields = self.dim_fields + branch.fields

        # Шаг А. Выясняем в явном виде, какие таблицы нужны этой ветви.
        needed: set[str] = set()
        for f in branch_fields:
            needed.add(f.spec.table)
            needed |= f.formula_tables
        for f in branch.fields:
            for cond in f.spec.conditions:
                needed.add(cond.table)
        for table, _ in self.row_conditions:
            needed.add(table)

        plan = self.link_map.plan_joins(needed, branch.measure_tables)
        if not plan.ok:
            names = ", ".join(f.title for f in branch.fields) or "список"
            raise CannotCompile(f"для подсчёта «{names}» нельзя соединить выбранные таблицы. {plan.explanation}")

        # Шаг Б. Источник, группировка и HAVING.
        tree = self._joined_and_filtered(plan)
        dims = [(f.value_sql, f.title) for f in self.dim_fields]
        unique_group_keys = tuple(dict.fromkeys(sql for sql, _ in dims))
        measures = [(f.measure_sql, f.title) for f in branch.fields]

        tree = Aggregate(tree, unique_group_keys, tuple(measures))
        for flt in self.having_filters:
            target = self.fields[flt.measure]
            tree = Having(tree, self._build_having_condition(flt, target))

        # Шаг В. Финальная проекция зависит от режима (ветвь / base / плоский запрос).
        if mode == "combine":
            keys = tuple((f.value_sql, f.key_alias) for f in self.dim_fields)
            all_params = [p for f in branch.fields for p in f.measure_params]
            return Project(tree, keys + tuple(dims) + tuple(measures), tuple(all_params)), plan

        if mode == "cte":
            all_params = [p for f in branch.fields for p in f.measure_params]
            return Project(tree, tuple(dims) + tuple(measures), tuple(all_params)), plan

        # Режим "flat": собираем столбцы с учётом скрытых полей и вычисляемых формул.
        columns, column_params = self._arrange_columns(mode="flat")
        return Project(tree, columns, column_params), plan

    def _joined_and_filtered(self, plan) -> AlgebraNode:
        """Scan главной таблицы -> цепочка JOIN -> фильтры WHERE сверху."""
        tree: AlgebraNode = Scan(plan.base_table)
        for link in plan.links:
            tree = Join(tree, Scan(link.owner_table), link)
        for table, condition in reversed(self.row_conditions):
            tree = Filter(tree, table, condition)
        return tree

    # ------------------------------------------------------------ столбцы, формулы и условия
    def _arrange_columns(self, mode: str) -> tuple[tuple[tuple[str, str], ...], tuple]:
        """Расставить столбцы и вычисляемые формулы в точном порядке показа пользователю."""
        columns: list[tuple[str, str]] = []
        params: list = []

        def append_computed_before(position: int | None) -> None:
            for comp, comp_title in zip(self.spec.computed, self.computed_titles):
                if comp.before == position:
                    sql, comp_params = self._build_computed_sql(comp, mode)
                    columns.append((sql, comp_title))
                    params.extend(comp_params)

        for field_obj in self.fields:
            append_computed_before(field_obj.index)
            if not field_obj.spec.hidden:
                sql, field_params = field_obj.sql_for(mode)
                columns.append((sql, field_obj.title))
                params.extend(field_params)

        append_computed_before(None)
        return tuple(columns), tuple(params)

    def _build_computed_sql(self, comp: ComputedSpec, mode: str) -> tuple[str, list]:
        left_sql, left_params = self.fields[comp.left].sql_for(mode)
        right_sql, right_params = self.fields[comp.right].sql_for(mode)
        if comp.left_neg:
            left_sql = f"-({left_sql})"
        if comp.right_neg:
            right_sql = f"-({right_sql})"

        if comp.op == "/":
            # * 1.0 отменяет целочисленное деление, NULLIF защищает от деления на ноль.
            sql = f"({left_sql} * 1.0 / NULLIF({right_sql}, 0))"
        else:
            sql = f"({left_sql} {comp.op} {right_sql})"
        return sql, left_params + right_params

    def _build_measure_expr(self, field_spec: FieldSpec, base_value_sql: str) -> tuple[str, list]:
        """Собрать SUM(...) / AVG(...) и при наличии условий — CASE WHEN внутри."""
        agg_template = AGGREGATES[field_spec.aggregate][0]
        if not field_spec.conditions:
            return agg_template.format(base_value_sql), []

        use_signs = field_spec.aggregate == "SUM"
        when_clauses: list[str] = []
        params: list = []

        for cond_spec in field_spec.conditions:
            cond = self._build_condition(cond_spec)
            branch_sql = (
                compile_expression(cond_spec.expression, self.catalog, field_spec.table)[0]
                if cond_spec.expression
                else base_value_sql
            )
            sign = "-" if (use_signs and cond_spec.sign == "-") else ""
            when_clauses.append(f"WHEN {cond.sql} THEN {sign}{branch_sql}")
            params.extend(cond.values())

        else_part = " ELSE 0" if field_spec.aggregate == "SUM" else ""
        inner = f"CASE {' '.join(when_clauses)}{else_part} END"
        return agg_template.format(inner), params

    def _build_condition(self, flt: FilterSpec) -> Condition:
        """Условие WHERE или WHEN. Значение уходит отдельно параметром «?»."""
        column = self.catalog.tables[flt.table].column(flt.column)
        target = f"{flt.table}.{flt.column}"
        template, needs_value = FILTER_OPERATORS[flt.op]
        if not needs_value:
            return Condition(template.format(target), None)

        value: object = flt.value
        if flt.op in ("contains", "starts"):
            # Экранируем спецсимволы LIKE ('%', '_', '\'), чтобы поиск по '%' не стал wildcard-ом.
            escaped = value.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            value = f"%{escaped}%" if flt.op == "contains" else f"{escaped}%"
        elif column.type.strip() == "" or column.is_numeric:
            value = _as_number_if_possible(flt, value, strict=column.type.strip() != "")
        return Condition(template.format(target), value)

    def _build_having_condition(self, flt: FilterSpec, target: CompiledField) -> Condition:
        """Условие HAVING повторяет выражение итога вместе с его параметрами «?»."""
        template, needs_value = FILTER_OPERATORS[flt.op]
        values = tuple(target.measure_params)
        if needs_value:
            values += (_as_number_if_possible(flt, flt.value, strict=True),)
        return Condition(template.format(target.measure_sql), values)

    def _wrap_sort_limit(self, tree: AlgebraNode) -> AlgebraNode:
        order_parts: list[str] = []
        for f in self.fields:
            if not f.spec.hidden and f.spec.sort:
                direction = "DESC" if f.spec.sort == "desc" else "ASC"
                order_parts.append(f"{quote_identifier(f.title)} {direction}")
        for comp, comp_title in zip(self.spec.computed, self.computed_titles):
            if comp.sort:
                direction = "DESC" if comp.sort == "desc" else "ASC"
                order_parts.append(f"{quote_identifier(comp_title)} {direction}")

        limit = min(self.spec.limit, MAX_ROWS) if self.spec.limit is not None else MAX_ROWS
        if self.spec.limit is None or self.spec.limit > MAX_ROWS:
            self.notes.append(f"Показано не более {MAX_ROWS} строк.")
        return SortLimit(tree, tuple(order_parts), limit)

    def _add_fan_trap_notes(self, branches: list[MeasureBranch]) -> None:
        needed: set[str] = {f.spec.table for f in self.dim_fields}
        needed |= {table for table, _ in self.row_conditions}
        for branch in branches:
            for f in branch.fields:
                needed.add(f.spec.table)
                for cond in f.spec.conditions:
                    needed.add(cond.table)

        measure_tables: set[str] = set()
        for branch in branches:
            measure_tables |= branch.measure_tables

        whole_plan = self.link_map.plan_joins(needed, measure_tables)
        if whole_plan.verdict is Verdict.FAN_TRAP:
            self.notes.append(whole_plan.explanation)
            self.notes.extend(whole_plan.steps)
        self.notes.append(
            f"Итоги из {len(branches)} разных таблиц посчитаны отдельными запросами и склеены "
            f"по объединению групп (нет значения - 0)."
        )


# ================================================================ мелкие помощники
def _field_value_sql(field_spec: FieldSpec, catalog: Catalog) -> tuple[str, set[str]]:
    if field_spec.expression:
        return compile_expression(field_spec.expression, catalog, field_spec.table)
    return f"{field_spec.table}.{field_spec.column}", set()


def _as_number_if_possible(flt: FilterSpec, text: str, strict: bool):
    """Принять и «1,5», и «1.5». strict=True означает числовую колонку (текст = ошибка)."""
    try:
        number = float(str(text).replace(",", "."))
        if not math.isfinite(number):
            raise ValueError
        return number
    except ValueError:
        if strict:
            raise SpecError(f"«{text}» - не число (условие по «{flt.column}»).") from None
        return text


def _format_conditions(conds: tuple[FilterSpec, ...]) -> str:
    if not conds:
        return ""

    def one(c: FilterSpec) -> str:
        val = f" {c.value}" if c.value else ""
        return f"{c.column}{c.op}{val}"

    if len(conds) == 1 and conds[0].sign == "+":
        return f" [{one(conds[0])}]"
    parts = [f"{'−' if c.sign == '-' else '+'} {one(c)}" for c in conds]
    return f" [{', '.join(parts)}]"


def _build_field_titles(
    fields: tuple[FieldSpec, ...],
    labels: dict[str, str],
    table_labels: dict[str, tuple[str, str]],
) -> list[str]:
    """Подобрать уникальные человеческие заголовки для всех полей."""
    def plain(f: FieldSpec, qualified: bool) -> str:
        if f.expression and f.expression.strip() != f.column:
            name = f.expression
        else:
            name = labels.get(f.column, f.column)
            if qualified:
                name = f"{table_labels.get(f.table, (f.table,))[0]}.{name}"
        name += _format_conditions(f.conditions)
        return f"{AGGREGATES[f.aggregate][1]}: {name}" if f.aggregate else name

    base = [f.alias or plain(f, False) for f in fields]
    titles = [
        f.alias or (plain(f, True) if base.count(base[i]) > 1 else base[i])
        for i, f in enumerate(fields)
    ]
    seen: dict[str, int] = {}
    for i, title in enumerate(titles):
        seen[title] = seen.get(title, 0) + 1
        if seen[title] > 1:
            titles[i] = f"{title} ({seen[title]})"
    return titles


def _build_computed_titles(computed: tuple[ComputedSpec, ...], field_titles: list[str]) -> list[str]:
    used = set(field_titles)
    out: list[str] = []
    for comp in computed:
        left, right = field_titles[comp.left], field_titles[comp.right]
        if comp.left_neg:
            left = f"-{left}"
        if comp.right_neg:
            right = f"-{right}"
        title = comp.alias or f"{left} {comp.op} {right}"
        base, n = title, 2
        while title in used:
            title = f"{base} ({n})"
            n += 1
        used.add(title)
        out.append(title)
    return out