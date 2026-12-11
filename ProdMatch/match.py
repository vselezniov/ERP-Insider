"""
Главный модуль сличения накладной со справочником (Задача №1).
Читает данные из внешних текстовых файлов (завтра на их месте может быть запрос к БД).
"""
from pathlib import Path
from domain import Decision, ItemVerdict, Product
from parser import ProductParser

# ===========================================================================
# ПАПКИ И ФАЙЛЫ (достаточно подставить другие имена для новой проверки)
# ===========================================================================
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

CATALOG_FILE = DATA_DIR / "catalog.txt"
INVOICE_FILE = DATA_DIR / "nakladnaya.txt"
EXPECTED_FILE = DATA_DIR / "expected.txt"
REPORT_FILE = DATA_DIR / "obyasnenie.txt"    # сюда пишется разбор каждой строки


class SemanticRanker:
    """Упорядочивает спорных кандидатов по косинусной близости (a @ b в R^384)."""

    MODEL_NAME = "intfloat/multilingual-e5-small"

    def __init__(self):
        self._model = None
        self._failed = False
        self._cache = {}

    def _ensure_loaded(self) -> bool:
        if self._model is not None:
            return True
        if self._failed:
            return False
        try:
            print("   Загружаю языковую модель по требованию (~5-15 сек)...", flush=True)
            from sentence_transformers import SentenceTransformer
            try:
                self._model = SentenceTransformer(self.MODEL_NAME, local_files_only=True)
            except Exception:
                self._model = SentenceTransformer(self.MODEL_NAME)
            return True
        except Exception:
            self._failed = True
            print("   Модель недоступна: кандидаты идут в порядке справочника (статусы те же).", flush=True)
            return False

    def _vector(self, text: str):
        if text not in self._cache:
            self._cache[text] = self._model.encode("query: " + text, normalize_embeddings=True)
        return self._cache[text]

    def sort(self, query: Product, candidates: list[Product]) -> list[Product]:
        """Возвращает кандидатов, отсортированных от самого близкого по смыслу к дальнему."""
        if len(candidates) < 2 or not self._ensure_loaded():
            return candidates
        q_vec = self._vector(query.meaning)
        return sorted(candidates, key=lambda item: float(q_vec @ self._vector(item.meaning)), reverse=True)


class Catalog:
    """Эталонный справочник магазина и движок принятия решений по накладной."""

    def __init__(self, raw_items: list[str], parser: ProductParser, ranker: SemanticRanker):
        self.parser = parser
        self.ranker = ranker
        self.items: list[Product] = []
        self.known_variants: dict[str, set[str]] = {}

        for line in raw_items:
            item = parser.parse(line)
            if item.category is None:
                raise ValueError(f"Товар «{line}» не распознан: добавьте категорию в ProductParser.CATEGORIES.")
            self.items.append(item)
            self.known_variants.setdefault(item.category, set()).update(item.extra)

    def match(self, raw_line: str) -> Decision:
        """Главная операция: переводит строку накладной в одно из трёх решений."""
        query = self.parser.parse(raw_line)
        variants = self.known_variants.get(query.category, set())

        # Каждый товар справочника получает вердикт: конфликты (отвергнут) и пробелы.
        verdicts = [ItemVerdict(item,
                                conflicts=query.conflicts_with(item, variants),
                                missing=query.missing_against(item))
                    for item in self.items]
        survivors = [v for v in verdicts if not v.eliminated]

        # РЕШЕНИЕ (первое сработавшее правило):
        #   1. Отвергнуты все товары справочника          -> НЕТ В БАЗЕ
        #   2. Остался один товар и всё подтверждено      -> АВТО
        #   3. Иначе (несколько товаров или есть пробелы) -> ПРОВЕРИТЬ
        # Если категория строки не распознана, по категории никто не отвергается,
        # но АВТО невозможен: «категория не распознана» входит в пробелы.
        if not survivors:
            reason = f"Исключены все {len(self.items)} позиций справочника."
            return Decision(query, "НЕТ В БАЗЕ", reason, [], verdicts)

        if len(survivors) == 1 and survivors[0].confirmed:
            reason = "Единственный подходящий товар; все признаки подтверждены."
            return Decision(query, "АВТО", reason, [survivors[0].item], verdicts)

        ordered = self.ranker.sort(query, [v.item for v in survivors])
        if query.category is None:
            reason = f"Категория незнакома словарю (вариантов: {len(ordered)})."
        elif len(survivors) == 1:
            reason = "Один кандидат, но не хватает: " + "; ".join(survivors[0].missing) + "."
        else:
            reason = f"Подходящих вариантов: {len(ordered)} (отсортированы по смыслу)."
        return Decision(query, "ПРОВЕРИТЬ", reason, ordered, verdicts)


def read_lines(path: Path) -> list[str]:
    """Читает непустые строки из файла в папке скрипта (пропускает строки с #)."""
    with path.open(encoding="utf-8") as f:
        return [s for line in f if (s := line.strip()) and not s.startswith("#")]


def parse_expected(raw: str) -> tuple[str, str | None]:
    """Разбирает эталон: Товар | НЕТ В БАЗЕ | ПРОВЕРИТЬ | ПРОВЕРИТЬ => Товар."""
    if raw.startswith("ПРОВЕРИТЬ"):
        _, _, target = raw.partition("=>")
        return "ПРОВЕРИТЬ", target.strip() or None
    if raw == "НЕТ В БАЗЕ":
        return "НЕТ В БАЗЕ", None
    return "АВТО", raw


def explain(d: Decision) -> str:
    """Разбор строки по КАЖДОМУ товару справочника (пишется в obyasnenie.txt)."""
    out = [f"Строка: {d.query.raw}", f"Решение: {d.status}. {d.reason}"]
    if d.query.notes:
        out.append("Заметки разбора: " + "; ".join(d.query.notes))
    for v in d.verdicts:
        if v.eliminated:
            out.append(f"  ✗ {v.item.raw}")
            out += [f"       ОТВЕРГНУТ: {c}" for c in v.conflicts]
        else:
            out.append(f"  ✓ {v.item.raw}" + ("  (всё подтверждено)" if v.confirmed else ""))
            out += [f"       НЕ ХВАТАЕТ: {m}" for m in v.missing]
    return "\n".join(out)


def main():
    catalog_lines = read_lines(CATALOG_FILE)
    invoice_lines = read_lines(INVOICE_FILE)
    expected_lines = read_lines(EXPECTED_FILE)
    if len(invoice_lines) != len(expected_lines):
        raise SystemExit(f"Не совпадает число строк: {INVOICE_FILE} и {EXPECTED_FILE}.")

    catalog = Catalog(catalog_lines, ProductParser(), SemanticRanker())
    passed = 0
    details: list[str] = []

    for idx, (line, exp_raw) in enumerate(zip(invoice_lines, expected_lines), 1):
        d = catalog.match(line)
        want_status, want_first = parse_expected(exp_raw)
        first = d.candidates[0].raw if d.candidates else None
        ok = (d.status == want_status) and (want_first is None or first == want_first)
        passed += int(ok)

        mark = "OK" if ok else "FAIL"
        shown = " | ".join(c.raw for c in d.candidates[:2]) or "—"
        print(f"{idx:2}. [{mark:4}] [{d.status:9}] {line:36} -> {shown}")
        print(f"             Причина: {d.reason}")
        details.append(explain(d))

    with REPORT_FILE.open("w", encoding="utf-8") as f:
        summary = f"Итого: {passed} из {len(invoice_lines)} пройдено."
        f.write("\n\n".join(details) + f"\n\n{summary}\n")

    print(f"\nПодробный разбор по каждому товару: {REPORT_FILE.relative_to(BASE_DIR)}")
    print(f"Файлы: {CATALOG_FILE.name}, {INVOICE_FILE.name}, {EXPECTED_FILE.name}")
    print(f"Итог проверки: {passed} из {len(invoice_lines)} пройдено.")


if __name__ == "__main__":
    main()