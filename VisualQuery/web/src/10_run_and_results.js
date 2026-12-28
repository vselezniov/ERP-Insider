// Вывод результата (ResultView): таблица с экспортом в CSV, редактор SQL,
// оба дерева алгебры и пояснения планировщика.

class CsvExporter {
  static download(result) {
    // UTF-8 BOM (\uFEFF) и разделитель «;» нужны, чтобы Excel открыл кириллицу и столбцы сразу правильно.
    const escapeCell = (val) =>
      val == null ? "" : /[",\n;]/.test(String(val)) ? '"' + String(val).replace(/"/g, '""') + '"' : String(val);

    const lines = [
      result.headers.map(escapeCell).join(";"),
      ...result.rows.map((row) => row.map(escapeCell).join(";")),
    ];
    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = h("a", { href: url, download: "result.csv" });
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }
}


class ResultView {
  constructor(app) {
    this.app = app;
  }

  renderTabs() {
    const names = [
      ["result", "Результат"],
      ["sql", "SQL"],
      ["tree", "Дерево"],
      ["notes", "Пояснения"],
    ];
    const buttons = names.map(([id, title]) =>
      h(
        "button",
        {
          class: id === "result" ? "on" : "",
          "data-tab": id,
          onclick: (ev) => {
            document
              .querySelectorAll("#tabs button[data-tab]")
              .forEach((btn) => btn.classList.toggle("on", btn === ev.currentTarget));
            document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("on", tab.id === "tab-" + id));
          },
        },
        title,
      ),
    );
    const mapBtn = h("button", {
      id: "mapToggleBtn",
      type: "button",
      class: "map-toggle",
      onclick: () => this.app.map.toggle(),
    });
    $("#tabs").replaceChildren(...buttons);
    const head = $("#resultHead");
    if (head) {
      $("#mapToggleBtn")?.remove();
      head.append(mapBtn);
    }
    this.app.map.updateToggleButton(null, null);
  }

  showError(text) {
    const el = $("#error");
    el.textContent = text;
    el.classList.toggle("is-open", Boolean(text));
  }

  showWait(text) {
    const el = $("#waitBox");
    el.textContent = text;
    el.classList.toggle("is-open", Boolean(text));
  }

  renderOutput(result) {
    const [resultTab, sqlTab, treeTab, notesTab] = ["result", "sql", "tree", "notes"].map((n) => $("#tab-" + n));
    const prevSql = $("#sqlEdit")?.value || "";
    [resultTab, sqlTab, treeTab, notesTab].forEach((el) => el.replaceChildren());

    this._renderSqlTab(sqlTab, result, prevSql);

    if (!result) {
      this._renderEmptyOrWaitingResult(resultTab);
      return;
    }

    this.renderTableInto(resultTab, result);
    treeTab.append(
      h("p", { class: "hint" }, "До переноса фильтров:"),
      h("pre", {}, result.tree_raw.join("\n")),
      h("p", { class: "hint" }, "После переноса фильтров:"),
      h("pre", {}, result.tree.join("\n")),
    );
    notesTab.append(
      h("ul", { class: "notes" }, result.notes.map((note) => h("li", {}, note))),
    );
  }

  renderRawSqlResult(payload) {
    this.renderTableInto($("#tab-result"), payload);
    const rawOut = $("#rawResult");
    if (rawOut) this.renderTableInto(rawOut, payload);
  }

  renderTableInto(target, result) {
    // Если в колонке есть числа, прочерк «—» (NULL) тоже выравниваем по правому краю.
    const numCols = result.headers.map((_, colIdx) => result.rows.some((row) => typeof row[colIdx] === "number"));

    const stats = h(
      "div",
      { class: "result-stats" },
      h("span", {}, "Строк: ", h("b", {}, result.rows.length)),
      result._elapsed !== undefined
        ? h("span", { class: "stat-time" }, "Время: ", h("b", {}, result._elapsed), " мс")
        : "",
      h("span", { class: "spacer" }),
      h("button", { title: "Скачать таблицу в CSV (Excel)", onclick: () => CsvExporter.download(result) }, "↓ CSV"),
    );

    target.replaceChildren(
      h(
        "div",
        { class: "scroll" },
        h(
          "table",
          {},
          h("thead", {}, h("tr", {}, result.headers.map((header) => h("th", {}, header)))),
          h("tbody", {}, result.rows.map((row) => h("tr", {}, row.map((val, colIdx) => this._formatCell(val, numCols[colIdx]))))),
        ),
      ),
      stats,
    );
  }

  _formatCell(val, isNumCol) {
    if (val === null) return h("td", { class: isNumCol ? "null num" : "null" }, "—");
    if (typeof val === "number") {
      return h("td", { class: "num" }, val.toLocaleString("ru-RU", { maximumFractionDigits: 4 }));
    }
    return h("td", {}, val);
  }

  // Пояснение к кнопке «Копировать с ?», оформленное как комментарий SQL.
  // Обе записи лежат в разметке, нужную выбирает CSS: боком на телефоне краткую.
  _paramsNote(params) {
    const values = JSON.stringify(params);
    return h(
      "div",
      { class: "sql-note" },
      h("span", { class: "note-full" }, `-- «Копировать с ?»: вместо значений ?\n-- значения по порядку: ${values}`),
      h("span", { class: "note-short" }, `-- ? = ${values}`),
    );
  }

  _renderSqlTab(sqlTab, result, prevSql) {
    const sqlEditor = h("textarea", {
      id: "sqlEdit",
      spellcheck: "false",
      placeholder: "SELECT * FROM doc_lines",
      value: result ? result.runnable_sql || result.sql : prevSql,
    });
    sqlEditor.addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.key === "Enter") this.app.runRawSql();
    });

    const sqlButtons = h(
      "div",
      { class: "row" },
      h("button", { class: "primary", onclick: () => this.app.runRawSql() }, "▶ Выполнить SQL"),
      result
        ? h(
            "button",
            {
              onclick: (ev) => {
                navigator.clipboard?.writeText(result.sql);
                const btn = ev.target;
                const orig = btn.textContent;
                btn.textContent = "✓ Скопировано";
                btn.disabled = true;
                setTimeout(() => {
                  btn.textContent = orig;
                  btn.disabled = false;
                }, 1400);
              },
            },
            "Копировать с ?",
          )
        : "",
      result && result.params?.length ? this._paramsNote(result.params) : "",
    );

    sqlTab.append(
      h("p", { class: "hint desk-only" }, "Введите или поправьте любой SELECT / WITH (запуск: Ctrl+Enter):"),
      sqlEditor,
      sqlButtons,
      h("div", { id: "rawResult" }),
    );
  }

  _renderEmptyOrWaitingResult(resultTab) {
    if (this.app.state.fields.length) {
      resultTab.append(
        h("p", { class: "hint", style: "padding:8px 2px" }, "Поправьте состав полей или условия, чтобы выполнить запрос."),
      );
      return;
    }
    const quickExamples = ["balance", "debt", "years"]
      .map((id) => PRESETS.find((preset) => preset.id === id))
      .filter(Boolean);

    resultTab.append(
      h(
        "div",
        { class: "empty-cta" },
        h("p", { class: "title" }, "Запрос пока пуст"),
        h(
          "p",
          { class: "hint" },
          h(
            "span",
            { class: "desk-only" },
            "Отметьте колонки в таблице слева («✓» — в строки, «Σ / #» — в итоги), откройте вкладку «SQL» или начните с примера:",
          ),
          h(
            "span",
            { class: "mob-only" },
            "Отметьте колонки во вкладке «Поля» («✓» в строки, «Σ / #» в итоги) или выберите пример:",
          ),
        ),
        h(
          "div",
          { class: "actions" },
          quickExamples.map((preset) =>
            h("button", { class: "empty-pill", onclick: () => this.app.loadPreset(preset.build()) }, preset.title),
          ),
        ),
      ),
    );
  }
}