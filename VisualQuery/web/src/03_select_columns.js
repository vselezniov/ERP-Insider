// Общение с сервером (ApiClient), выпадающий подсказчик значений (createValuePicker)
// и общие словари интерфейса конструктора.

const SORT_OPTIONS = [
  ["", "порядок"],
  ["asc", "↑ возр."],
  ["desc", "↓ убыв."],
];
const MEASURE_OPS = ["=", "<>", "<", "<=", ">", ">=", "empty", "not_empty"];
const EXPR_HINT =
  "substr(x, от[, длина]), lower, upper, trim, length, round(x[, знаков]), abs, floor, ceil, sign, nullif(a, b), coalesce(a, b, …), iif(условие, да, нет)";
const EXPR_FUNCTIONS = [
  "substr", "lower", "upper", "trim", "length", "round",
  "abs", "floor", "ceil", "sign", "nullif", "coalesce", "iif",
];


class ApiClient {
  constructor() {
    this._valuesCache = new Map();
    this._runSeq = 0; // защита от устаревших ответов, если пользователь кликает быстрее сети
  }

  async loadMeta() {
    const res = await fetch("/api/meta", { cache: "no-store" });
    if (!res.ok) {
      throw new Error(`/api/meta вернул HTTP ${res.status}: ${(await res.text()).slice(0, 300)}`);
    }
    const raw = await res.json();
    if (!raw || !Array.isArray(raw.tables)) {
      throw new Error("/api/meta вернул неожиданный формат (нет .tables)");
    }
    return new SchemaMeta(raw);
  }

  async fetchValues(table, column) {
    const key = `${table}.${column}`;
    if (this._valuesCache.has(key)) return this._valuesCache.get(key);

    const url = `/api/values?table=${encodeURIComponent(table)}&column=${encodeURIComponent(column)}`;
    const res = await fetch(url);
    const values = await res.json();
    this._valuesCache.set(key, values);
    return values;
  }

  async checkExpression(table, expression) {
    const res = await fetch("/api/check_expr", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ table, expression }),
    });
    return res.json();
  }

  async runSpec(payload) {
    const requestId = ++this._runSeq;
    const startedAt = performance.now();
    const res = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    const elapsed = Math.round(performance.now() - startedAt);
    return { stale: requestId !== this._runSeq, data, elapsed };
  }

  async runRawSql(sql) {
    const startedAt = performance.now();
    const res = await fetch("/api/raw_sql", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sql }),
    });
    const data = await res.json();
    const elapsed = Math.round(performance.now() - startedAt);
    return { data, elapsed };
  }

  cancelPendingRun() {
    this._runSeq++;
  }
}


// Поле ввода значения с выпадающим списком подсказок (используется и в фильтрах, и в условных суммах).
function createValuePicker(api, table, column, currentValue, onChangeValue) {
  const input = h("input", {
    value: currentValue,
    placeholder: "значение",
    style: "flex:1 1 70px;min-width:60px;max-width:120px",
    oninput: (ev) => onChangeValue(ev.target.value),
  });

  const pick = h("select", {
    style: "display:none;flex:0 1 110px;min-width:68px;max-width:120px",
    onchange: (ev) => {
      if (ev.target.value !== "") {
        input.value = ev.target.value;
        onChangeValue(ev.target.value);
      }
    },
  });

  api.fetchValues(table, column).then((vals) => {
    if (!vals.length) return;
    pick.replaceChildren(
      h("option", { value: "" }, "выбрать…"),
      ...vals.map((val) => h("option", { value: val }, val)),
    );
    if (vals.includes(input.value)) pick.value = input.value;
    pick.style.display = "inline-block";
  });

  return [input, pick];
}