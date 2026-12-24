// Блок «Фильтры и лимит» (FilterList): отбор строк (WHERE) и групп (HAVING).

class FilterList {
  constructor(app) {
    this.app = app;
  }

  render() {
    const box = $("#filters");
    const measures = this.app.state.measures();

    box.replaceChildren(
      ...this.app.state.filters.map((flt, index) =>
        h(
          "div",
          { class: "filter" },
          h("div", { class: "row" }, this._buildTargetSelect(flt, measures)),
          this._buildConditionRow(flt, index, measures),
        ),
      ),
    );
  }

  _buildTargetSelect(flt, measures) {
    const meta = this.app.meta;
    const groups = [];

    if (measures.length) {
      groups.push(
        h(
          "optgroup",
          { label: "Показатели (по группам, HAVING)" },
          measures.map((m) => h("option", { value: `m:${m.uid}` }, m.displayName(meta))),
        ),
      );
    }

    for (const table of meta.tables) {
      const label = table.kind === "view" ? `${table.label} (представление)` : table.label;
      groups.push(
        h(
          "optgroup",
          { label },
          table.columns.map((col) =>
            h("option", { value: `c:${table.name}.${col.name}` }, `${table.label} · ${col.label}`),
          ),
        ),
      );
    }

    const currentValue = flt.measure_uid != null ? `m:${flt.measure_uid}` : `c:${flt.table}.${flt.column}`;
    return h(
      "select",
      {
        class: "grow",
        value: currentValue,
        onchange: (ev) => {
          const kind = ev.target.value[0];
          const rest = ev.target.value.slice(2);
          flt.value = "";
          if (kind === "m") {
            const measure = this.app.state.fields.find((item) => String(item.uid) === rest);
            flt.measure_uid = measure.uid;
            flt.table = measure.table;
            flt.column = measure.column;
            if (!MEASURE_OPS.includes(flt.op)) flt.op = "<";
          } else {
            flt.measure_uid = null;
            [flt.table, flt.column] = rest.split(".");
          }
          this.render();
          this.app.notifyChange();
        },
      },
      groups,
    );
  }

  _buildConditionRow(flt, index, measures) {
    const meta = this.app.meta;
    const onMeasure = flt.measure_uid != null;
    const operators = meta.operators.filter((op) => !onMeasure || MEASURE_OPS.includes(op.id));

    const row = h("div", { class: "row" });
    if (onMeasure || measures.length > 0) {
      row.append(h("span", { class: onMeasure ? "badge total" : "badge" }, onMeasure ? "по группам" : "по строкам"));
    }

    row.append(
      makeSelect(
        operators.map((op) => [op.id, op.title]),
        flt.op,
        (val) => {
          flt.op = val;
          this.render();
          this.app.notifyChange();
        },
      ),
    );

    if (meta.operator(flt.op)?.needs_value) {
      if (onMeasure) {
        row.append(
          h("input", {
            type: "number",
            step: "any",
            value: flt.value,
            placeholder: "число",
            style: "flex:1 1 70px;min-width:60px;max-width:120px",
            "data-fid": `filt-val-${index}`,
            oninput: (ev) => {
              flt.value = ev.target.value;
              this.app.notifyChange();
            },
          }),
        );
      } else {
        row.append(
          ...createValuePicker(this.app.api, flt.table, flt.column, flt.value, (val) => {
            flt.value = val;
            this.app.notifyChange();
          }),
        );
      }
    }

    row.append(
      h(
        "button",
        {
          title: "убрать",
          style: "margin-left:auto",
          onclick: () => {
            this.app.state.filters.splice(index, 1);
            this.render();
            this.app.notifyChange();
          },
        },
        "✕",
      ),
    );
    return row;
  }
}