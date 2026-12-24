// Левая палитра таблиц и колонок (TablePalette).
// Кнопка «✓» работает как переключатель (одно и то же поле редко нужно дважды),
// а «Σ / #» всегда добавляет новый показатель — чтобы одну колонку можно было
// посчитать несколько раз с разными условиями (например, Приход и Расход).

class TablePalette {
  constructor(app) {
    this.app = app;
  }

  render() {
    const meta = this.app.meta;
    const box = $("#tables");
    box.replaceChildren();
    if (!meta) return;

    const query = ($("#search")?.value || "").trim().toLowerCase();

    // Представления собираем в отдельную папку внизу, чтобы не путались среди базовых таблиц.
    const viewsGroup = h(
      "details",
      {
        id: "pal-views",
        ontoggle: (ev) => {
          if (ev.target.id === "pal-views") {
            ev.target.open ? this.app.state.openTables.add("__views") : this.app.state.openTables.delete("__views");
            this.app.map.render();
          }
        },
      },
      h("summary", {}, "Готовые представления ", h("small", {}, "только чтение")),
    );

    let viewCount = 0;
    for (const table of meta.tables) {
      const matchingCols = table.columns.filter(
        (col) => !query || `${table.name} ${table.label} ${col.name} ${col.label}`.toLowerCase().includes(query),
      );
      if (!matchingCols.length) continue;

      const block = this._buildTableBlock(table, matchingCols);
      if (query) block.open = true;

      if (table.kind === "view") {
        viewsGroup.append(block);
        viewCount++;
      } else {
        box.append(block);
      }
    }

    if (viewCount) {
      viewsGroup.open = this.app.state.openTables.has("__views") || !!query;
      box.append(viewsGroup);
    }
  }

  _buildTableBlock(table, columns) {
    const details = h(
      "details",
      {
        id: "pal-" + table.name,
        ontoggle: (ev) => {
          if (ev.target.id === "pal-" + table.name) {
            ev.target.open ? this.app.state.openTables.add(table.name) : this.app.state.openTables.delete(table.name);
            this.app.map.render();
          }
        },
      },
      h("summary", {}, table.label, " ", h("small", {}, table.kind === "view" ? "представление" : table.name)),
      columns.map((col) => this._buildColumnRow(table, col)),
    );
    details.open = this.app.state.openTables.has(table.name);
    return details;
  }

  _buildColumnRow(table, col) {
    const state = this.app.state;
    const summable = col.numeric && !col.key;
    const picked = state.isDimPicked(table.name, col.name);

    const actions = h(
      "span",
      { class: "acts" },
      h("button", {
        class: picked ? "picked" : "",
        title: picked ? "Убрать колонку из строк" : "Добавить колонку в строки (группировку)",
        onclick: () => this.app.toggleDimColumn(table.name, col.name),
      }, "✓"),
      h("button", {
        title: summable
          ? "Посчитать сумму (в центре можно сменить на Кол-во, Среднее и др.)"
          : "Посчитать количество записей (COUNT)",
        onclick: () => this.app.addField(table.name, col.name, summable ? "SUM" : "COUNT"),
      }, summable ? "Σ" : "#"),
      h("button", {
        disabled: !state.fields.length,
        title: state.fields.length ? "Добавить фильтр по этой колонке" : "Сначала выберите хотя бы один столбец",
        onclick: () => this.app.addFilter(table.name, col.name),
      }, "⊳"),
    );

    return h(
      "div",
      { class: "col" + (col.key ? " key" : "") },
      h("span", {
        class: "lbl",
        title: `${col.name} · ${col.type.toLowerCase() || "тип не указан"}`,
      }, col.label, col.key ? h("em", {}, " ключ") : ""),
      actions,
    );
  }
}