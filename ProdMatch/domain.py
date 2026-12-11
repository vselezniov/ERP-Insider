"""
Предметная область Задачи №1: товар как набор характеристик и правила сверки.
Здесь нет парсинга текста, работы с файлами и нейросети — только логика бизнеса.

====================================================================
КАК ПРОГРАММА РЕШАЕТ, ЧТО ЭТО ЗА ТОВАР
====================================================================
Строка накладной сверяется с КАЖДЫМ товаром справочника по признакам:
категория, объём/вес, жирность, бренд, газация, уточняющие слова.

Для одного признака (объём, жирность, бренд, газация):

    в накладной | у эталона | итог
    ------------+-----------+---------------------------------------------
    указан      | такой же  | подтверждён
    указан      | другой    | КОНФЛИКТ — товар отвергается
    указан      | не указан | КОНФЛИКТ — у эталона такого признака нет
    не указан   | указан    | ПРОБЕЛ   — АВТО нельзя, нужен человек
    не указан   | не указан | ничего

    КОНФЛИКТ = этот товар справочника точно не подходит.
    ПРОБЕЛ   = товар может подойти, но данных в строке не хватает.

Категория и уточняющие слова («ванильный», «рассыпчатый») — по тем же идеям,
см. список сообщений ниже.

====================================================================
ВСЕ СООБЩЕНИЯ, КОТОРЫЕ ВЫДАЁТ ПРОГРАММА (закрытый список)
====================================================================
В отчёте перед каждым сообщением стоит метка: ОТВЕРГНУТ или НЕ ХВАТАЕТ.

 ОТВЕРГНУТ (товар справочника исключён)           пример строки накладной
 ------------------------------------------------ ------------------------------
 категория (X != Y)                               Йогурт JLC 1 л 2,5%
 объём/вес (1000 мл != 500 мл)                    Lapte JLC 500ml 2.5%
 жирность (2.5% != 3.2%)                          Молоко ЖЛК 3,2% 1л
 бренд (ALBA != JLC)                              Lapte Alba 2.5% 1L
 газация (ГАЗ != НЕГАЗ)                           Apa carbogazoasa OM 1.5l
 <признак>: в накладной «…», у эталона            Ulei de floarea soarelui
   признака нет                                     Floris 1l 2,5%
 уточнение «…» относится к другому варианту       Творог ванильный JLC 200 г
                                                    (отказ для товара «Творог рассыпчатый»)

 НЕ ХВАТАЕТ (АВТО ставить нельзя, нужен человек)
 ------------------------------------------------ ------------------------------
 категория не распознана словарём                 Ряженка JLC 1 л 2,5%
 не указано: <признак>                            Lapte JLC 1l
 неразобранные слова «…»                          Lapte JLC 1l 2,5% bio
 в справочнике уточняется «…»                     Творог JLC 200g

Итоговое решение по строке принимает Catalog.match() в match.py.
"""
from __future__ import annotations
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Quantity:
    """Количество, приведённое к базовой единице (мл или г). Например: 1 л -> 1000 мл."""
    amount: int
    unit: str

    def __str__(self) -> str:
        return f"{self.amount} {self.unit}"


@dataclass(frozen=True)
class Fat:
    """Жирность в процентах. Например: 2.5 -> '2.5%'."""
    percent: float

    def __str__(self) -> str:
        return f"{self.percent:g}%"


@dataclass(frozen=True)
class Product:
    """Товар (строка справочника или накладной), разобранный на проверяемые факты."""
    raw: str
    meaning: str                  # словесная основа без цифр и бренда (для модели)
    category: str | None
    brand: str | None
    quantity: Quantity | None
    fat: Fat | None
    sparkling: str | None         # "ГАЗ" | "НЕГАЗ" | None
    extra: tuple[str, ...] = ()   # прочие слова (вкус, сорт и т.п.)
    notes: tuple[str, ...] = ()   # заметки разбора (например, исправленная опечатка)

    def conflicts_with(self, catalog_item: Product, known_variants: set[str]) -> list[str]:
        """КОНФЛИКТЫ: причины, по которым товар справочника ОТВЕРГАЕТСЯ (таблица в шапке файла)."""
        conflicts: list[str] = []

        if self.category is not None and self.category != catalog_item.category:
            conflicts.append(f"категория ({self.category} != {catalog_item.category})")

        checks = [
            ("объём/вес", self.quantity,  catalog_item.quantity),
            ("жирность",  self.fat,       catalog_item.fat),
            ("бренд",     self.brand,     catalog_item.brand),
            ("газация",   self.sparkling, catalog_item.sparkling),
        ]
        for label, q_val, c_val in checks:
            if q_val is not None and c_val is not None and q_val != c_val:
                conflicts.append(f"{label} ({q_val} != {c_val})")
            elif q_val is not None and c_val is None:
                conflicts.append(f"{label}: в накладной «{q_val}», у эталона признака нет")

        # Если категория совпала, но в накладной назван известный справочнику вариант («ванильный»),
        # которого нет у этого товара — значит это другой вариант товара.
        if self.category is not None and self.category == catalog_item.category:
            for word in self.extra:
                if word in known_variants and word not in catalog_item.extra:
                    conflicts.append(f"уточнение «{word}» относится к другому варианту товара")

        return conflicts

    def missing_against(self, catalog_item: Product) -> list[str]:
        """ПРОБЕЛЫ: чего не хватает в строке накладной, чтобы можно было поставить АВТО."""
        missing: list[str] = []

        if self.category is None:
            missing.append("категория не распознана словарём")

        checks = [
            ("объём/вес", self.quantity,  catalog_item.quantity),
            ("жирность",  self.fat,       catalog_item.fat),
            ("бренд",     self.brand,     catalog_item.brand),
            ("газация",   self.sparkling, catalog_item.sparkling),
        ]
        for label, q_val, c_val in checks:
            if q_val is None and c_val is not None:
                missing.append(f"не указано: {label}")

        if self.category == catalog_item.category and self.extra != catalog_item.extra:
            unknown_in_line = [w for w in self.extra if w not in catalog_item.extra]
            missing_from_line = [w for w in catalog_item.extra if w not in self.extra]
            if unknown_in_line:
                missing.append(f"неразобранные слова «{' '.join(unknown_in_line)}»")
            if missing_from_line:
                missing.append(f"в справочнике уточняется «{' '.join(missing_from_line)}»")

        return missing


@dataclass
class ItemVerdict:
    """Результат проверки одной позиции справочника против строки накладной."""
    item: Product
    conflicts: list[str] = field(default_factory=list)   # причины отказа
    missing: list[str] = field(default_factory=list)     # чего не хватает

    @property
    def eliminated(self) -> bool:
        """Товар справочника отвергнут (есть хотя бы один конфликт)."""
        return bool(self.conflicts)

    @property
    def confirmed(self) -> bool:
        """Всё подтверждено: нет ни конфликтов, ни пробелов."""
        return not self.conflicts and not self.missing


@dataclass
class Decision:
    """Итоговое решение по одной строке накладной."""
    query: Product
    status: str                  # "АВТО" | "ПРОВЕРИТЬ" | "НЕТ В БАЗЕ"
    reason: str                  # понятное объяснение причины статуса
    candidates: list[Product]    # подходящие товары (в порядке близости смысла)
    verdicts: list[ItemVerdict]  # детали проверки по каждому товару справочника
