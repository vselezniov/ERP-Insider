"""
Нормализация текста накладной и справочника в объект Product.
Все словари, регулярные выражения и поиск опечаток сосредоточены только здесь.
"""
import re
from domain import Fat, Product, Quantity


class ProductParser:
    """Превращает сырую строку текста (RU/RO) в структурированный Product."""

    MIN_TYPO_LEN = 5
    MIN_FAT_PCT, MAX_FAT_PCT = 0.5, 40.0

    LETTERS = "a-zа-яёăâîșțşţ"
    B_LEFT = f"(?<![{LETTERS}])"
    B_RIGHT = f"(?![{LETTERS}])"

    ABBREVIATIONS = {"м-ко": "молоко", "смт": "сметана", "н/г": "негазированная", "тетр": ""}
    BRANDS = {
        "jlc": "JLC", "жлк": "JLC",
        "alba": "ALBA", "альба": "ALBA",
        "om": "OM", "ом": "OM",
        "floris": "FLORIS",
    }
    STILL_WORDS = ["негазированная", "негазированный", "негазированное", "негаз", "plata", "plată", "still"]
    SPARKLING_WORDS = ["газированная", "газированный", "газированное", "газ", "carbogazoasa", "carbogazoasă", "sparkling"]

    CATEGORIES = {
        "молоко": ["lapte"],
        "кефир": ["chefir", "kefir"],
        "сметана": ["smantana", "smântână", "smintina"],
        "вода": ["apa", "apă"],
        "творог": ["branza de vaci", "brânză de vaci"],
        "масло подсолнечное": ["подсолнечное масло", "ulei de floarea soarelui", "ulei floarea soarelui"],
        "йогурт": ["iaurt"],
        "сыр": ["branza", "brânză"],
    }
    FAT_CATEGORIES = {"молоко", "кефир", "сметана"}

    def __init__(self):
        # Индекс всех написаний категорий, отсортированный от длинных фраз к коротким
        self._phrase_map = {}
        for cat, spellings in self.CATEGORIES.items():
            self._phrase_map[cat] = cat
            for sp in spellings:
                self._phrase_map[sp] = cat
        self._phrases = sorted(self._phrase_map, key=len, reverse=True)

    def parse(self, raw: str) -> Product:
        """Разбирает строку в объект Product."""
        notes: list[str] = []
        text = self._normalize_abbreviations(raw.lower().replace(",", "."))

        sparkling, text = self._pop_sparkling(text)
        fat, text = self._pop_fat_percent(text)
        quantity, text = self._pop_quantity(text)
        brand, text = self._pop_brand(text)

        meaning = " ".join(text.split()) or raw.lower()
        category, text = self._pop_category(meaning, notes)

        if fat is None and category in self.FAT_CATEGORIES:
            fat, text = self._pop_fat_without_percent(text, notes)

        extra = tuple(sorted(re.findall(f"[{self.LETTERS}]+|\\d+(?:\\.\\d+)?", text)))
        return Product(raw, meaning, category, brand, quantity, fat, sparkling, extra, tuple(notes))

    def _word_re(self, phrase: str) -> re.Pattern:
        return re.compile(self.B_LEFT + re.escape(phrase) + self.B_RIGHT)

    def _cut(self, text: str, m: re.Match) -> str:
        return text[: m.start()] + " " + text[m.end():]

    def _normalize_abbreviations(self, text: str) -> str:
        for abbr, full in self.ABBREVIATIONS.items():
            pattern = self.B_LEFT + re.escape(abbr) + r"\.?" + self.B_RIGHT
            text = re.sub(pattern, full, text)
        return text

    def _pop_sparkling(self, text: str) -> tuple[str | None, str]:
        for word in self.STILL_WORDS:
            m = self._word_re(word).search(text)
            if m:
                return "НЕГАЗ", self._cut(text, m)
        for word in self.SPARKLING_WORDS:
            m = self._word_re(word).search(text)
            if m:
                return "ГАЗ", self._cut(text, m)
        return None, text

    def _pop_fat_percent(self, text: str) -> tuple[Fat | None, str]:
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        return (Fat(float(m.group(1))), self._cut(text, m)) if m else (None, text)

    def _pop_quantity(self, text: str) -> tuple[Quantity | None, str]:
        text = re.sub(
            rf"(?<![\d.])(\d{{1,3}})\.(\d{{3}})(?=\s*(?:мл|ml|гр|gr|г|g){self.B_RIGHT})",
            r"\1\2", text,
        )
        m = re.search(rf"(\d+(?:\.\d+)?)\s*(мл|ml|л|l|кг|kg|гр|gr|г|g){self.B_RIGHT}", text)
        if m is None:
            return None, text
        val, unit = float(m.group(1)), m.group(2)
        if unit in ("л", "l"):
            qty = Quantity(round(val * 1000), "мл")
        elif unit in ("мл", "ml"):
            qty = Quantity(round(val), "мл")
        elif unit in ("кг", "kg"):
            qty = Quantity(round(val * 1000), "г")
        else:
            qty = Quantity(round(val), "г")
        return qty, self._cut(text, m)

    def _pop_brand(self, text: str) -> tuple[str | None, str]:
        for m in re.finditer(f"[{self.LETTERS}]+", text):
            word = m.group(0)
            if word in self.BRANDS:
                return self.BRANDS[word], self._cut(text, m)
        return None, text

    def _pop_category(self, text: str, notes: list[str]) -> tuple[str | None, str]:
        for phrase in self._phrases:
            m = self._word_re(phrase).search(text)
            if m:
                return self._phrase_map[phrase], self._cut(text, m)

        for m in re.finditer(f"[{self.LETTERS}]+", text):
            word = m.group(0)
            if len(word) < self.MIN_TYPO_LEN:
                continue
            for phrase in self._phrases:
                if " " not in phrase and len(phrase) >= self.MIN_TYPO_LEN and self._is_one_typo(word, phrase):
                    notes.append(f"«{word}» принято как «{phrase}» (1 опечатка)")
                    return self._phrase_map[phrase], self._cut(text, m)
        return None, text

    def _pop_fat_without_percent(self, text: str, notes: list[str]) -> tuple[Fat | None, str]:
        for m in re.finditer(r"(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])", text):
            val = float(m.group(1))
            if self.MIN_FAT_PCT <= val <= self.MAX_FAT_PCT:
                notes.append(f"жирность {val:g}% взята из числа без %")
                return Fat(val), self._cut(text, m)
        return None, text

    @staticmethod
    def _is_one_typo(a: str, b: str) -> bool:
        if a == b or abs(len(a) - len(b)) > 1:
            return False
        if len(a) == len(b):
            diffs = [i for i in range(len(a)) if a[i] != b[i]]
            if len(diffs) == 1:
                return True
            if len(diffs) == 2 and diffs[1] == diffs[0] + 1:
                i, j = diffs
                return a[i] == b[j] and a[j] == b[i]
            return False
        short, long = (a, b) if len(a) < len(b) else (b, a)
        return any(long[:i] + long[i + 1:] == short for i in range(len(long)))
