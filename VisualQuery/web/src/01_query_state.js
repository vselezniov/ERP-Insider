// Фундамент интерфейса:
//   1. h() / makeSelect()  — короткие помощники для создания DOM без фреймворков.
//   2. isMobileView()      — единый определитель мобильного экрана для всех модулей.
//   3. SchemaMeta          — удобная обёртка над /api/meta и графом связей таблиц.
//   4. QueryField          — один столбец запроса (данные SQL и флаги UI разделены).
//   5. QueryState          — единый хозяин состояния экрана; умеет превращаться в JSON для сервера.

const $ = (selector) => document.querySelector(selector);
const MOBILE_QUERY = "(max-width: 720px), (pointer: coarse) and (max-height: 560px)";
const MOBILE_MEDIA = window.matchMedia(MOBILE_QUERY);
const isMobileView = () => MOBILE_MEDIA.matches;

// h("button", { class: "x", onclick: fn }, "Текст") — короткая замена document.createElement.
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [key, val] of Object.entries(props)) {
    if (key === "class") el.className = val;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), val);
    else if (key !== "value" && val !== false && val != null) {
      el.setAttribute(key, val === true ? "" : val);
    }
  }
  for (const kid of kids.flat()) {
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  if ("value" in props) el.value = props.value;
  return el;
}

function makeSelect(options, currentValue, onChange) {
  return h(
    "select",
    { value: currentValue, onchange: (ev) => onChange(ev.target.value) },
    options.map(([value, label, disabled]) => h("option", { value, disabled: !!disabled }, label)),
  );
}


// ================================================================ 1. метаданные схемы
class SchemaMeta {
  constructor(raw) {
    this.tables = raw.tables || [];
    this.links = raw.links || [];
    this.aggregates = raw.aggregates || [];
    this.operators = raw.operators || [];
    this.maxRows = raw.max_rows || 500;
  }

  table(name) {
    return this.tables.find((t) => t.name === name);
  }

  column(tableName, colName) {
    return this.table(tableName)?.columns.find((c) => c.name === colName);
  }

  fieldTitle(tableName, colName) {
    return `${this.table(tableName).label} · ${this.column(tableName, colName).label}`;
  }

  operator(opId) {
    return this.operators.find((o) => o.id === opId);
  }

  aggregateTitle(aggId) {
    return this.aggregates.find((a) => a.id === aggId)?.title || aggId;
  }

  // Таблицы, до которых можно дойти из tableName по связям «деталь -> хозяин».
  // Нужны редактору формул, чтобы подсказывать ссылки вида docs.doc_type.
  reachableOwners(tableName) {
    const seen = new Set();
    const queue = [tableName];
    while (queue.length) {
      const current = queue.pop();
      for (const link of this.links) {
        if (link.detail === current && !seen.has(link.owner)) {
          seen.add(link.owner);
          queue.push(link.owner);
        }
      }
    }
    return [...seen];
  }
}


// ================================================================ 2. столбец запроса
class QueryField {
  constructor(table, column, extra = {}) {
    // uid неизменен при перетаскивании карточки, поэтому вычисляемые формулы и HAVING привязаны к нему.
    this.uid = extra.uid ?? QueryState.allocUid();
    this.table = table;
    this.column = column;
    this.aggregate = extra.aggregate || "";
    this.expression = extra.expression || "";
    this.hidden = !!extra.hidden;
    this.alias = extra.alias || "";
    this.sort = extra.sort || "";

    const rawConds = extra.conditions?.length
      ? extra.conditions
      : extra.condition
        ? [{ sign: "+", ...extra.condition }]
        : [];
    this.conditions = rawConds.map((c) => ({
      table: c.table,
      column: c.column,
      op: c.op || "=",
      value: c.value ?? "",
      sign: c.sign || "+",
      expression: c.expression || "",
      ui: { openOwnExpr: !!c.expression, showExprHelp: false },
    }));

    // Служебные флаги интерфейса храним отдельно в ui, чтобы не вычищать их при отправке на сервер.
    this.ui = {
      open: !!extra._open,
      showExpr: false,
      showConds: false,
      showSort: false,
      showHide: false,
      showExprHelp: false,
    };
  }

  get isMeasure() {
    return Boolean(this.aggregate);
  }

  customExpression() {
    const expr = (this.expression || "").trim();
    return expr && expr !== this.column ? expr : "";
  }

  displayName(meta) {
    if (this.alias) return this.alias;
    const base = this.customExpression() || meta.fieldTitle(this.table, this.column);
    const conds = this.conditions.map((c) => `${c.sign === "-" ? "−" : "+"} ${c.value || "…"}`);
    return conds.length ? `${base} [${conds.join(", ")}]` : base;
  }

  setAggregate(aggId) {
    this.aggregate = aggId;
    if (!aggId) {
      this.conditions = [];
      this.hidden = false;
      this.ui.showConds = false;
      this.ui.showHide = false;
    } else if (aggId !== "SUM") {
      // Знак «−» имеет смысл только в сумме; у среднего или минимума оставляем «+».
      this.conditions.forEach((c) => { c.sign = "+"; });
    }
  }

  toPayload() {
    const exprOut = this.customExpression();
    const condsOut = this.conditions.map((c) => {
      const cExpr = c.ui.openOwnExpr ? (c.expression || "").trim() : "";
      const baseRef = exprOut || this.column;
      return {
        table: c.table,
        column: c.column,
        op: c.op,
        value: c.value,
        sign: c.sign,
        expression: cExpr && cExpr !== baseRef ? cExpr : null,
      };
    });
    return {
      table: this.table,
      column: this.column,
      aggregate: this.aggregate,
      expression: exprOut,
      hidden: this.hidden,
      alias: this.alias,
      sort: this.sort,
      condition: condsOut[0] || null,
      conditions: condsOut,
    };
  }
}

// Совместимая фабрика для удобного описания готовых примеров в 11_example_queries.js.
const makeField = (table, column, extra = {}) => new QueryField(table, column, extra);


// ================================================================ 3. состояние конструктора
class QueryState {
  static _nextUid = 1;
  static allocUid() {
    return QueryState._nextUid++;
  }

  constructor() {
    this.fields = [];
    this.filters = [];
    this.computed = [];
    this.distinct = false;
    this.limit = "";
    this.openTables = new Set(); // какие ветки раскрыты в левой палитре
    this.lastUsedTables = [];    // подтверждённые сервером таблицы последнего успешного запроса
  }

  measures() {
    return this.fields.filter((f) => f.isMeasure);
  }

  hasMeasures() {
    return this.fields.some((f) => f.isMeasure);
  }

  isDimPicked(tableName, colName) {
    return this.fields.some((f) => !f.isMeasure && f.table === tableName && f.column === colName);
  }

  collapseAllCards() {
    this.fields.forEach((f) => { f.ui.open = false; });
    this.computed.forEach((c) => { c.ui.open = false; });
  }

  // Единый визуальный список карточек (обычные поля + вычисляемые столбцы по before_uid).
  visualCards() {
    const list = [];
    const fieldUids = new Set(this.fields.map((f) => f.uid));
    for (const field of this.fields) {
      for (const comp of this.computed) {
        if (comp.before_uid === field.uid) list.push({ kind: "comp", item: comp });
      }
      list.push({ kind: "field", item: field });
    }
    for (const comp of this.computed) {
      if (comp.before_uid == null || !fieldUids.has(comp.before_uid)) {
        list.push({ kind: "comp", item: comp });
      }
    }
    return list;
  }

  applyVisualOrder(cards) {
    const newFields = [];
    const newComputed = [];
    const pendingComps = [];

    for (const entry of cards) {
      if (entry.kind === "comp") {
        pendingComps.push(entry.item);
      } else {
        for (const comp of pendingComps) {
          comp.before_uid = entry.item.uid;
          newComputed.push(comp);
        }
        pendingComps.length = 0;
        newFields.push(entry.item);
      }
    }
    for (const comp of pendingComps) {
      comp.before_uid = null;
      newComputed.push(comp);
    }
    this.fields = newFields;
    this.computed = newComputed;
  }

  // ------------------------------------------------------------ операции над запросом
  toggleDimColumn(tableName, colName) {
    const idx = this.fields.findIndex(
      (f) => !f.isMeasure && f.table === tableName && f.column === colName,
    );
    if (idx >= 0) this.removeFieldByUid(this.fields[idx].uid);
    else this.addField(tableName, colName, "");
  }

  addField(tableName, colName, aggregate = "") {
    this.collapseAllCards();
    const cards = this.visualCards();
    cards.push({ kind: "field", item: new QueryField(tableName, colName, { aggregate, _open: true }) });
    this.applyVisualOrder(cards);
  }

  moveVisualCard(vIdx, dir) {
    const cards = this.visualCards();
    const targetIdx = vIdx + dir;
    if (targetIdx < 0 || targetIdx >= cards.length) return false;
    [cards[vIdx], cards[targetIdx]] = [cards[targetIdx], cards[vIdx]];
    this.applyVisualOrder(cards);
    return true;
  }

  removeFieldByUid(uid) {
    const remaining = this.visualCards().filter((entry) => {
      if (entry.kind === "field") return entry.item.uid !== uid;
      return entry.item.left_uid !== uid && entry.item.right_uid !== uid;
    });
    this.applyVisualOrder(remaining);
    this.filters = this.filters.filter((f) => f.measure_uid !== uid);
    if (!this.fields.length) this.filters = [];
  }

  addFilter(tableName, colName, meta) {
    if (!this.fields.length) return false;
    this.collapseAllCards();
    const targetTable = tableName || this.fields[0].table;
    const cols = meta.table(targetTable).columns;
    const targetCol = colName || (cols.find((c) => !c.key) || cols[0]).name;
    this.filters.push({ table: targetTable, column: targetCol, op: "=", value: "", measure_uid: null });
    return true;
  }

  addComputed() {
    const aggs = this.measures();
    if (aggs.length < 2) return false;
    this.collapseAllCards();
    this.computed.push({
      left_uid: aggs[0].uid,
      op: "-",
      right_uid: aggs[1].uid,
      alias: "Разница",
      sort: "",
      left_neg: false,
      right_neg: false,
      before_uid: null,
      ui: { open: true, showSort: false },
    });
    return true;
  }

  removeComputed(comp) {
    this.computed = this.computed.filter((item) => item !== comp);
  }

  loadPreset(presetData) {
    this.fields = (presetData.fields || []).map((f) =>
      f instanceof QueryField ? f : new QueryField(f.table, f.column, f),
    );
    this.filters = (presetData.filters || []).map((f) => ({ measure_uid: null, ...f }));
    this.computed = (presetData.computed || []).map((c) => ({
      ...c,
      before_uid: c.before_uid ?? (c.before != null && this.fields[c.before] ? this.fields[c.before].uid : null),
      ui: { open: false, showSort: !!c.sort },
    }));
    this.distinct = !!presetData.distinct;
    this.limit = presetData.limit || "";
    this.lastUsedTables = [];
  }

  findIncompleteFilter(meta) {
    const needsVal = (op) => meta.operator(op)?.needs_value;
    for (const flt of this.filters) {
      if (needsVal(flt.op) && !String(flt.value).trim()) return flt;
    }
    for (const field of this.fields) {
      for (const cond of field.conditions) {
        if (needsVal(cond.op) && !String(cond.value).trim()) return cond;
      }
    }
    return null;
  }

  // Преобразуем uid-ссылки в порядковые индексы массива fields — в таком виде запрос ждёт query_spec.py.
  toPayload() {
    const idxByUid = new Map(this.fields.map((f, idx) => [f.uid, idx]));
    return {
      fields: this.fields.map((f) => f.toPayload()),
      filters: this.filters
        .filter((f) => f.measure_uid == null || idxByUid.has(f.measure_uid))
        .map((f) => ({
          table: f.table,
          column: f.column,
          op: f.op,
          value: f.value,
          measure: f.measure_uid == null ? null : idxByUid.get(f.measure_uid),
        })),
      computed: this.computed
        .filter((c) => idxByUid.has(c.left_uid) && idxByUid.has(c.right_uid))
        .map((c) => ({
          left: idxByUid.get(c.left_uid),
          op: c.op,
          right: idxByUid.get(c.right_uid),
          alias: c.alias,
          sort: c.sort,
          left_neg: !!c.left_neg,
          right_neg: !!c.right_neg,
          before: c.before_uid != null && idxByUid.has(c.before_uid) ? idxByUid.get(c.before_uid) : null,
        })),
      distinct: !!this.distinct,
      limit: this.limit,
    };
  }
}