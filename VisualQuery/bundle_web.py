"""
Сборщик единого файла web/builder.html из модулей в web/src/.

ЗАЧЕМ СКЛЕИВАТЬ ВСЁ В ОДИН HTML-ФАЙЛ
  Чтобы конструктор запускался с нуля без Node.js, сборщиков вроде Vite/Webpack
  и настройки раздачи десятков файлов по сети. Разрабатывать удобно по частям
  в web/src/, а браузеру отдаётся один самодостаточный файл web/builder.html.

Запуск вручную: python bundle_web.py (или вызывается автоматически из builder_server.py).
"""
from __future__ import annotations

from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent / "web"
SRC_DIR = WEB_DIR / "src"
OUT_FILE = WEB_DIR / "builder.html"


def script_files() -> dict[str, Path]:
    """Имя -> путь всех JS-файлов страницы, в порядке их выполнения."""
    return {path.name: path for path in sorted(SRC_DIR.glob("*.js"))}


def _styles() -> str:
    """Общие стили, затем мобильные: порядок важен, поздние правила сильнее."""
    return "\n".join((SRC_DIR / name).read_text(encoding="utf-8")
                     for name in ("styles.css", "mobile.css"))


def debug_page() -> str:
    """Страница для отладчика: каждый файл JS подключён отдельным <script src>.

    В склеенном builder.html отладчик не знает, из какого файла взята строка,
    и точки останова в web/src не срабатывают. Здесь браузер получает те же
    файлы под их настоящими именами, и VS Code сопоставляет их с вашими.
    """
    html = (SRC_DIR / "index.html").read_text(encoding="utf-8")
    css = _styles()
    tags = "\n".join(f'<script src="/src/{name}"></script>' for name in script_files())
    # Общий <script> из шаблона закрываем, вставляем свои и открываем пустой.
    return (html.replace("<!-- INLINE_CSS -->", css)
                .replace("<!-- INLINE_JS -->", f"</script>\n{tags}\n<script>"))


def bundle() -> Path:
    """Собрать index.html + стили + все *.js из web/src по порядку номеров в один файл."""
    html = (SRC_DIR / "index.html").read_text(encoding="utf-8")
    css = _styles()

    # Файлы пронумерованы (00_, 01_, ...), поэтому sorted() гарантирует строгий порядок
    # их выполнения в браузере. Метки «// --- имя ---» помогают при отладке в DevTools.
    js_parts = [
        f"// --- {path.name} ---\n" + path.read_text(encoding="utf-8")
        for path in sorted(SRC_DIR.glob("*.js"))
    ]
    js = "\n\n".join(js_parts)

    bundled = html.replace("<!-- INLINE_CSS -->", css).replace("<!-- INLINE_JS -->", js)
    OUT_FILE.write_text(bundled, encoding="utf-8")
    return OUT_FILE


if __name__ == "__main__":
    out = bundle()
    print(f"Собран: {out} ({out.stat().st_size} байт)")