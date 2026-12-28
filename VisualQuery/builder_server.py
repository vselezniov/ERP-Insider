"""
ВЕБ-СЕРВЕР И ЗАПУСК КОНСТРУКТОРА ЗАПРОСОВ

АНАЛОГИЯ «ПРИЁМНАЯ И КУХНЯ»
  Этот файл — только «приёмная» на порту 8765. Он ничего не знает про SQL,
  базу данных и деревья алгебры — всю «готовку» делает BuilderDispatcher (builder_dispatcher.py).

КАК РАБОТАЕТ ОДИН ЗАПРОС ОТ БРАУЗЕРА (ЧТО ПРОИСХОДИТ ПОД КАПОТОМ PYTHON)
  1. BuilderServer (наследник ThreadingHTTPServer) слушает адрес 127.0.0.1:8765.
  2. Когда браузер стучится по сети, сервер открывает под него ОТДЕЛЬНЫЙ поток
     и сам создаёт новый объект BuilderRequestHandler (живёт ровно один запрос).
  3. Внутри стандартной библиотеки Python обработчик читает шапку HTTP
     (например, «POST /api/run HTTP/1.1») и сам вызывает наш do_GET() или do_POST().
  4. Наш обработчик берёт заказ, передаёт его в self.server.dispatcher, получает
     словарь с результатом и отправляет байты JSON обратно в сокет (self.wfile).

Запуск: python builder_server.py (браузер откроется сам).
Точки останова:
  * main()                         — чтобы увидеть старт сервера и сборку страницы;
  * BuilderRequestHandler.do_POST  — чтобы поймать живой щелчок из браузера.
"""
from __future__ import annotations

import json
import sys
import threading
import time
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import bundle_web
from builder_dispatcher import BuilderDispatcher

# Хостинг сообщает свой порт через переменную окружения PORT; дома это 8765.
PORT = int(os.environ.get("PORT", 8765))
# Браузер (особенно Chrome) заранее открывает 2-3 «запасных» пустых TCP-соединения,
# чтобы следующий клик сработал быстрее. Таймаут через 10 с освобождает занятые ими потоки.
CLIENT_TIMEOUT = 10
MAX_BODY_BYTES = 1_000_000


# ================================================================ точка входа
def main() -> int:
    started = time.perf_counter()   # точные часы для замера времени старта
    _use_utf8_console()

    page_path = _fresh_page()
    if not page_path.exists():
        print(f"Нет файла страницы: {page_path}")
        return 1

    # Поднимаем «кухню» (база в памяти + схема + связи) ДО открытия сетевого порта.
    dispatcher = BuilderDispatcher.open_default()

    # По умолчанию слушаем только 127.0.0.1: сервер виден лишь с этого компьютера.
    # Флаг --lan открывает его всей локальной сети (чтобы зайти с телефона).
    # Пароля нет, поэтому включайте только в домашней сети.
    host = "0.0.0.0" if "--lan" in sys.argv else "127.0.0.1"
    try:
        server = BuilderServer((host, PORT), dispatcher, page_path)
    except OSError as problem:
        dispatcher.close()
        print(f"Порт {PORT} занят ({problem}).")
        print("Остановите старый процесс python builder_server.py "
              "(на Windows: taskkill /F /IM python.exe) и запустите снова.")
        return 1

    _serve_until_ctrl_c(server, started)
    return 0


# ================================================================ HTTP-сервер
class BuilderServer(ThreadingHTTPServer):
    """Многопоточный HTTP-сервер, хранящий ссылки на пульт конструктора и страницу.

    Почему ThreadingHTTPServer, а не обычный HTTPServer:
      однопоточный сервер завис бы на первом же пустом «запасном» сокете Chrome
      и перестал бы отвечать остальным (это проверяет автотест check_server.py).

    Почему передаём сюда dispatcher и page_path:
      обработчики запросов создаются сервером автоматически и видят его через
      атрибут self.server — так нам не нужны глобальные переменные или замыкания.
    """

    # Обычные потоки не дают Python завершиться, пока клиент не отключится.
    # daemon_threads = True позволяет Ctrl+C погасить сервер мгновенно.
    daemon_threads = True

    def __init__(self, address: tuple[str, int], dispatcher: BuilderDispatcher, page_path: Path) -> None:
        self.dispatcher = dispatcher
        self.page_path = page_path
        # python builder_server.py --debug: JS отдаётся отдельными файлами.
        self.debug = "--debug" in sys.argv
        # Передаём именно КЛАСС BuilderRequestHandler, а не объект: сервер будет
        # создавать по свежему экземпляру обработчика на каждый входящий HTTP-запрос.
        super().__init__(address, BuilderRequestHandler)


# ================================================================ обработчик одного запроса
class BuilderRequestHandler(BaseHTTPRequestHandler):
    """Живёт ровно один HTTP-запрос: разбирает адрес, зовёт dispatcher, отдаёт ответ."""

    timeout = CLIENT_TIMEOUT        # сколько секунд ждать от клиента хотя бы один байт
    server: BuilderServer           # подсказка для IDE: self.server — именно наш BuilderServer

    def do_GET(self) -> None:
        """GET = «дай мне страницу, схему или подсказку» (без тела запроса)."""
        # self.path может выглядеть как "/api/values?table=items&column=name".
        # urlparse аккуратно отрезает путь ("/api/values") от параметров после «?».
        url = urlparse(self.path)

        if url.path == "/":
            if self.server.debug:
                self._send(bundle_web.debug_page().encode("utf-8"), "text/html")
            else:
                self._send(self.server.page_path.read_bytes(), "text/html")
            return

        if self.server.debug and url.path.startswith("/src/"):
            # Отдаём только файлы из списка: чужой путь на диске так не запросить.
            script = bundle_web.script_files().get(url.path.removeprefix("/src/"))
            if script:
                self._send(script.read_bytes(), "text/javascript")
                return

        if url.path == "/favicon.ico":
            # Браузер просит иконку вкладки сам. Отвечаем 204 («пусто, но всё ок»),
            # чтобы не засорять консоль браузера ошибками 404.
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return

        routes = {
            "/api/meta": self._get_meta,
            "/api/values": self._get_values,
        }
        # parse_qs разбирает "table=items&column=name" в словарь списков: {"table": ["items"]}.
        self._dispatch(routes, url.path, parse_qs(url.query))

    def do_POST(self) -> None:
        """POST = «вот JSON с моими данными, обработай и верни результат»."""
        # Чтение JSON выделено отдельно: если клиент прислал мусор вместо JSON,
        # это ошибка входного текста, а не поломка сервера (500).
        try:
            data = self._read_json()
        except ValueError as problem:  # UnicodeDecodeError в Python — тоже подкласс ValueError
            self._send_json({"ok": False, "error": f"Запрос не удалось прочитать: {problem}"})
            return

        routes = {
            "/api/run": self._post_run,
            "/api/check_expr": self._post_check_expr,
            "/api/raw_sql": self._post_raw_sql,
        }
        self._dispatch(routes, urlparse(self.path).path, data)

    def _dispatch(self, routes: dict, path: str, argument) -> None:
        """Найти метод по адресу и безопасно вернуть его ответ в JSON."""
        action = routes.get(path)
        if action is None:
            self._send_json({"error": "не найдено"}, HTTPStatus.NOT_FOUND)
            return
        try:
            payload = action(argument)
            self._send_json(payload)
        except Exception as problem:  # noqa: BLE001
            # Ожидаемые отказы конструктора BuilderDispatcher уже вернул как {"ok": False}.
            # Сюда попадают только непредвиденные баги программы — печатаем стек в консоль.
            traceback.print_exc()
            self._send_json(
                {"ok": False, "error": f"{type(problem).__name__}: {problem}"},
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    # ------------------------------------------------------------ маршруты к «кухне»
    def _get_meta(self, _query: dict) -> dict:
        return self.server.dispatcher.describe_schema()

    def _get_values(self, query: dict) -> list:
        # В URL параметр может встречаться несколько раз (?a=1&a=2), поэтому parse_qs
        # всегда даёт список — берём первый элемент [0] (или "" по умолчанию).
        table = query.get("table", [""])[0]
        column = query.get("column", [""])[0]
        return self.server.dispatcher.suggest_values(table, column)

    def _post_run(self, data: dict) -> dict:
        return self.server.dispatcher.execute_spec(data)

    def _post_check_expr(self, data: dict) -> dict:
        expression = str(data.get("expression") or "")
        table = str(data.get("table") or "")
        return self.server.dispatcher.check_expression(expression, table)

    def _post_raw_sql(self, data: dict) -> dict:
        return self.server.dispatcher.execute_raw_sql(data.get("sql", ""))

    # ------------------------------------------------------------ низкоуровневый транспорт HTTP
    def _read_json(self) -> dict:
        # Важная тонкость HTTP: нельзя просто вызвать self.rfile.read() без размера!
        # Сокет остаётся открытым до конца ответа: read() без числа байт зависнет навсегда,
        # ожидая, что браузер закроет соединение. Поэтому читаем ровно Content-Length байт.
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= MAX_BODY_BYTES:
            raise ValueError("пустое или слишком большое тело запроса")

        raw_bytes = self.rfile.read(size)
        decoded = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("ожидался JSON-объект")
        return decoded

    def _send_json(self, payload, code: HTTPStatus = HTTPStatus.OK) -> None:
        # ensure_ascii=False оставляет кириллицу читаемой (не превращает её в \u0430...),
        # а в байты переводим явно в UTF-8.
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(body, "application/json", code)

    def _send(self, body: bytes, mime: str, code: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(code)
        self.send_header("Content-Type", f"{mime}; charset=utf-8")
        # Запрещаем кэш, чтобы после правки web/src/*.js браузер всегда видел свежую версию.
        self.send_header("Cache-Control", "no-store")
        # Без keep-alive: сразу закрываем соединение после ответа, освобождая поток сервера.
        self.send_header("Connection", "close")
        # Точная длина ответа в байтах, чтобы браузер знал, когда чтение закончено.
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args) -> None:
        """Вывод каждого HTTP-запроса в консоль сервера (полезно видеть активность страницы)."""
        print("[http]", fmt % args)


# ================================================================ жизненный цикл запуска
def _serve_until_ctrl_c(server: BuilderServer, started: float) -> None:
    url = f"http://127.0.0.1:{server.server_address[1]}"
    if "--lan" in sys.argv:
        print(f"С телефона (та же Wi-Fi сеть): http://<IP этого компьютера>:{PORT}  "
              "(IP покажет ipconfig)")
    print(f"Конструктор запросов: {url}  (Ctrl+C - остановить)  "
          f"[старт за {time.perf_counter() - started:.2f} с]")

    # Открываем вкладку через 0.5 с: сервер как раз успеет войти в serve_forever()
    # и начать принимать соединения. daemon=True не тормозит выход при быстром Ctrl+C.
    if "--no-browser" not in sys.argv:
        timer = threading.Timer(0.5, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()

    try:
        # poll_interval=0.2 заставляет цикл регулярно просыпаться и проверять Ctrl+C
        # (на Windows без короткого интервала остановка может подвисать).
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\nОстановлено.", flush=True)
    finally:
        # Освобождаем TCP-порт 8765 и закрываем базу в памяти при любом завершении.
        server.server_close()
        server.dispatcher.close()


def _fresh_page() -> Path:
    """Автосборка web/builder.html: если вы правили файлы в web/src/, не нужно
    каждый раз запускать bundle_web.py вручную — сервер сравнит время изменения
    исходников и пересоберёт страницу сам перед стартом.
    """
    page = bundle_web.OUT_FILE
    if not bundle_web.SRC_DIR.is_dir():
        return page
    sources = bundle_web.SRC_DIR.glob("*")
    if not page.exists() or any(s.stat().st_mtime > page.stat().st_mtime for s in sources):
        page = bundle_web.bundle()
        print(f"Собрано: {page}")
    else:
        print(f"Страница актуальна: {page}")
    return page


def _use_utf8_console() -> None:
    # На Windows с нерусской локалью консоль при перенаправлении вывода в файл
    # использует кодировку cp1252 и падает на русской букве, поэтому принудительно ставим UTF-8.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    sys.exit(main())