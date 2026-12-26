# Конструктор SQL-запросов для учебной мини-ERP

Визуальный конструктор SQL-запросов (только чтение) на чистом Python 3.10+ и ванильном JS/HTML/CSS без внешних зависимостей.

Пользователь выбирает колонки, итоги, условные суммы и формулы, а система сразу показывает живую таблицу, сгенерированный параметризованный SQL, дерево реляционной алгебры (до и после переноса фильтров) и пояснение плана соединений.

**Ключевой продуктовый сценарий — сквозная работа ПК ↔ телефон без серверной БД (`15_draft_storage.js`):**
ради этого сценария и создавался мобильный фронтенд. Пользователь может собрать и отладить сложный отчёт на компьютере, в один клик скопировать сжатую ссылку (**`↗ Ссылка`**) и сразу открыть его на смартфоне (или продолжить начатую работу на том же устройстве благодаря автосохранению черновика в браузере).

## Быстрый старт

~~~bash
python builder_server.py
~~~

Откроется `http://127.0.0.1:8765` в браузере (база создаётся в памяти из `data/schema_seed.sql` в режиме `PRAGMA query_only = ON`).

Дополнительные флаги и параметры запуска:
* `--lan` — открыть сервер локальной сети, чтобы зайти с телефона (пароля нет, только дома);
* `--debug` — отдавать JS-модули `web/src/*.js` по отдельности (удобно для точек останова в браузере и VS Code);
* `--no-browser` — не открывать вкладку браузера автоматически (удобно при запуске под отладчиком или в облаке);
* переменная окружения `PORT` (по умолчанию `8765`) — подхватывается автоматически для облачного деплоя (например, на Render вместе с `requirements.txt`).

### Проверка тестами

~~~bash
python check_join_planner.py    # планировщик соединений (SAFE / FAN_TRAP / FOREIGN_MEASURE / UNRELATED)
python check_query_compiler.py  # контрольные задачи, отказы, формулы, склейка веток
python check_sql_text.py        # кавычки и «?» в тексте пользователя
python check_server.py          # HTTP-сервер, спекулятивные соединения браузера и остановка по Ctrl+C
~~~

## Как устроен запрос

~~~text
Браузер (HTTP / JSON)
        │
        ▼
builder_server.py (BuilderServer / BuilderRequestHandler — только HTTP и запуск)
        │
        ▼
builder_dispatcher.py (BuilderDispatcher — диспетчер конструктора без привязки к сети)
        │
        ├──▶ query_spec.py + expression_parser.py (QuerySpec, AST-разбор формул)
        │
        ├──▶ join_planner.py (LinkMap — граф «деталь -> хозяин», поиск Fan Trap)
        │
        ├──▶ query_compiler.py (QueryCompiler, CompiledField — выбор 1 из 4 форм SQL)
        │          │
        │          ▼
        │    relational_algebra.py (AlgebraNode — оптимизация дерева -> SQL)
        │
        ▼
database.py (LockedDatabase — потокобезопасный SQLite :memory:, только чтение)
~~~

В зависимости от состава столбцов `QueryCompiler` выбирает одну из четырёх форм SQL:
1. **Список строк** (`SELECT [DISTINCT] ...`) — если итогов нет.
2. **Плоская группировка** (`SELECT ... GROUP BY`) — показатели из одной таблицы, без повторов.
3. **Один чистый CTE (`WITH base AS (...) SELECT ... FROM base`)** — когда в одной таблице показатель используется в нескольких формулах.
4. **Склейка независимых ветвей (`WITH b0, b1 ... UNION ... LEFT JOIN`)** — при Fan Trap (например, `doc_lines` + `payments` по общему контрагенту), с сохранением групп без пары и корректным сравнением `NULL`-ключей.

## Карта файлов

### Python (от сети до базы)
| Файл | Ключевые классы / функции | Назначение |
|---|---|---|
| `builder_server.py` | `BuilderServer`, `BuilderRequestHandler` | Многопоточный HTTP-сервер, маршруты, автосборка страницы |
| `builder_dispatcher.py` | `BuilderDispatcher` | Прикладной фасад конструктора без привязки к HTTP |
| `database.py` | `LockedDatabase`, `QueryResult`, `open_database` | SQLite в памяти, кириллица `LOWER()`, замок потоков, `query_only` |
| `schema_catalog.py` | `Catalog`, `Table`, `Column` | Чтение таблиц, колонок и внешних ключей напрямую из БД |
| `erp_labels.py` | `TABLE_LABELS`, `VIEW_LINKS`, `COLUMN_LABELS` | Русские подписи и связи представлений (для которых в SQLite нет FK) |
| `query_spec.py` | `QuerySpec`, `FieldSpec`, `FilterSpec`, `ComputedSpec` | Разбор JSON (`from_dict`) и проверка правил (`validate`) |
| `expression_parser.py` | `_Translator`, `Arity`, `parse_expression` | Безопасный AST-разбор формул по белому списку |
| `sql_text.py` | `quote_literal`, `quote_identifier`, `inline_params` | Кавычки и подстановка параметров «?» для показа человеку |
| `join_planner.py` | `LinkMap`, `TableLink`, `JoinPlan`, `Verdict` | Планировщик соединений по графу `N:1` и защита от Fan Trap |
| `query_compiler.py` | `QueryCompiler`, `CompiledField`, `MeasureBranch` | Компиляция `QuerySpec` в дерево и параметризованный SQL |
| `relational_algebra.py` | `AlgebraNode` (`Scan`, `Filter`, `Join`, `Aggregate`, `Having`, `Project`, `SortLimit`, `Combine`) | Полиморфное дерево реляционной алгебры, перенос фильтров, печать SQL |
| `bundle_web.py` | `bundle()`, `debug_page()`, `script_files()` | Сборка единого `web/builder.html` из `web/src/*` и режим `--debug` |
| `requirements.txt` | — | Заглушка без внешних зависимостей для сборочного шага облачного хостинга |

### Интерфейс (`web/src/`)
Модули склеиваются по порядку номеров при сборке `web/builder.html`:
`01_query_state.js` → `02_table_palette.js` → `03_select_columns.js` → `04_expression_editor.js` → `05_conditional_sum.js` → `06_column_cards.js` → `07_filters.js` → `08_query_sentence.js` → `09_schema_map.js` → `10_run_and_results.js` → `11_example_queries.js` → `12_palette_toggle.js` → `13_mobile_layout.js` → `14_preset_sheet.js` → `15_draft_storage.js`.

* **Автосохранение и перенос запроса ПК ↔ телефон (`15_draft_storage.js`)**:
  * последний собранный запрос автоматически сохраняется в `localStorage` браузера — работа не теряется при обновлении страницы или перезапуске облачного контейнера (сброс кнопкой `Очистить`);
  * кнопка **`↗ Ссылка`** (рядом с `↓ CSV`) сжимает запрос через встроенный `deflate-raw` в компактный URL `#q=z1...` без записи на сервер (на ПК копирует в буфер обмена, на телефоне открывает системное меню «Поделиться»);
  * при открытии такой ссылки запрос загружается, сразу сохраняется в `localStorage` этого устройства, а хвост `#q=...` очищается — адресная строка браузера всегда остаётся чистой.
* **Телефон (`mobile.css`, `13_mobile_layout.js`, `14_preset_sheet.js`)**:
  * *Портрет*: верхние ~46% занимает живая выборка с `Строк / Время / ↗ Ссылка / ↓ CSV`, под ней «Поля» или «Запрос» (при открытии клавиатуры предпросмотр временно скрывается); «Примеры» и «Памятка» выезжают снизу; на вкладке «Результат» SVG-карта по умолчанию свёрнута.
  * *Альбом*: рабочая панель и выборка располагаются 50/50, навигация и кнопки действий собраны в общую нижнюю полосу, а в «Результате» вкладки, статистика и кнопки (`↗ Ссылка`, `↓ CSV`, `Карта`) объединены в одну верхнюю шеренгу над таблицей и картой.

### Данные и документация
- `data/schema_seed.sql`, `data/reference_queries.sql`, `data/questions.txt`, `data/expected.json` — учебная схема, эталонные SQL и контрольный набор.
- `docs/ОБ_ПРОЕКТЕ.txt`, `docs/МОДЕЛЬ_УЧЁТА.txt`, `docs/FAN_TRAP.txt` — описание архитектуры, модели учёта и разбора Fan Trap.
- `docs/scenarios.html` — интерактивные сквозные сценарии для проверки конструктора в браузере.