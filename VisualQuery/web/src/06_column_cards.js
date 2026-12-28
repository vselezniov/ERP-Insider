// Карточки столбцов запроса (ColumnGrid).
// У каждой карточки два вида: компактный паспорт (по умолчанию в примерах) и полная форма настройки.
// Редкие опции прячутся за пилюлями «+ формула», «+ условие», «+ сортировка», пока не понадобятся.

class ColumnGrid {
  constructor(app) {
    this.app = app;
  }

  render() {
    this._withPreservedFocus(() => {
      const state = this.app.state;
      const aggregates = state.measures();
      const hasMeasures = aggregates.length > 0;
      const canHide = aggregates.length >= 2 || state.computed.length > 0;

      this._syncZoneControls(aggregates);

      const box = $("#gridBox");
      box.replaceChildren();
      const cards = state.visualCards();

      if (!cards.length) {
        box.append(
          h(
            "p",
            { class: "hint" },
            "Отметьте «✓» у колонок ",
            h("span", { class: "desk-only" }, "слева"),
            h("span", { class: "mob-only" }, "во вкладке «Поля»"),
            " — каждая станет столбцом запроса.",
          ),
        );
        return;
      }

      let visibleNum = 1;
      cards.forEach((entry, visualIndex) => {
        if (entry.kind === "field") {
          const field = entry.item;
          const kind = field.isMeasure ? "agg" : "dim";
          const colNum = field.hidden ? 0 : visibleNum++;
          box.append(h("div", { class: `qcol ${kind}` },
            ...this._renderFieldCard(field, visualIndex, cards.length, colNum, hasMeasures, canHide)));
        } else {
          box.append(h("div", { class: "qcol calc" },
            ...this._renderComputedCard(entry.item, visualIndex, cards.length, visibleNum++, aggregates)));
        }
      });
    });
  }

  // Сохраняем фокус и позицию курсора по data-fid, чтобы полная перерисовка DOM не мешала печати.
  _withPreservedFocus(drawFn) {
    const activeEl = document.activeElement;
    const focusedFid = activeEl?.dataset?.fid || null;
    const selection = focusedFid ? [activeEl.selectionStart, activeEl.selectionEnd] : null;

    drawFn();

    if (focusedFid) {
      const restored = document.querySelector(`[data-fid="${focusedFid}"]`);
      if (restored) {
        restored.focus();
        if (selection && selection[0] != null && restored.setSelectionRange) {
          try { restored.setSelectionRange(selection[0], selection[1]); } catch {}
        }
      }
    }
  }

  _syncZoneControls(aggregates) {
    const state = this.app.state;
    const hasFields = state.fields.length > 0;
    const hasMeasures = aggregates.length > 0;

    const distinctLabel = $("#distinctChk")?.closest("label");
    if (distinctLabel) distinctLabel.style.display = hasFields && !hasMeasures ? "flex" : "none";

    const hintEl = $("#dimsHint");
    if (hasFields && !hasMeasures) {
      hintEl.replaceChildren(
        "Чтобы посчитать итоги по группам, добавьте показатель кнопкой «Σ» или «#» ",
        h("span", { class: "desk-only" }, "слева"),
        h("span", { class: "mob-only" }, "во вкладке «Поля»"),
        ".",
      );
      hintEl.classList.remove("is-hidden");
    } else {
      hintEl.replaceChildren();
      hintEl.classList.add("is-hidden");
    }

    $("#addCompBtn").style.display = aggregates.length >= 2 ? "inline-block" : "none";
    const addFilterBtn = $("#addFilter");
    if (addFilterBtn) {
      addFilterBtn.disabled = !hasFields;
      addFilterBtn.title = hasFields ? "" : "Сначала выберите хотя бы один столбец";
    }
    const limitInput = $("#limit");
    if (limitInput) limitInput.disabled = !hasFields;
  }

  // ------------------------------------------------------------ карточки обычных полей
  _renderFieldCard(field, visualIndex, totalCards, colNum, hasMeasures, canHide) {
    const isOpen = field.ui.open;
    const head = this._buildCardHead({
      tag: field.hidden ? "скрыт" : `№${colNum}`,
      titleNode: this._buildFieldTitle(field, isOpen),
      visualIndex,
      totalCards,
      isOpen,
      toggleTitle: "Настроить столбец",
      onToggle: () => {
        if (!isOpen) this.app.state.collapseAllCards();
        field.ui.open = !isOpen;
        this.render();
      },
      onRemove: () => this.app.removeField(field.uid),
    });

    return isOpen
      ? [head, ...this._renderFieldEditor(field, hasMeasures, canHide)]
      : [head, this._renderFieldPassport(field, hasMeasures)];
  }

  _buildFieldTitle(field, isOpen) {
    const meta = this.app.meta;
    const expr = field.customExpression();
    if (!isOpen && field.alias) {
      const sourceLabel = expr ? meta.table(field.table).label : meta.fieldTitle(field.table, field.column);
      return h("span", { class: "gc-title grow" }, h("b", {}, field.alias), h("span", { class: "sum-src" }, ` · ${sourceLabel}`));
    }
    const heading = expr ? `${meta.table(field.table).label} (формула)` : meta.fieldTitle(field.table, field.column);
    return h("b", { class: "grow" }, heading);
  }

  _renderFieldPassport(field, hasMeasures) {
    const meta = this.app.meta;
    const expr = field.customExpression();
    const terms = field.conditions;
    const roleTitle = field.isMeasure ? meta.aggregateTitle(field.aggregate) : (hasMeasures ? "Группировка" : "Строка");

    const pills = [h("span", { class: "sum-pill role" }, roleTitle)];
    if (field.sort) pills.push(h("span", { class: "sum-pill" }, field.sort === "desc" ? "↓ убыв." : "↑ возр."));

    if (expr) {
      const hasTermWithBaseExpr = terms.some(
        (t) => !(field.aggregate === "SUM" && t.ui.openOwnExpr && (t.expression || "").trim()),
      );
      if (!terms.length) pills.push(h("span", { class: "sum-expr" }, "по формуле ", h("code", { class: "sum-code" }, expr)));
      else if (!hasTermWithBaseExpr) pills.push(h("span", { class: "sum-expr" }, "база ", h("code", { class: "sum-code" }, expr)));
    } else if (field.isMeasure && !terms.length) {
      pills.push(h("span", { class: "sum-col" }, meta.column(field.table, field.column).label));
    }

    return h(
      "div",
      {
        class: "qsummary",
        title: "Нажмите, чтобы настроить столбец",
        onclick: () => { this.app.state.collapseAllCards(); field.ui.open = true; this.render(); },
      },
      h("div", { class: "qsum-line" }, ...pills),
      ...terms.map((t) => ConditionalSumPanel.renderPassportSummary(field, t, meta)),
    );
  }

  _renderFieldEditor(field, hasMeasures, canHide) {
    const meta = this.app.meta;
    const flags = {
      showExpr: !!(field.expression || field.ui.showExpr),
      showConds: field.isMeasure && !!(field.conditions.length || field.ui.showConds),
      showSort: !field.hidden && !!(field.sort || field.ui.showSort),
      showHide: field.isMeasure && !!(field.hidden || canHide || field.ui.showHide),
    };

    const rows = [
      ["Заголовок", this._aliasInput(field, `f-alias-${field.uid}`, "заголовок столбца")],
      ["Итог", this._roleSelect(field, meta.column(field.table, field.column), hasMeasures)],
    ];

    if (flags.showExpr) {
      const editor = new ExpressionEditor({
        tableName: field.table,
        target: field,
        meta,
        api: this.app.api,
        label: "ƒ",
        fid: `f-expr-${field.uid}`,
        onChange: () => this.app.notifyChange(),
      });
      rows.push(["Формула", editor.render()]);
    }
    if (flags.showConds) rows.push(["Учёт", new ConditionalSumPanel(field, this.app).renderEditor()]);
    if (flags.showSort) rows.push(["Сортировка", makeSelect(SORT_OPTIONS, field.sort, (val) => { field.sort = val; this.app.notifyChange(); })]);
    if (flags.showHide) {
      rows.push(["Вывод", h("label", { class: "hint", style: "display:flex;gap:4px;align-items:center;margin:0" },
        h("input", {
          type: "checkbox",
          checked: field.hidden ? undefined : true,
          onchange: (ev) => {
            field.hidden = !ev.target.checked;
            if (field.hidden) field.sort = "";
            this.render();
            this.app.notifyChange();
          },
        }), "показывать")]);
    }

    const nodes = rows.map(([label, control]) =>
      h("div", { class: "qrow" }, h("span", { class: "qlabel" }, label), h("div", { class: "qcell" }, control)));

    const extras = this._renderFieldExtras(field, flags);
    if (extras.length) nodes.push(h("div", { class: "qextras" }, ...extras));
    return nodes;
  }

  _renderFieldExtras(field, flags) {
    const extras = [];
    const condPanel = new ConditionalSumPanel(field, this.app);

    if (!flags.showExpr) {
      extras.push(h("button", {
        class: "pill-add",
        onclick: () => {
          field.ui.showExpr = true;
          this.render();
          document.querySelector(`[data-fid="f-expr-${field.uid}"]`)?.focus();
        },
      }, "+ формула"));
    }
    if (field.isMeasure && !flags.showConds) {
      if (field.aggregate === "SUM") {
        extras.push(h("button", { class: "pill-add", onclick: () => { field.ui.showConds = true; condPanel.addTerm("+"); } }, "+ прибавлять, если…"));
        extras.push(h("button", { class: "pill-add", onclick: () => { field.ui.showConds = true; condPanel.addTerm("-"); } }, "− вычитать, если…"));
      } else {
        extras.push(h("button", { class: "pill-add", onclick: () => { field.ui.showConds = true; condPanel.addTerm("+"); } }, "+ условие"));
      }
    }
    if (!field.hidden && !flags.showSort) {
      extras.push(h("button", { class: "pill-add", onclick: () => { field.ui.showSort = true; this.render(); } }, "+ сортировка"));
    }
    if (field.isMeasure && !flags.showHide && this.app.state.fields.filter((x) => !x.hidden).length > 1) {
      extras.push(h("button", {
        class: "pill-add",
        onclick: () => {
          field.hidden = true;
          field.sort = "";
          field.ui.showHide = true;
          this.render();
          this.app.notifyChange();
        },
      }, "скрыть из вывода"));
    }
    return extras;
  }

  _roleSelect(field, colInfo, hasMeasures) {
    const plainLabel = hasMeasures ? "Группировка (без итога)" : "Строка (без итога)";
    const options = [["", plainLabel]].concat(
      this.app.meta.aggregates.map((a) => [a.id, a.title, (a.id === "SUM" || a.id === "AVG") && !colInfo.numeric]),
    );
    return makeSelect(options, field.aggregate, (val) => {
      field.setAggregate(val);
      this.app.palette.render();
      this.render();
      this.app.filters.render();
      this.app.notifyChange();
    });
  }

  // ------------------------------------------------------------ карточки вычисляемых столбцов
  _renderComputedCard(comp, visualIndex, totalCards, colNum, aggregates) {
    const isOpen = comp.ui.open;
    const head = this._buildCardHead({
      tag: `№${colNum}`,
      titleNode: h("b", { class: "grow" }, !isOpen && comp.alias ? comp.alias : "вычисляемый столбец"),
      visualIndex,
      totalCards,
      isOpen,
      toggleTitle: "Настроить формулу",
      onToggle: () => {
        if (!isOpen) this.app.state.collapseAllCards();
        comp.ui.open = !isOpen;
        this.render();
      },
      onRemove: () => this.app.removeComputed(comp),
    });

    return isOpen
      ? [head, ...this._renderComputedEditor(comp, visualIndex, aggregates)]
      : [head, this._renderComputedPassport(comp, aggregates)];
  }

  _renderComputedPassport(comp, aggregates) {
    const meta = this.app.meta;
    const namesByUid = new Map(aggregates.map((f) => [f.uid, f.displayName(meta)]));
    const leftName = namesByUid.get(comp.left_uid) || "?";
    const rightName = namesByUid.get(comp.right_uid) || "?";
    const opSymbol = { "-": "−", "+": "+", "*": "×", "/": "÷" }[comp.op] || comp.op;

    const pills = [
      h("span", { class: "sum-pill role" }, "Вычисляемый"),
      h("span", { class: "sum-expr" },
        comp.left_neg ? "− " : "", h("b", {}, leftName),
        ` ${opSymbol} `,
        comp.right_neg ? "− " : "", h("b", {}, rightName)),
    ];
    if (comp.sort) pills.push(h("span", { class: "sum-pill" }, comp.sort === "desc" ? "↓ убыв." : "↑ возр."));

    return h(
      "div",
      {
        class: "qsummary",
        title: "Нажмите, чтобы настроить столбец",
        onclick: () => { this.app.state.collapseAllCards(); comp.ui.open = true; this.render(); },
      },
      h("div", { class: "qsum-line" }, ...pills),
    );
  }

  _renderComputedEditor(comp, visualIndex, aggregates) {
    const meta = this.app.meta;
    const operandOptions = aggregates.map((f) => [String(f.uid), f.displayName(meta)]);
    const signToggle = (key, title) => h("button", {
      class: "signbtn",
      title,
      onclick: () => { comp[key] = !comp[key]; this.render(); this.app.notifyChange(); },
    }, comp[key] ? "−" : "+");

    const rows = [
      ["Заголовок", this._aliasInput(comp, `comp-alias-${visualIndex}`, "заголовок (например, Остаток)")],
      ["Формула", h("div", { class: "row" },
        signToggle("left_neg", "Знак перед первым показателем"),
        makeSelect(operandOptions, String(comp.left_uid), (val) => { comp.left_uid = Number(val); this.app.notifyChange(); }),
        makeSelect([["-", "−"], ["+", "+"], ["*", "×"], ["/", "÷"]], comp.op, (val) => { comp.op = val; this.app.notifyChange(); }),
        signToggle("right_neg", "Знак перед вторым показателем"),
        makeSelect(operandOptions, String(comp.right_uid), (val) => { comp.right_uid = Number(val); this.app.notifyChange(); }))],
    ];
    const showSort = !!(comp.sort || comp.ui.showSort);
    if (showSort) {
      rows.push(["Сортировка", makeSelect(SORT_OPTIONS, comp.sort, (val) => { comp.sort = val; this.app.notifyChange(); })]);
    }

    const nodes = rows.map(([label, control]) =>
      h("div", { class: "qrow" }, h("span", { class: "qlabel" }, label), h("div", { class: "qcell" }, control)));
    if (!showSort) {
      nodes.push(h("div", { class: "qextras" },
        h("button", { class: "pill-add", onclick: () => { comp.ui.showSort = true; this.render(); } }, "+ сортировка")));
    }
    return nodes;
  }

  // ------------------------------------------------------------ общие детали карточек
  _buildCardHead({ tag, titleNode, visualIndex, totalCards, isOpen, toggleTitle, onToggle, onRemove }) {
    const buttons = [
      h("button", { disabled: visualIndex === 0, title: "выше", onclick: () => this.app.moveVisualCard(visualIndex, -1) }, "▲"),
      h("button", { disabled: visualIndex === totalCards - 1, title: "ниже", onclick: () => this.app.moveVisualCard(visualIndex, 1) }, "▼"),
      h("button", { class: isOpen ? "tool-done" : "", title: isOpen ? "Свернуть карточку" : toggleTitle, onclick: onToggle }, isOpen ? "▴" : "✎"),
      h("button", { title: "убрать столбец", onclick: onRemove }, "✕"),
    ];
    return h("div", { class: "gc-head" }, h("span", { class: "col-tag" }, tag), titleNode, h("span", { class: "gc-tools" }, buttons));
  }

  _aliasInput(obj, fid, placeholder) {
    return h("input", {
      placeholder,
      value: obj.alias,
      "data-fid": fid,
      oninput: (ev) => {
        obj.alias = ev.target.value.replace(/"/g, "");
        this.app.notifyChange();
      },
    });
  }
}