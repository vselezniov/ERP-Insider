"""
Проверка порогов экрана.

CSS и JavaScript не могут взять условие «это телефон» из одного места без
шага сборки, поэтому оно записано в нескольких файлах. Этот скрипт следит,
чтобы копии не разошлись. Запуск: python check_breakpoints.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent / "web" / "src"


def read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def js_query(file: str, constant: str) -> str:
    """Строка из объявления вида: const ИМЯ = "...";"""
    return re.search(rf'const {constant} =\s*"([^"]+)"', read(file)).group(1)


def main() -> int:
    mobile = js_query("00_viewport.js", "MOBILE_QUERY")
    landscape = js_query("13_mobile_layout.js", "LANDSCAPE_QUERY")
    mobile_css = read("mobile.css")
    width = int(re.search(r"max-width: (\d+)px", mobile).group(1))
    height = int(re.search(r"max-height: (\d+)px", mobile).group(1))
    middle = read("styles.css")

    checks = {
        "мобильный порог: 00_viewport.js = mobile.css": f"@media {mobile} {{" in mobile_css,
        "телефон боком: 13_mobile_layout.js = mobile.css": f"@media {landscape} {{" in mobile_css,
        "средний экран начинается там, где кончается мобильный":
            f"(min-width: {width + 1}px)" in middle and f"(min-height: {height + 1}px)" in middle,
    }
    for title, passed in checks.items():
        print(f"[{'ОК' if passed else 'ОШИБКА'}] {title}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
