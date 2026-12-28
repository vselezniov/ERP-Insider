// Готовые примеры отчётов (PRESETS) и главный дирижёр интерфейса QueryBuilderApp.
// Точка входа в самом низу: window.app = new QueryBuilderApp(); window.app.start();

const IN_OUT = [
  { table: "docs", column: "doc_type", op: "=", value: "IN", sign: "+" },
  { table: "docs", column: "doc_type", op: "=", value: "OUT", sign: "-" },
];
const STOCK = (extra = {}) =>
  makeField("doc_lines", "qty", {
    aggregate: "SUM",
    alias: "Остаток",
    conditions: IN_OUT.map((c) => ({ ...c })),
    ...extra,
  });
const noExtras = { filters: [], computed: [], distinct: false, limit: "" };

function makeBalanceOneMeasurePreset() {
  return {
    fields: [makeField("warehouses", "name", { alias: "Склад" }), makeField("items", "name", { alias: "Товар" }), STOCK({ sort: "desc" })],
    ...noExtras,
  };
}

function makeVatPreset() {
  const bal = makeField("doc_lines", "qty", {
    aggregate: "SUM",
    alias: "Остаток в деньгах (приход с НДС)",
    sort: "desc",
    expression: "qty * price",
    conditions: [
      { table: "docs", column: "doc_type", op: "=", value: "IN", sign: "+", expression: "qty * price * 1.18" },
      { table: "docs", column: "doc_type", op: "=", value: "OUT", sign: "-" },
    ],
  });
  return {
    fields: [makeField("warehouses", "name", { alias: "Склад" }), makeField("items", "name", { alias: "Товар" }), bal],
    ...noExtras,
  };
}

function makeInMinusOutPreset() {
  const fIn = makeField("doc_lines", "qty", { aggregate: "SUM", alias: "Приход", conditions: [{ ...IN_OUT[0] }] });
  const fOut = makeField("doc_lines", "qty", { aggregate: "SUM", alias: "Расход", conditions: [{ ...IN_OUT[1], sign: "+" }] });
  return {
    fields: [makeField("warehouses", "name", { alias: "Склад" }), makeField("items", "name", { alias: "Товар" }), fIn, fOut],
    filters: [],
    distinct: false,
    limit: "",
    computed: [{ left_uid: fIn.uid, op: "-", right_uid: fOut.uid, alias: "Остаток", sort: "desc", left_neg: false, right_neg: false }],
  };
}

function makeDebtPreset() {
  const fAmt = makeField("doc_lines", "qty", { aggregate: "SUM", expression: "qty * price", alias: "Приход, деньги" });
  const fPay = makeField("payments", "amount", { aggregate: "SUM", alias: "Оплачено" });
  return {
    fields: [makeField("partners", "name", { alias: "Поставщик" }), fAmt, fPay],
    filters: [{ table: "docs", column: "doc_type", op: "=", value: "IN", measure_uid: null }],
    computed: [{ left_uid: fAmt.uid, op: "-", right_uid: fPay.uid, alias: "Долг", sort: "desc", left_neg: false, right_neg: false }],
    distinct: false,
    limit: "",
  };
}

function makeLowStockPreset() {
  const bal = STOCK();
  return {
    fields: [makeField("items", "name", { alias: "Товар" }), bal],
    computed: [],
    distinct: false,
    limit: "",
    filters: [{ table: "doc_lines", column: "qty", op: "<", value: "20", measure_uid: bal.uid }],
  };
}

function makeDistinctYearsPreset() {
  return {
    fields: [makeField("docs", "doc_date", { expression: "substr(doc_date, 1, 4)", alias: "Год" })],
    filters: [],
    computed: [],
    distinct: true,
    limit: "",
  };
}

const PRESET_GROUPS = ["Склад и остатки", "Расчёты и выборки"];

const PRESETS = [
  { id: "balance", group: "Склад и остатки", title: "Остатки товаров по складам", build: makeBalanceOneMeasurePreset },
  { id: "in_out", group: "Склад и остатки", title: "Приход, расход и остаток", build: makeInMinusOutPreset },
  { id: "low_stock", group: "Склад и остатки", title: "Товары с остатком меньше 20", build: makeLowStockPreset },
  { id: "vat", group: "Склад и остатки", title: "Остатки в деньгах (приход с НДС)", build: makeVatPreset },
  { id: "debt", group: "Расчёты и выборки", title: "Долг поставщикам (приход − оплаты)", build: makeDebtPreset },
  {
    id: "big_lots",
    group: "Расчёты и выборки",
    title: "Крупные партии (от 50 шт.) в деньгах",
    build: () => ({
      fields: [
        makeField("items", "name", { alias: "Товар" }),
        makeField("doc_lines", "qty", { aggregate: "SUM", alias: "Крупные партии", expression: "iif(qty >= 50, qty * price, 0)", sort: "desc" }),
      ],
      ...noExtras,
    }),
  },
  {
    id: "jlc_lines",
    group: "Расчёты и выборки",
    title: "Строки накладных от поставщика JLC",
    build: () => ({
      fields: [makeField("docs", "doc_no"), makeField("docs", "doc_date"), makeField("items", "name"), makeField("doc_lines", "qty")],
      filters: [{ table: "partners", column: "name", op: "=", value: "JLC", measure_uid: null }],
      computed: [],
      distinct: false,
      limit: "",
    }),
  },
  { id: "years", group: "Расчёты и выборки", title: "Уникальные годы документов", build: makeDistinctYearsPreset },
];


// ================================================================ главный дирижёр интерфейса
class QueryBuilderApp {
  constructor() {
    this.state = new QueryState();
    this.api = new ApiClient();
    this.meta = null;
    this._events = new EventTarget();
    this._pendingExternalLoad = false;

    this.palette = new TablePalette(this);
    this.columns = new ColumnGrid(this);
    this.filters = new FilterList(this);
    this.sentence = new QuerySentence(this);
    this.map = new SchemaMap(this);
    this.results = new ResultView(this);

    this._runTimer = null;
  }

  on(name, handler) {
    this._events.addEventListener(name, handler);
  }

  _emit(name, detail) {
    this._events.dispatchEvent(new CustomEvent(name, { detail }));
  }

  async start() {
    this.results.renderTabs(); // вкладки не зависят от /api/meta — рисуем их сразу
    try {
      this.meta = await this.api.loadMeta();
      this._bindHeaderAndZoneControls();
      this._emit("ready");
      if (!this.state.fields.length && !this._pendingExternalLoad) {
        this.renderAll();
        this.results.renderOutput(null);
      }
    } catch (err) {
      console.error("Ошибка инициализации конструктора:", err);
      this.results.showError("Не удалось загрузить конструктор: " + (err && err.message ? err.message : err));
      this.renderAll();
      this.results.renderOutput(null);
    }
  }

  renderAll() {
    this.palette.render();
    this.columns.render();
    this.filters.render();
    this.map.render();
    this.sentence.render();
  }

  // ------------------------------------------------------------ команды пользователя
  toggleDimColumn(tableName, colName) {
    this.state.toggleDimColumn(tableName, colName);
    this.palette.render();
    this.columns.render();
    this.filters.render();
    this.notifyChange();
  }

  addField(tableName, colName, aggregate = "") {
    this.state.addField(tableName, colName, aggregate);
    this.palette.render();
    this.columns.render();
    this.notifyChange();
  }

  removeField(uid) {
    this.state.removeFieldByUid(uid);
    this.palette.render();
    this.filters.render();
    this.columns.render();
    this.notifyChange();
  }

  moveVisualCard(vIdx, dir) {
    if (!this.state.moveVisualCard(vIdx, dir)) return;
    this.columns.render();
    this.notifyChange();
  }

  addFilter(tableName, colName) {
    if (!this.state.addFilter(tableName, colName, this.meta)) return;
    this.columns.render();
    this.filters.render();
    this.notifyChange();
  }

  addComputed() {
    if (!this.state.addComputed()) return;
    this.columns.render();
    this.notifyChange();
  }

  removeComputed(comp) {
    this.state.removeComputed(comp);
    this.columns.render();
    this.notifyChange();
  }

  loadPreset(presetData) {
    this.state.loadPreset(presetData);
    $("#distinctChk").checked = this.state.distinct;
    $("#limit").value = this.state.limit;
    this.renderAll();
    this.notifyChange();
  }

  // Пауза 180 мс не даёт отправлять запрос в базу на каждую нажатую букву (debounce).
  notifyChange() {
    this.sentence.render();
    this._emit("change");
    clearTimeout(this._runTimer);
    this._runTimer = setTimeout(() => this.runNow(), 180);
  }

  // ------------------------------------------------------------ выполнение на сервере
  async runNow() {
    if (!this.state.fields.length) {
      this.api.cancelPendingRun();
      this.state.lastUsedTables = [];
      this.results.showError("");
      this.results.showWait("");
      this.results.renderOutput(null);
      this.map.render();
      return;
    }

    const incomplete = this.state.findIncompleteFilter(this.meta);
    if (incomplete) {
      this.api.cancelPendingRun();
      this.results.showError("");
      this.results.showWait(
        `Укажите значение в условии по «${this.meta.column(incomplete.table, incomplete.column).label}».`,
      );
      this.map.render();
      return;
    }

    this.results.showWait("Считаю…");
    try {
      const { stale, data, elapsed } = await this.api.runSpec(this.state.toPayload());
      if (stale) return;

      this.state.lastUsedTables = data.used_tables || [];
      this.results.showWait("");
      this.results.showError(data.ok ? "" : data.error);
      this.results.renderOutput(data.ok ? { ...data, _elapsed: elapsed } : null);
      this.map.render();
    } catch (err) {
      this.results.showWait("");
      this.results.showError("Ошибка сервера: " + err);
    }
  }

  async runRawSql() {
    const sql = $("#sqlEdit").value;
    this.results.showWait("Выполняю…");
    try {
      const { data, elapsed } = await this.api.runRawSql(sql);
      this.results.showWait("");
      this.results.showError(data.ok ? "" : data.error);
      if (!data.ok) return;
      this.results.renderRawSqlResult({ ...data, _elapsed: elapsed });
    } catch (err) {
      this.results.showWait("");
      this.results.showError("Ошибка сервера: " + err);
    }
  }

  _bindHeaderAndZoneControls() {
    const byGroup = new Map(PRESET_GROUPS.map((g) => [g, []]));
    PRESETS.forEach((p) => (byGroup.get(p.group) || []).push(p));
    for (const [group, items] of byGroup) {
      if (!items.length) continue;
      $("#presets").append(
        h("optgroup", { label: group }, items.map((p) => h("option", { value: p.id }, p.title))),
      );
    }

    $("#presets").onchange = (ev) => {
      const found = PRESETS.find((p) => p.id === ev.target.value);
      if (found) this.loadPreset(found.build());
      ev.target.value = "";
    };
    $("#clear").onclick = () => {
      // Ручной SQL живёт в самом поле ввода, а не в состоянии: стираем отдельно.
      const sqlEdit = $("#sqlEdit");
      if (sqlEdit) sqlEdit.value = "";
      $('#tabs [data-tab="result"]')?.click();
      this.loadPreset({ fields: [], ...noExtras });
    };
    $("#addFilter").onclick = () => this.addFilter();
    $("#addCompBtn").onclick = () => this.addComputed();
    $("#distinctChk").onchange = (ev) => {
      this.state.distinct = ev.target.checked;
      this.notifyChange();
    };
    $("#search").oninput = () => this.palette.render();
    $("#limit").oninput = (ev) => {
      this.state.limit = ev.target.value;
      this.notifyChange();
    };

    const toggleHelp = (show) => {
      const box = $("#helpBox");
      const open = show ?? !box.classList.contains("is-open");
      box.classList.toggle("is-open", open);
      $("#helpBtn").classList.toggle("active", open);
    };
    $("#helpBtn").onclick = () => toggleHelp();
    $("#helpClose").onclick = () => toggleHelp(false);
  }
}

// Точка входа: в отладчике Chrome можно набрать `window.app` в консоли и увидеть весь экран сразу.
const app = new QueryBuilderApp();
window.app = app;
app.start();