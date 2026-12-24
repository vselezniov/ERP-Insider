-- =====================================================================
-- Эталонные SQL-запросы (задачи 1–11 из data/questions.txt; 10 — отказ).
-- В VS Code можно выделить любой запрос мышкой и нажать Run в плагине.
-- =====================================================================

-- [1] Остатки всех товаров по складам
-- Читает готовые остатки (приход минус расход по каждой паре «склад + товар»)
-- и подставляет названия склада и товара.
SELECT w.name, i.name, b.balance_qty
FROM v_stock_balance b
JOIN warehouses w ON w.id = b.warehouse_id
JOIN items i ON i.id = b.item_id;

-- [2] Остатки молока JLC на складе Кишинёв-Центр
-- То же, что в [1], но оставляет только склад Кишинёв-Центр и только
-- молоко бренда JLC.
SELECT i.name, b.balance_qty
FROM v_stock_balance b
JOIN warehouses w ON w.id = b.warehouse_id
JOIN items i ON i.id = b.item_id
WHERE w.name = 'Кишинёв-Центр' AND i.category = 'молоко' AND i.brand = 'JLC';

-- [3] Приход товаров от поставщика JLC за ноябрь
-- Берёт строки накладных, оставляет приходы (IN) от поставщика JLC за ноябрь
-- и складывает количество по каждому товару.
SELECT i.name, SUM(l.qty)
FROM doc_lines l
JOIN docs d ON d.id = l.doc_id
JOIN items i ON i.id = l.item_id
JOIN partners p ON p.id = d.partner_id
WHERE d.doc_type = 'IN'
  AND p.name = 'JLC'
  AND d.doc_date >= '2026-11-01' AND d.doc_date < '2026-12-01'
GROUP BY i.id, i.name;

-- [4] Расход по складу Буюканы за декабрь
-- Берёт строки накладных, оставляет расходы (OUT) со склада Буюканы за декабрь
-- и складывает количество по каждому товару.
SELECT i.name, SUM(l.qty)
FROM doc_lines l
JOIN docs d ON d.id = l.doc_id
JOIN items i ON i.id = l.item_id
JOIN warehouses w ON w.id = d.warehouse_id
WHERE d.doc_type = 'OUT'
  AND w.name = 'Буюканы'
  AND d.doc_date >= '2026-12-01' AND d.doc_date < '2027-01-01'
GROUP BY i.id, i.name;

-- [5] Сумма прихода по каждому поставщику
-- Берёт строки приходных накладных, считает деньги (количество × цена) и
-- складывает по каждому поставщику, независимо от товара и склада.
SELECT p.name, SUM(l.qty * l.price)
FROM doc_lines l
JOIN docs d ON d.id = l.doc_id
JOIN partners p ON p.id = d.partner_id
WHERE d.doc_type = 'IN'
GROUP BY p.id, p.name;

-- [6] Топ 3 товара по расходу за ноябрь
-- Считает расход каждого товара за ноябрь, сортирует по убыванию (при равенстве
-- по названию) и оставляет три первых.
SELECT i.name, SUM(l.qty) AS total
FROM doc_lines l
JOIN docs d ON d.id = l.doc_id
JOIN items i ON i.id = l.item_id
WHERE d.doc_type = 'OUT'
  AND d.doc_date >= '2026-11-01' AND d.doc_date < '2026-12-01'
GROUP BY i.id, i.name
ORDER BY total DESC, i.name
LIMIT 3;

-- [7] Товары с остатком меньше 20
-- Складывает остатки каждого товара по всем складам и оставляет те, где итог
-- меньше 20 (нулевые тоже). Товары без единого движения сюда не попадают.
SELECT i.name, SUM(b.balance_qty)
FROM v_stock_balance b
JOIN items i ON i.id = b.item_id
GROUP BY i.id, i.name
HAVING SUM(b.balance_qty) < 20;

-- [8] Остатки на складе Бельцы по категориям
-- Берёт остатки склада Бельцы и складывает их по категориям товаров.
SELECT i.category, SUM(b.balance_qty)
FROM v_stock_balance b
JOIN warehouses w ON w.id = b.warehouse_id
JOIN items i ON i.id = b.item_id
WHERE w.name = 'Бельцы'
GROUP BY i.category;

-- [9] Сумма прихода и текущий остаток по товарам (безопасный разнос Fan Trap)
-- Считает по каждому товару отдельно сумму прихода и отдельно текущий остаток
-- (два независимых подсчёта), потом склеивает их по товару. Так суммы не
-- умножаются друг на друга (Fan Trap).
SELECT i.name, a.in_sum, s.bal
FROM items i
JOIN (
    SELECT l.item_id, SUM(l.qty * l.price) AS in_sum
    FROM doc_lines l
    JOIN docs d ON d.id = l.doc_id
    WHERE d.doc_type = 'IN'
    GROUP BY l.item_id
) a ON a.item_id = i.id
JOIN (
    SELECT item_id, SUM(balance_qty) AS bal
    FROM v_stock_balance
    GROUP BY item_id
) s ON s.item_id = i.id;

-- (Вопрос 10 - отказ: SQL не генерируется, поэтому в этом файле его нет.)

-- [11] Сумма прихода и сумма оплат по поставщикам (настоящий Fan Trap)
-- У накладной несколько строк товаров И несколько оплат: соединить их в одном
-- запросе нельзя (суммы умножатся). Поэтому товары и оплаты считаются двумя
-- отдельными подсчётами по поставщику и склеиваются. LEFT JOIN оставляет
-- поставщиков без оплат (OM, Floris) с нулём.
SELECT p.name, a.in_sum, COALESCE(b.paid, 0) AS paid
FROM partners p
JOIN (
    SELECT d.partner_id, SUM(l.qty * l.price) AS in_sum
    FROM doc_lines l
    JOIN docs d ON d.id = l.doc_id
    WHERE d.doc_type = 'IN'
    GROUP BY d.partner_id
) a ON a.partner_id = p.id
LEFT JOIN (
    SELECT d.partner_id, SUM(pay.amount) AS paid
    FROM payments pay
    JOIN docs d ON d.id = pay.doc_id
    WHERE d.doc_type = 'IN'
    GROUP BY d.partner_id
) b ON b.partner_id = p.id;
