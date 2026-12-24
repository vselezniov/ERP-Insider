// Условный учёт: настройка слагаемых CASE WHEN внутри итогового столбца
// (например: прибавлять если IN, вычитать если OUT).

class ConditionalSumPanel {
  constructor(field, app) {
    this.field = field;
    this.app = app;
  }

  addTerm(sign) {
    const firstCol = this.app.meta.table(this.field.table).columns[0].name;
    this.field.conditions.push({
      table: this.field.table,
      column: firstCol,
      op: "=",
      value: "",
      sign,
      expression: "",
      ui: { openOwnExpr: false, showExprHelp: false },
    });
    this.app.columns.render();
    this.app.notifyChange();
  }

  renderEditor() {
    const isSum = this.field.aggregate === "SUM";
    const box = h("div", { class: "measure-section" });
    this.field.conditions.forEach((cond, idx) => box.append(this._renderTermRow(cond, idx, isSum)));
    box.append(
      h(
        "div",
        { class: "row" },
        h("button", { onclick: () => this.addTerm("+") }, isSum ? "＋ Прибавлять, если…" : "＋ Условие"),
        isSum ? h("button", { onclick: () => this.addTerm("-") }, "− Вычитать, если…") : "",
      ),
    );
    return box;
  }

  _renderTermRow(cond, condIdx, isSum) {
    const meta = this.app.meta;
    const opObj = meta.operator(cond.op);
    const hasOwnExpr = !!cond.ui.openOwnExpr;

    const colSelect = h(
      "select",
      {
        value: `${cond.table}.${cond.column}`,
        onchange: (ev) => {
          [cond.table, cond.column] = ev.target.value.split(".");
          cond.value = "";
          this.app.columns.render();
          this.app.notifyChange();
        },
      },
      meta.tables
        .filter((t) => t.kind === "table")
        .map((t) => h("optgroup", { label: t.label },
          t.columns.map((col) => h("option", { value: `${t.name}.${col.name}` }, col.label)))),
    );

    const row = h("div", { class: "measure-term-row" });
    if (isSum) {
      row.append(makeSelect([["+", "Прибавлять"], ["-", "Вычитать"]], cond.sign || "+", (val) => {
        cond.sign = val;
        this.app.columns.render();
        this.app.notifyChange();
      }));
    }
    row.append(
      h("span", { class: "hint" }, "если"),
      colSelect,
      makeSelect(meta.operators.map((o) => [o.id, o.title]), cond.op, (val) => {
        cond.op = val;
        this.app.columns.render();
        this.app.notifyChange();
      }),
    );

    if (opObj?.needs_value) {
      row.append(...createValuePicker(this.app.api, cond.table, cond.column, cond.value, (val) => {
        cond.value = val;
        this.app.notifyChange();
      }));
    }

    if (isSum) {
      row.append(h("button", {
        class: "pill-toggle" + (hasOwnExpr ? " on" : ""),
        title: "Другая формула значения для этого условия",
        onclick: () => {
          cond.ui.openOwnExpr = !cond.ui.openOwnExpr;
          if (cond.ui.openOwnExpr && !cond.expression) cond.expression = this.field.expression || this.field.column;
          this.app.columns.render();
          this.app.notifyChange();
        },
      }, hasOwnExpr ? `ƒ ${shortenExpression(cond.expression) || "своё"}` : "значение как у показателя"));
    }

    row.append(h("button", {
      title: "убрать условие",
      onclick: () => {
        this.field.conditions.splice(condIdx, 1);
        if (!this.field.conditions.length) this.field.ui.showConds = false;
        this.app.columns.render();
        this.app.notifyChange();
      },
    }, "✕"));

    const term = h("div", { class: "measure-term" }, row);
    if (hasOwnExpr) {
      const editor = new ExpressionEditor({
        tableName: this.field.table,
        target: cond,
        meta,
        api: this.app.api,
        label: "Значение:",
        fid: `c-expr-${this.field.uid}-${condIdx}`,
        onChange: () => this.app.notifyChange(),
      });
      term.append(editor.render());
    }
    return term;
  }

  // Компактная строка-паспорт одного слагаемого, когда карточка свёрнута.
  static renderPassportSummary(field, cond, meta) {
    const colLabel = meta.column(cond.table, cond.column).label;
    const opObj = meta.operator(cond.op);
    const opText = opObj ? opObj.title : cond.op;
    const baseExpr = field.customExpression();
    const ownExpr = field.aggregate === "SUM" && cond.ui.openOwnExpr ? (cond.expression || "").trim() : "";
    const valExpr = ownExpr ? (ownExpr !== field.column || baseExpr ? ownExpr : "") : baseExpr;

    const parts = [];
    if (field.aggregate === "SUM") {
      const isSub = cond.sign === "-";
      parts.push(h("span", { class: "sum-sign " + (isSub ? "sub" : "add") }, isSub ? "−" : "+"));
    } else {
      parts.push(h("span", { class: "sum-bullet" }, "•"));
    }

    if (valExpr) parts.push(h("code", { class: "sum-code" }, valExpr));
    else parts.push(h("span", { class: "sum-col" }, meta.column(field.table, field.column).label));

    parts.push(h("span", { class: "sum-cond" },
      "если ", colLabel, " ", opText, opObj?.needs_value ? [" ", h("b", {}, cond.value || "…")] : ""));
    return h("div", { class: "qsum-term" }, ...parts);
  }
}