-- =====================================================================
-- Учебная мини-ERP: 6 таблиц + 5 представлений (остатки, читаемые остатки, журнал, строки, оплаты)
-- Основной диалект: SQLite. Для Oracle нужны замены (проверяются позже,
-- после запуска облака): TEXT -> VARCHAR2, REAL -> NUMBER,
-- doc_date TEXT -> DATE (литералы дат через DATE '2026-11-01').
-- =====================================================================

CREATE TABLE warehouses (
    id   INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE partners (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    partner_type TEXT NOT NULL CHECK (partner_type IN ('SUPPLIER', 'CUSTOMER')),
    idno         TEXT NOT NULL UNIQUE   -- IDNO однозначно определяет предприятие
);

CREATE TABLE items (
    id       INTEGER PRIMARY KEY,
    sku      TEXT NOT NULL UNIQUE,
    name     TEXT NOT NULL,
    category TEXT NOT NULL,
    brand    TEXT NOT NULL,
    unit     TEXT NOT NULL,
    -- значения без пробелов по краям (иначе 'молоко' и 'молоко ' были бы
    -- двумя разными категориями). LOWER() с кириллицей доопределяется в database.py.
    CHECK (name = TRIM(name) AND category = TRIM(category)
           AND brand = TRIM(brand) AND unit = TRIM(unit))
);

CREATE TABLE docs (
    id           INTEGER PRIMARY KEY,
    doc_no       TEXT NOT NULL UNIQUE,
    doc_type     TEXT NOT NULL CHECK (doc_type IN ('IN', 'OUT')),
    doc_date     TEXT NOT NULL,   -- формат ГГГГ-ММ-ДД
    warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
    partner_id   INTEGER NOT NULL REFERENCES partners(id)
);

CREATE TABLE doc_lines (
    id      INTEGER PRIMARY KEY,
    doc_id  INTEGER NOT NULL REFERENCES docs(id),
    item_id INTEGER NOT NULL REFERENCES items(id),
    qty     REAL NOT NULL CHECK (qty > 0),
    price   REAL NOT NULL CHECK (price >= 0)
);

-- Оплаты по документам. Одна накладная может оплачиваться частями: у неё
-- несколько строк товаров И несколько оплат, две независимые ветки от
-- docs (настоящий Fan Trap). Направление определяет тип документа: по
-- приходу (IN) мы платим поставщику, по расходу (OUT) платит покупатель.
CREATE TABLE payments (
    id       INTEGER PRIMARY KEY,
    doc_id   INTEGER NOT NULL REFERENCES docs(id),
    pay_date TEXT NOT NULL,   -- формат ГГГГ-ММ-ДД
    amount   REAL NOT NULL CHECK (amount > 0)
);

-- Остаток = приход минус расход. Нулевые остатки НЕ скрываются:
-- распроданный товар должен быть виден в вопросе «остаток меньше N».
CREATE VIEW v_stock_balance AS
SELECT
    d.warehouse_id,
    l.item_id,
    SUM(CASE WHEN d.doc_type = 'IN' THEN l.qty ELSE -l.qty END) AS balance_qty
FROM doc_lines l
JOIN docs d ON d.id = l.doc_id
GROUP BY d.warehouse_id, l.item_id;

-- Читаемые остатки: v_stock_balance с названиями вместо номеров.
-- Только для чтения и проверки. Одна строка = одна строка остатка,
-- поэтому суммы по нему безопасны. Компилятор запросов использует
-- v_stock_balance (с номерами), а не это представление.
CREATE VIEW v_stock AS
SELECT
    w.name          AS warehouse_name,
    i.sku,
    i.name          AS item_name,
    i.category,
    i.brand,
    i.unit,
    b.balance_qty
FROM v_stock_balance b
JOIN warehouses w ON w.id = b.warehouse_id
JOIN items      i ON i.id = b.item_id;

-- Читаемый журнал: одна строка на документ, названия вместо номеров.
-- Только для чтения и проверки. Сумму документа (total_amount) нельзя
-- соединять со строками документов и складывать: она умножится на число
-- строк (скрытый Fan Trap). Компилятор запросов эти два представления не
-- использует, он работает на базовых таблицах и v_stock_balance.
CREATE VIEW v_docs AS
SELECT
    d.id                                AS doc_id,
    d.doc_no,
    d.doc_type,
    d.doc_date,
    w.name                              AS warehouse_name,
    p.name                              AS partner_name,
    COUNT(l.id)                         AS line_count,
    COALESCE(SUM(l.qty * l.price), 0)   AS total_amount
FROM docs d
JOIN warehouses w ON w.id = d.warehouse_id
JOIN partners   p ON p.id = d.partner_id
LEFT JOIN doc_lines l ON l.doc_id = d.id
GROUP BY d.id, d.doc_no, d.doc_type, d.doc_date, w.name, p.name;

-- Читаемый вид строк: одна строка на строку накладной, все названия
-- подставлены. Одна строка = одна строка документа, поэтому суммы по
-- этому представлению безопасны.
CREATE VIEW v_doc_lines AS
SELECT
    l.id                AS line_id,
    d.id                AS doc_id,
    d.doc_no,
    d.doc_type,
    d.doc_date,
    w.name              AS warehouse_name,
    p.name              AS partner_name,
    i.sku,
    i.name              AS item_name,
    i.category,
    i.brand,
    i.unit,
    l.qty,
    l.price,
    l.qty * l.price     AS line_amount
FROM doc_lines l
JOIN docs       d ON d.id = l.doc_id
JOIN warehouses w ON w.id = d.warehouse_id
JOIN partners   p ON p.id = d.partner_id
JOIN items      i ON i.id = l.item_id;

-- Читаемые оплаты: одна строка на оплату, сразу видно, ЗА ЧТО она: номер и
-- дата документа, склад, контрагент, направление. Только для чтения и
-- проверки. Одна строка = одна оплата, поэтому суммы по этому
-- представлению безопасны. Сумму документа сюда нарочно не добавляем:
-- она повторялась бы в каждой оплате и перемножалась бы при суммировании.
-- Компилятор запросов это представление не использует.
CREATE VIEW v_payments AS
SELECT
    pay.id              AS payment_id,
    pay.pay_date,
    pay.amount,
    d.id                AS doc_id,
    d.doc_no,
    d.doc_type,
    d.doc_date,
    w.name              AS warehouse_name,
    p.name              AS partner_name,
    CASE d.doc_type
        WHEN 'IN' THEN 'мы платим поставщику'
        ELSE           'нам платит покупатель'
    END                 AS direction
FROM payments   pay
JOIN docs       d ON d.id = pay.doc_id
JOIN warehouses w ON w.id = d.warehouse_id
JOIN partners   p ON p.id = d.partner_id;

-- ---------------------------------------------------------------------
-- Тестовые данные
-- ---------------------------------------------------------------------

INSERT INTO warehouses (id, code, name) VALUES
    (1, 'WH-CTR', 'Кишинёв-Центр'),
    (2, 'WH-BUY', 'Буюканы'),
    (3, 'WH-BLT', 'Бельцы');

INSERT INTO partners (id, name, partner_type, idno) VALUES
    (1, 'JLC',          'SUPPLIER', '1002600001111'),
    (2, 'Alba',         'SUPPLIER', '1002600002222'),
    (3, 'OM',           'SUPPLIER', '1002600003333'),
    (4, 'Floris',       'SUPPLIER', '1002600004444'),
    (5, 'Сеть Linella', 'CUSTOMER', '1005600005555');

INSERT INTO items (id, sku, name, category, brand, unit) VALUES
    (1, 'ML-JLC-25', 'Молоко 2,5% JLC 1 л',             'молоко',  'JLC',    'шт'),
    (2, 'ML-JLC-32', 'Молоко 3,2% JLC 1 л',             'молоко',  'JLC',    'шт'),
    (3, 'KF-JLC-10', 'Кефир 1% JLC 900 г',              'кефир',   'JLC',    'шт'),
    (4, 'SM-ALB-20', 'Сметана 20% Alba 400 г',          'сметана', 'Alba',   'шт'),
    (5, 'WD-OM-15',  'Вода негазированная OM 1,5 л',    'вода',    'OM',     'шт'),
    (6, 'MS-FLR-10', 'Масло подсолнечное Floris 1 л',   'масло',   'Floris', 'шт'),
    (7, 'TV-JLC-VN', 'Творог ванильный JLC 200 г',      'творог',  'JLC',    'шт');

-- Ноябрь/декабрь 2026. Особые документы для тестов:
--   IN-007  (30 ноя): товар бренда JLC от поставщика OM (бренд != поставщик)
--                     и одновременно последний день месяца (граница);
--   OUT-005 (1 дек):  первый день следующего месяца (граница);
--   OUT-006 (9 дек):  расход, после которого остаток творога = 0.
INSERT INTO docs (id, doc_no, doc_type, doc_date, warehouse_id, partner_id) VALUES
    (1,  'IN-001',  'IN',  '2026-11-03', 1, 1),
    (2,  'IN-002',  'IN',  '2026-11-10', 2, 1),
    (3,  'IN-003',  'IN',  '2026-11-12', 3, 2),
    (4,  'IN-004',  'IN',  '2026-11-13', 1, 3),
    (5,  'IN-005',  'IN',  '2026-11-22', 3, 4),
    (6,  'OUT-001', 'OUT', '2026-11-15', 1, 5),
    (7,  'OUT-002', 'OUT', '2026-11-25', 2, 5),
    (8,  'IN-006',  'IN',  '2026-12-02', 3, 1),
    (9,  'OUT-003', 'OUT', '2026-12-05', 2, 5),
    (10, 'OUT-004', 'OUT', '2026-12-08', 3, 5),
    (11, 'IN-007',  'IN',  '2026-11-30', 1, 3),
    (12, 'OUT-005', 'OUT', '2026-12-01', 1, 5),
    (13, 'OUT-006', 'OUT', '2026-12-09', 2, 5);

INSERT INTO doc_lines (id, doc_id, item_id, qty, price) VALUES
    -- IN-001 (Кишинёв, JLC)
    (1,  1, 1, 100, 18.50),
    (2,  1, 2,  60, 20.00),
    (3,  1, 3,  40, 16.00),
    -- IN-002 (Буюканы, JLC)
    (4,  2, 1,  50, 18.50),
    (5,  2, 7,  30, 14.00),
    -- IN-003 (Бельцы, Alba)
    (6,  3, 4,  45, 24.00),
    -- IN-004 (Кишинёв, OM)
    (7,  4, 5, 120,  8.00),
    -- IN-005 (Бельцы, Floris)
    (8,  5, 6,  35, 36.00),
    -- OUT-001 (Кишинёв, Linella)
    (9,  6, 1,  40, 22.00),
    (10, 6, 2,  45, 24.00),
    (11, 6, 5,  80, 11.00),
    -- OUT-002 (Буюканы, Linella)
    (12, 7, 1,  20, 22.00),
    (13, 7, 7,  18, 17.50),
    -- IN-006 (Бельцы, JLC)
    (14, 8, 1,  25, 19.00),
    -- OUT-003 (Буюканы, Linella)
    (15, 9, 1,  15, 22.50),
    -- OUT-004 (Бельцы, Linella)
    (16, 10, 4, 30, 28.00),
    (17, 10, 6, 10, 42.00),
    -- IN-007 (Кишинёв, OM привёз молоко 3,2% бренда JLC)
    (18, 11, 2, 30, 19.50),
    -- OUT-005 (Кишинёв, Linella)
    (19, 12, 3, 10, 18.00),
    -- OUT-006 (Буюканы, Linella): творог уходит в ноль
    (20, 13, 7, 12, 17.50);

INSERT INTO payments (id, doc_id, pay_date, amount) VALUES
    -- IN-001 (на сумму 3690, 3 товара) оплачена двумя частями:
    (1, 1, '2026-11-03', 2000.00),
    (2, 1, '2026-11-10', 1690.00),
    -- IN-002 (на сумму 1345, JLC):
    (3, 2, '2026-11-11', 1345.00),
    -- IN-003 (на сумму 1080, Alba) оплачена двумя частями:
    (4, 3, '2026-11-12',  500.00),
    (5, 3, '2026-11-20',  580.00),
    -- OUT-001 (на сумму 2840, Linella, 3 товара) оплачена двумя частями (не полностью):
    (6, 6, '2026-11-16', 1500.00),
    (7, 6, '2026-11-25', 1000.00);
