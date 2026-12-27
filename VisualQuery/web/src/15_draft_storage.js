// Автосохранение черновика (localStorage) и перенос запроса по ссылке (кнопка «Поделиться» в шапке).
// Адресная строка всегда остаётся чистой: хвост #q=... генерируется только при нажатии
// кнопки и сразу убирается после загрузки запроса на другом устройстве.

const DRAFT_KEY = "vq-draft-v1";
const HASH_PREFIX = "#q=";
const SVG_SHARE_NS = "http://www.w3.org/2000/svg";

function buildShareIcon() {
  const svg = document.createElementNS(SVG_SHARE_NS, "svg");
  svg.setAttribute("width", "16");
  svg.setAttribute("height", "16");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.style.verticalAlign = "-3px";

  for (const [cx, cy] of [
    ["18", "5"],
    ["6", "12"],
    ["18", "19"],
  ]) {
    const c = document.createElementNS(SVG_SHARE_NS, "circle");
    c.setAttribute("cx", cx);
    c.setAttribute("cy", cy);
    c.setAttribute("r", "3");
    svg.append(c);
  }
  for (const [x1, y1, x2, y2] of [
    ["8.59", "13.51", "15.42", "17.49"],
    ["15.41", "6.51", "8.59", "10.49"],
  ]) {
    const line = document.createElementNS(SVG_SHARE_NS, "line");
    line.setAttribute("x1", x1);
    line.setAttribute("y1", y1);
    line.setAttribute("x2", x2);
    line.setAttribute("y2", y2);
    svg.append(line);
  }
  return svg;
}

class QueryShareAndDraft {
  constructor(app) {
    this.app = app;
    this.shareBtn = null;
    this._initialized = false;
    this._restoring = false;
    this._dirtyBeforeRestore = false;
    this._copyFeedbackActive = false;
  }

  init() {
    this._mountHeaderButton();
    this._hookStartup();
    this._hookChanges();
    window.addEventListener("hashchange", () => this._onHashChange());
    window.addEventListener("pagehide", () => this._saveDraft());
  }

  _mountHeaderButton() {
    const clearBtn = $("#clear");
    if (!clearBtn || $("#shareBtn")) return;
    this.shareBtn = h(
      "button",
      {
        id: "shareBtn",
        type: "button",
        disabled: true,
        title: "Скопировать ссылку на запрос",
        "aria-label": "Скопировать ссылку на запрос",
        onclick: () => this._shareCurrentQuery(),
      },
      buildShareIcon(),
      h("span", { class: "share-lbl" }, " Ссылка"),
    );
    clearBtn.before(this.shareBtn);
  }

  _syncShareButton() {
    if (!this.shareBtn || this._copyFeedbackActive) return;
    this.shareBtn.disabled = !this.app.state.fields.length;
  }

  // Перехватываем первый renderOutput после завершения async app.start() (когда meta уже загружена).
  _hookStartup() {
    const results = this.app.results;
    const origRenderOutput = results.renderOutput.bind(results);
    results.renderOutput = (result) => {
      if (!this._initialized && this.app.meta) {
        this._initialized = true;
        if (this._tryBootRestore(origRenderOutput)) {
          this._syncShareButton();
          return;
        }
      }
      origRenderOutput(result);
      this._syncShareButton();
    };
  }

  _hookChanges() {
    const origNotify = this.app.notifyChange.bind(this.app);
    this.app.notifyChange = () => {
      origNotify();
      this._syncShareButton();
      if (!this._initialized || this._restoring) return;
      this._dirtyBeforeRestore = true;
      this._persistDraft();
    };
    $("#tables")?.addEventListener("toggle", () => this._saveDraft(), true);
  }

  _tryBootRestore(fallbackRenderOutput) {
    const hash = location.hash;
    if (hash.startsWith(HASH_PREFIX)) {
      this._dirtyBeforeRestore = false;
      this._restoreFromHash(hash, () => {
        if (!this._restoreFromStorage()) fallbackRenderOutput(null);
      });
      return true;
    }
    return this._restoreFromStorage();
  }

  _onHashChange() {
    if (!this._initialized || !this.app.meta) return;
    if (!location.hash.startsWith(HASH_PREFIX)) return;
    this._dirtyBeforeRestore = false;
    this._restoreFromHash(location.hash);
  }

  async _restoreFromHash(hash, onInvalid) {
    const token = hash.slice(HASH_PREFIX.length);
    const raw = await this._decodePayload(token);
    const preset = raw ? this._payloadToPreset(raw) : null;
    this._stripUrlHash();

    if (this._dirtyBeforeRestore) return;
    if (!preset) {
      onInvalid?.();
      this._syncShareButton();
      return;
    }
    this._applyPreset(preset);
    this._saveDraft();
  }

  _restoreFromStorage() {
    let saved = null;
    try {
      saved = JSON.parse(localStorage.getItem(DRAFT_KEY) || "null");
    } catch {
      return false;
    }
    const preset = saved ? this._payloadToPreset(saved.spec || saved) : null;
    if (!preset) return false;

    if (Array.isArray(saved.openTables)) {
      saved.openTables.forEach((name) => {
        if (name === "__views" || this.app.meta.table(name)) this.app.state.openTables.add(name);
      });
    }
    this._applyPreset(preset);
    return true;
  }

  _applyPreset(preset) {
    this._restoring = true;
    try {
      this.app.loadPreset(preset);
    } finally {
      this._restoring = false;
      this._syncShareButton();
    }
  }

  _persistDraft() {
    if (!this.app.state.fields.length) {
      try {
        localStorage.removeItem(DRAFT_KEY);
      } catch {}
      return;
    }
    this._saveDraft();
  }

  _saveDraft() {
    if (!this._initialized || !this.app.state.fields.length) return;
    try {
      const compact = this._compactPayload(this.app.state.toPayload());
      localStorage.setItem(
        DRAFT_KEY,
        JSON.stringify({ spec: compact, openTables: [...this.app.state.openTables] }),
      );
    } catch {}
  }

  _stripUrlHash() {
    if (location.hash.startsWith(HASH_PREFIX)) {
      history.replaceState(null, "", location.pathname + location.search);
    }
  }

  async _shareCurrentQuery() {
    if (!this.app.state.fields.length || !this.shareBtn) return;
    const compact = this._compactPayload(this.app.state.toPayload());
    const encoded = await this._encodePayload(compact);
    const url = location.origin + location.pathname + location.search + HASH_PREFIX + encoded;

    if (isMobileView() && navigator.share) {
      try {
        await navigator.share({ title: "VisualQuery — запрос", url });
        return;
      } catch (err) {
        if (err?.name === "AbortError") return;
      }
    }

    try {
      await navigator.clipboard.writeText(url);
      this._showCopyFeedback();
    } catch {
      prompt("Скопируйте ссылку на запрос:", url);
    }
  }

  _showCopyFeedback() {
    const btn = this.shareBtn;
    if (!btn) return;
    this._copyFeedbackActive = true;
    btn.classList.add("tool-done");
    btn.disabled = true;
    btn.textContent = isMobileView() ? "✓" : "✓ Скопировано";
    setTimeout(() => {
      this._copyFeedbackActive = false;
      if (!btn.isConnected) return;
      btn.classList.remove("tool-done");
      btn.replaceChildren(buildShareIcon(), h("span", { class: "share-lbl" }, " Ссылка"));
      this._syncShareButton();
    }, 1500);
  }

  // ------------------------------------------------------------ очистка пустых полей и конвертация в loadPreset
  _compactPayload(payload) {
    const compactCond = (c) => {
      const out = { table: c.table, column: c.column };
      if (c.op && c.op !== "=") out.op = c.op;
      if (c.value !== "" && c.value != null) out.value = c.value;
      if (c.sign && c.sign !== "+") out.sign = c.sign;
      if (c.expression) out.expression = c.expression;
      return out;
    };

    const fields = payload.fields.map((f) => {
      const out = { table: f.table, column: f.column };
      if (f.aggregate) out.aggregate = f.aggregate;
      if (f.expression) out.expression = f.expression;
      if (f.hidden) out.hidden = true;
      if (f.alias) out.alias = f.alias;
      if (f.sort) out.sort = f.sort;
      if (f.conditions?.length) out.conditions = f.conditions.map(compactCond);
      return out;
    });

    const filters = (payload.filters || []).map((flt) => {
      const out = { table: flt.table, column: flt.column };
      if (flt.op && flt.op !== "=") out.op = flt.op;
      if (flt.value !== "" && flt.value != null) out.value = flt.value;
      if (flt.measure != null) out.measure = flt.measure;
      return out;
    });

    const computed = (payload.computed || []).map((c) => {
      const out = { left: c.left, right: c.right };
      if (c.op && c.op !== "-") out.op = c.op;
      if (c.alias) out.alias = c.alias;
      if (c.sort) out.sort = c.sort;
      if (c.left_neg) out.left_neg = true;
      if (c.right_neg) out.right_neg = true;
      if (c.before != null) out.before = c.before;
      return out;
    });

    const out = { fields };
    if (filters.length) out.filters = filters;
    if (computed.length) out.computed = computed;
    if (payload.distinct) out.distinct = true;
    if (payload.limit !== "" && payload.limit != null) out.limit = payload.limit;
    return out;
  }

  _payloadToPreset(data) {
    const meta = this.app.meta;
    if (!meta || !data || !Array.isArray(data.fields) || !data.fields.length) return null;

    const colExists = (t, c) => Boolean(t && c && meta.column(t, c));
    for (const f of data.fields) {
      if (!colExists(f?.table, f?.column)) return null;
      if ((f.conditions || []).some((c) => !colExists(c?.table, c?.column))) return null;
    }

    const fields = data.fields.map((f) => new QueryField(f.table, f.column, f));
    const uidAt = (idx) => (idx != null && fields[idx] ? fields[idx].uid : null);

    const filters = [];
    for (const f of data.filters || []) {
      if (!colExists(f?.table, f?.column)) return null;
      if (f.measure != null && !fields[f.measure]?.isMeasure) return null;
      filters.push({
        table: f.table,
        column: f.column,
        op: f.op || "=",
        value: f.value ?? "",
        measure_uid: uidAt(f.measure),
      });
    }

    const computed = [];
    for (const c of data.computed || []) {
      if (!fields[c?.left]?.isMeasure || !fields[c?.right]?.isMeasure) continue;
      computed.push({
        left_uid: uidAt(c.left),
        op: c.op || "-",
        right_uid: uidAt(c.right),
        alias: c.alias || "",
        sort: c.sort || "",
        left_neg: !!c.left_neg,
        right_neg: !!c.right_neg,
        before_uid: uidAt(c.before),
      });
    }

    return {
      fields,
      filters,
      computed,
      distinct: !!data.distinct,
      limit: data.limit || "",
    };
  }

  // ------------------------------------------------------------ сжатие JSON в Base64url
  async _encodePayload(payload) {
    const rawBytes = new TextEncoder().encode(JSON.stringify(payload));
    if (typeof CompressionStream === "function") {
      try {
        const compressed = await this._pipeStream(rawBytes, new CompressionStream("deflate-raw"));
        return "z1." + this._toBase64Url(compressed);
      } catch {}
    }
    return "j1." + this._toBase64Url(rawBytes);
  }

  async _decodePayload(token) {
    try {
      if (token.startsWith("z1.") && typeof DecompressionStream === "function") {
        const bytes = this._fromBase64Url(token.slice(3));
        const raw = await this._pipeStream(bytes, new DecompressionStream("deflate-raw"));
        return JSON.parse(new TextDecoder().decode(raw));
      }
      if (token.startsWith("j1.")) {
        const bytes = this._fromBase64Url(token.slice(3));
        return JSON.parse(new TextDecoder().decode(bytes));
      }
    } catch {}
    return null;
  }

  async _pipeStream(bytes, transform) {
    const stream = new Blob([bytes]).stream().pipeThrough(transform);
    return new Uint8Array(await new Response(stream).arrayBuffer());
  }

  _toBase64Url(bytes) {
    let bin = "";
    for (const b of bytes) bin += String.fromCharCode(b);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  _fromBase64Url(str) {
    const padded = str.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((str.length + 3) % 4);
    const bin = atob(padded);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }
}

new QueryShareAndDraft(app).init();