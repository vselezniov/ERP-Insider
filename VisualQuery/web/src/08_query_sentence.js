// Живое описание запроса одной фразой на русском языке над центральной панелью.

class QuerySentence {
  constructor(app) {
    this.app = app;
  }

  render() {
    const el = $("#sentence");
    if (!el) return;

    const state = this.app.state;
    const meta = this.app.meta;
    if (!state.fields.length || !meta) {
      el.textContent = "";
      return;
    }

    const dims = state.fields
      .filter((f) => !f.isMeasure)
      .map((f) => f.alias || meta.column(f.table, f.column).label);

    const hasAggs = state.hasMeasures();
    const sums = state.fields
      .filter((f) => f.isMeasure && !f.hidden)
      .map((f) => {
        const aggTitle = meta.aggregateTitle(f.aggregate).toLowerCase();
        return `${aggTitle} ${this._measureBaseTitle(f, meta)}`;
      });

    state.computed.forEach((c) => sums.push(c.alias || "вычисляемый столбец"));

    const parts = [hasAggs ? `Считаем: ${sums.join("; ") || "показатели"}` : "Показываем строки"];
    if (dims.length) parts.push(hasAggs ? `по: ${dims.join(", ")}` : dims.join(", "));
    if (state.filters.length) parts.push(`фильтров: ${state.filters.length}`);
    if (state.limit) parts.push(`не более ${state.limit} строк`);

    el.textContent = parts.join(" · ") + ".";
  }

  _measureBaseTitle(field, meta) {
    const base = field.customExpression() || meta.fieldTitle(field.table, field.column);
    const conds = field.conditions.map((c) => `${c.sign === "-" ? "−" : "+"} ${c.value || "…"}`);
    return conds.length ? `${base} [${conds.join(", ")}]` : base;
  }
}