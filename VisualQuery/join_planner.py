"""
Связи между таблицами: как соединить таблицы вопроса и не задвоить суммы.

УРОВНИ ДЕТАЛИЗАЦИИ:
  1. LinkMap.plan_joins()      главный вход: вердикт SAFE / FAN_TRAP / FOREIGN_MEASURE / UNRELATED.
  2. _plan_from_base()         когда есть одна главная таблица — строим воспроизводимую цепочку JOIN.
  3. _explain_conflict()       когда одной главной нет — ищем, какие ветки столкнулись (Fan Trap)
                               и через какой «мост» их можно связать.

ЕДИНСТВЕННОЕ ПРАВИЛО СХЕМЫ
  Каждая связь ведёт от «детали» к её «хозяину» (doc_lines -> docs -> warehouses).
  У детали хозяин ровно один, поэтому при движении по стрелке строки не множатся.
  Задвоение возникает, когда в запросе две независимые детали сходятся на одном хозяине.

Точка останова: LinkMap.plan_joins().
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Verdict(Enum):
    """Итог проверки плана соединения."""
    SAFE = "SAFE"                        # можно одним простым SELECT
    FAN_TRAP = "FAN_TRAP"                # две таблицы-детали сошлись на одном хозяине
    FOREIGN_MEASURE = "FOREIGN_MEASURE"  # число хотят взять не из главной таблицы
    UNRELATED = "UNRELATED"              # общего хозяина у таблиц нет
    UNKNOWN_TABLE = "UNKNOWN_TABLE"      # таблицы нет в карте связей


@dataclass(frozen=True)
class TableLink:
    """Связь «деталь -> хозяин»: у каждой записи detail_table ровно одна запись owner_table."""
    detail_table: str
    owner_table: str
    fk_column: str
    explanation: str
    owner_column: str = "id"

    def sql_on(self) -> str:
        return f"{self.detail_table}.{self.fk_column} = {self.owner_table}.{self.owner_column}"


@dataclass
class JoinPlan:
    """Результат планирования: вердикт, цепочка JOIN и объяснение для человека."""
    verdict: Verdict
    explanation: str
    base_table: str | None = None
    links: list[TableLink] = field(default_factory=list)
    bridge_tables: list[str] = field(default_factory=list)
    branch_tables: list[str] = field(default_factory=list)
    shared_owners: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.verdict is Verdict.SAFE


# ================================================================ карта связей
class LinkMap:
    """Хранит граф связей N:1 (без циклов) и строит безопасный план соединения."""

    def __init__(
        self,
        links: list[TableLink],
        labels: dict[str, tuple[str, str]] | None = None,
        extra_tables: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        self.links = links
        self.labels = labels or {}

        # extra_tables нужны, чтобы одинокие таблицы без связей тоже считались известными.
        linked_tables = {t for link in links for t in (link.detail_table, link.owner_table)}
        self.tables = linked_tables | set(extra_tables)

        self._links_from: dict[str, list[TableLink]] = {}
        for link in links:
            self._links_from.setdefault(link.detail_table, []).append(link)

        # Проверяем отсутствие циклов один раз при старте: дальше можно смело обходить граф без защиты от зацикливания.
        self._check_no_cycles()

    def label(self, table: str, plural: bool = True) -> str:
        pair = self.labels.get(table)
        if not pair:
            return table
        return f"{pair[1] if plural else pair[0]} ({table})"

    # ------------------------------------------------------------ главный вход
    def plan_joins(
        self,
        needed_tables: set[str],
        measure_tables: set[str] | frozenset[str] = frozenset(),
    ) -> JoinPlan:
        """Решить, можно ли собрать запрос одним SELECT, и вернуть готовый JoinPlan."""
        if not needed_tables:
            return JoinPlan(Verdict.UNKNOWN_TABLE, "Не указано ни одной таблицы.")

        unknown = needed_tables - self.tables
        if unknown:
            return JoinPlan(Verdict.UNKNOWN_TABLE, f"Таблицы нет в карте связей: {sorted(unknown)}")

        # Ищем главную таблицу — ту, от которой по стрелкам N:1 доходим до всех остальных.
        # Так как циклов нет, такая таблица среди нужных может быть не больше одной.
        for table in sorted(needed_tables):
            if needed_tables <= self.tables_reachable_from(table):
                return self._plan_from_base(table, needed_tables, set(measure_tables))

        return self._explain_conflict(needed_tables)

    # ------------------------------------------------------------ построение цепочки и разбор конфликта
    def _plan_from_base(self, base: str, needed: set[str], measures: set[str]) -> JoinPlan:
        """Главная таблица найдена: проверяем источник чисел и собираем порядок JOIN."""
        foreign_measures = measures - {base}
        if foreign_measures:
            # Нельзя суммировать колонку хозяина при чтении детали:
            # сумма накладной повторится столько раз, сколько в ней строк.
            names = ", ".join(self.label(t) for t in sorted(foreign_measures))
            return JoinPlan(
                Verdict.FOREIGN_MEASURE,
                base_table=base,
                explanation=(
                    f"Главная таблица - {self.label(base)}, а числа хотят взять из "
                    f"«{names}»: одно значение оттуда приклеится к каждой строке "
                    f"главной таблицы и посчитается несколько раз."
                ),
            )

        joined = {base}
        links: list[TableLink] = []
        bridges: list[str] = []
        steps: list[str] = []

        # Сортируем цели, чтобы порядок JOIN в SQL всегда был одинаковым (а не зависел от хэша set).
        for target in sorted(needed - {base}):
            for link in self.find_chain(base, target):
                if link.owner_table in joined:
                    continue  # промежуточный справочник уже присоединён другой веткой
                joined.add(link.owner_table)
                links.append(link)
                if link.owner_table in needed:
                    steps.append(link.explanation)
                else:
                    bridges.append(link.owner_table)
                    steps.append(f"{link.explanation} [«{link.owner_table}» добавлена как мост]")

        return JoinPlan(
            Verdict.SAFE,
            base_table=base,
            links=links,
            bridge_tables=bridges,
            steps=steps,
            explanation=f"Одним простым SELECT от главной таблицы: {self.label(base)}.",
        )

    def _explain_conflict(self, needed: set[str]) -> JoinPlan:
        """Главной таблицы нет: разбираемся, это Fan Trap или несвязанные таблицы."""
        # Шаг 1. Для каждой таблицы запроса смотрим, до каких других нужных таблиц она дотягивается.
        reachable_needed = {
            table: self.tables_reachable_from(table) & needed
            for table in needed
        }

        # Шаг 2. Ищем нижние «ветки» — таблицы, на которые не ссылается ни одна другая нужная таблица.
        # Например, для {doc_lines, payments, docs, partners} ветками будут doc_lines и payments.
        branches: list[str] = []
        for candidate in sorted(needed):
            has_child_in_query = any(
                other != candidate and candidate in reachable_needed[other]
                for other in needed
            )
            if not has_child_in_query:
                branches.append(candidate)

        # Шаг 3. Проверяем, есть ли общие справочники-хозяева, на которых сходятся все ветки.
        common_owners = set.intersection(*(reachable_needed[b] for b in branches))
        shared = sorted(common_owners)
        branch_names = ", ".join(self.label(branch) for branch in branches)

        if not shared:
            # Ищем в остальной схеме таблицу-«мост», из которой видны все выбранные таблицы
            # (например, doc_lines умеет связать items и warehouses).
            connectors = [
                table for table in sorted(self.tables - needed)
                if needed <= self.tables_reachable_from(table)
            ]
            hint = (
                f" Их свяжет любая таблица, ссылающаяся на все: {', '.join(connectors)} - "
                f"добавьте в запрос колонку из неё."
                if connectors else ""
            )
            return JoinPlan(
                Verdict.UNRELATED,
                branch_tables=branches,
                explanation=(
                    f"Между таблицами {branch_names} нет общего справочника, "
                    f"по которому их можно соединить.{hint}"
                ),
            )

        steps = []
        for branch in branches:
            chain = self.find_chain(branch, shared[0])
            names = [self.label(branch)] + [self.label(link.owner_table) for link in chain]
            steps.append("Ветка: " + " -> ".join(names))

        owners = ", ".join(self.label(t) for t in shared)
        return JoinPlan(
            Verdict.FAN_TRAP,
            branch_tables=branches,
            shared_owners=shared,
            steps=steps,
            explanation=(
                f"Fan Trap: независимые таблицы {branch_names} сходятся на «{owners}». "
                f"В одном SELECT строки перемножились бы и суммы стали бы неверными. "
                f"Решение: посчитать каждую таблицу отдельно и склеить итоги."
            ),
        )

    # ------------------------------------------------------------ поиск путей по графу
    def tables_reachable_from(self, start: str) -> set[str]:
        """Все таблицы, до которых можно дойти вверх по стрелкам от start (включая её саму)."""
        seen = {start}
        to_visit = [start]
        while to_visit:
            current = to_visit.pop()
            for link in self._links_from.get(current, []):
                if link.owner_table not in seen:
                    seen.add(link.owner_table)
                    to_visit.append(link.owner_table)
        return seen

    def find_chain(self, start: str, goal: str) -> list[TableLink]:
        """Единственная цепочка от start до goal. Если путей два — падаем явно: угадывать нельзя."""
        chains = self._all_chains(start, goal)
        if not chains:
            raise ValueError(f"От «{start}» до «{goal}» нет цепочки связей.")
        if len(chains) > 1:
            raise ValueError(
                f"От «{start}» до «{goal}» есть {len(chains)} цепочек: "
                f"нужно решить, какая из них правильная."
            )
        return chains[0]

    def _all_chains(self, start: str, goal: str) -> list[list[TableLink]]:
        if start == goal:
            return [[]]
        chains = []
        for link in self._links_from.get(start, []):
            for rest in self._all_chains(link.owner_table, goal):
                chains.append([link] + rest)
        return chains

    def _check_no_cycles(self) -> None:
        for link in self.links:
            if link.detail_table in self.tables_reachable_from(link.owner_table):
                raise ValueError(f"Цикл в связях: {link.detail_table} <-> {link.owner_table}")