// Интерактивная SVG-карта связей таблиц (SchemaMap).
// Раскладывает таблицы слева направо по глубине графа N:1: слева — детали (doc_lines, payments),
// справа — справочники (warehouses, partners, items). Клик по узлу раскрывает таблицу слева.

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}, text) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, val] of Object.entries(attrs)) el.setAttribute(key, val);
  if (text != null) el.textContent = text;
  return el;
}


class SchemaMap {
  constructor(app) {
    this.app = app;
    this.collapsed = this._loadCollapsed();
    MOBILE_MEDIA.addEventListener("change", () => {
      if (this.app.meta && !this.collapsed) this.render();
    });
  }

  _loadCollapsed() {
    try {
      return localStorage.getItem("vq-map-collapsed") === "1";
    } catch {
      return false;
    }
  }

  toggle() {
    this.collapsed = !this.collapsed;
    try {
      localStorage.setItem("vq-map-collapsed", this.collapsed ? "1" : "0");
    } catch {
      /* localStorage может быть закрыт в приватном режиме */
    }
    this.render();
  }

  updateToggleButton(usedCount, totalCount) {
    const btn = $("#mapToggleBtn");
    if (!btn) return;
    btn.classList.toggle("active", !this.collapsed);
    btn.setAttribute("aria-expanded", String(!this.collapsed));
    btn.title = this.collapsed ? "Показать карту связей таблиц" : "Свернуть карту связей таблиц";

    const label = h(
      "span",
      {},
      h("span", { class: "desk-only" }, `${this.collapsed ? "▸" : "▴"} `),
      "Карта",
      h("span", { class: "desk-only" }, " связей"),
    );
    const parts = [label];
    if (totalCount != null) {
      parts.push(h("span", { class: "map-count desk-only" }, `${usedCount}/${totalCount}`));
    }
    btn.replaceChildren(...parts);
  }

  render() {
    const box = $("#map");
    const meta = this.app.meta;
    if (!meta) {
      this.updateToggleButton(null, null);
      box.classList.remove("is-open");
      box.replaceChildren();
      return;
    }

    const usedTables = this._collectUsedTables();
    const usedCount = [...usedTables].filter((name) => meta.table(name)).length;
    this.updateToggleButton(usedCount, meta.tables.length);

    if (this.collapsed) {
      box.classList.remove("is-open");
      box.replaceChildren();
      return;
    }

    const browsing = new Set();
    this.app.state.openTables.forEach((name) => {
      if (!name.startsWith("__")) browsing.add(name);
    });

    const layout = this._computeLayout(meta);
    const svgRoot = this._buildSvg(meta, layout, usedTables, browsing);

    box.classList.add("is-open");
    box.replaceChildren(
      h(
        "div",
        { class: "map-legend" },
        h("span", {}, h("span", { class: "dot used" }), "в запросе"),
        h("span", {}, h("span", { class: "dot browsing" }), "открыта слева"),
        h("span", { class: "map-tip" }, "клик по таблице раскроет её слева"),
      ),
      svgRoot,
    );
  }

  _collectUsedTables() {
    const state = this.app.state;
    if (!state.fields.length) return new Set();
    if (state.lastUsedTables.length) return new Set(state.lastUsedTables);

    // Пока сервер ещё не ответил, подсвечиваем таблицы напрямую из выбранных полей и фильтров.
    return new Set([
      ...state.fields.map((f) => f.table),
      ...state.fields.flatMap((f) => f.conditions.map((c) => c.table)),
      ...state.filters.map((flt) => flt.table),
    ]);
  }

  _computeLayout(meta) {
    const ownersByDetail = {};
    const linked = new Set();
    meta.links.forEach((link) => {
      (ownersByDetail[link.detail] ||= []).push(link.owner);
      linked.add(link.detail);
      linked.add(link.owner);
    });

    const depthMemo = {};
    const depthOf = (name) =>
      (depthMemo[name] ??= ownersByDetail[name] ? 1 + Math.max(...ownersByDetail[name].map(depthOf)) : 0);
    meta.tables.forEach((t) => depthOf(t.name));

    const connected = meta.tables.filter((t) => linked.has(t.name));
    const standalone = meta.tables.filter((t) => !linked.has(t.name));
    const maxDepth = Math.max(0, ...connected.map((t) => depthMemo[t.name]));

    const columns = [];
    for (let colIdx = 0; colIdx <= maxDepth; colIdx++) {
      columns.push(connected.filter((t) => maxDepth - depthMemo[t.name] === colIdx));
    }

    const narrow = isMobileView();
    const NODE_W = narrow ? 114 : 132, GAP_X = narrow ? 12 : 24, NODE_H = 30, GAP_Y = 10, PAD = 4;
    const pos = {};
    columns.forEach((col, x) =>
      col.forEach((t, y) => {
        pos[t.name] = { x: PAD + x * (NODE_W + GAP_X), y: PAD + y * (NODE_H + GAP_Y) };
      }),
    );

    const mainHeight = Math.max(0, ...columns.map((col) => col.length * (NODE_H + GAP_Y) - GAP_Y));
    const perRow = Math.max(1, Math.min(2, columns.length));
    standalone.forEach((t, idx) => {
      pos[t.name] = {
        x: PAD + (idx % perRow) * (NODE_W + GAP_X),
        y: PAD + mainHeight + 24 + Math.floor(idx / perRow) * (NODE_H + GAP_Y),
      };
    });

    const width = PAD * 2 + columns.length * NODE_W + (columns.length - 1) * GAP_X;
    const bottom = standalone.length
      ? PAD + mainHeight + 24 + Math.ceil(standalone.length / perRow) * (NODE_H + GAP_Y) - GAP_Y
      : PAD + mainHeight;

    return { pos, width, bottom, mainHeight, hasStandalone: standalone.length > 0, NODE_W, NODE_H, PAD };
  }

  _buildSvg(meta, layout, usedTables, browsing) {
    const { pos, width, bottom, mainHeight, hasStandalone, NODE_W, NODE_H, PAD } = layout;
    const root = svgEl("svg", { viewBox: `0 0 ${width} ${bottom + PAD}` });

    meta.links.forEach((link) => {
      const fromPos = pos[link.detail];
      const toPos = pos[link.owner];
      const midX = (fromPos.x + NODE_W + toPos.x) / 2;
      const isUsed = usedTables.has(link.detail) && usedTables.has(link.owner);
      root.append(
        svgEl("path", {
          class: "link" + (isUsed ? " used" : ""),
          d: `M${fromPos.x + NODE_W},${fromPos.y + NODE_H / 2} C${midX},${fromPos.y + NODE_H / 2} ${midX},${toPos.y + NODE_H / 2} ${toPos.x},${toPos.y + NODE_H / 2}`,
        }),
      );
    });

    if (hasStandalone) {
      root.append(
        svgEl("text", { x: PAD, y: PAD + mainHeight + 16, class: "maplabel" }, "Готовые представления (без связей)"),
      );
    }

    meta.tables.forEach((table) => {
      const nodePos = pos[table.name];
      let cls = "node";
      if (usedTables.has(table.name)) cls += " used";
      else if (browsing.has(table.name)) cls += " browsing";
      if (table.kind === "view") cls += " view";

      const group = svgEl("g", { class: cls });
      group.append(
        svgEl("title", {}, table.name),
        svgEl("rect", { x: nodePos.x, y: nodePos.y, width: NODE_W, height: NODE_H, rx: 6 }),
        svgEl("text", { x: nodePos.x + 6, y: nodePos.y + NODE_H / 2 + 4 }, table.label),
      );
      group.addEventListener("click", () => {
        this.app.state.openTables.add(table.name);
        if (table.kind === "view") this.app.state.openTables.add("__views");
        this.app.palette.render();
        this.render();
        document.getElementById("pal-" + table.name)?.scrollIntoView({ block: "nearest" });
      });
      root.append(group);
    });

    return root;
  }
}