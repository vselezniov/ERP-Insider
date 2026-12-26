// Автосохранение черновика (localStorage) и обмен запросом по ссылке (#q=...).
// Подключается автоматически через bundle_web.py без изменения модулей 01..14.

const DRAFT_KEY = "vq-draft-v1";
const HASH_PREFIX = "#q=";
const SHARE_MOBILE_QUERY = "(max-width: 720px), (pointer: coarse) and (max-height: 500px)";

class QueryShareAndDraft {
  constructor(app) {
    this.app = app;
    this.mobileMedia = window.matchMedia(SHARE_MOBILE_QUERY);
    this._initialized = false;
    this._restoring = false;
    this._encodeSeq = 0;
    this._lastOwnHash = "";
  }

  init() {
    this._hookStartupAndRender();
    this._hookChanges();
    window.addEventListener("hashchange", () => this._onExternalHashChange());
    window.addEventListener("pagehide", () => this._saveDraftOnly());
  }

  // Ждём завершения app.start() (когда загружена meta и привязаны кнопки), перехватывая первый renderOutput.
  _hookStartupAndRender() {
    const results = this.app.results;
    const origRenderOutput = results.renderOutput.bind(results);
    results.renderOutput = (result) => {
      if (!this._initialized && this.app.meta) {
        this._initialized = true;
        if (this._tryBootRestore(origRenderOutput)) return;
      }
      origRenderOutput(result);
    };

    const origRenderTableInto = results.renderTableInto.bind(results);
    results.renderTableInto = (target, result) => {
      origRenderTableInto(target, result);
      // Кнопку «↗ Ссылка» ставим только у запросов конструктора (у ручного SQL нет result.tree).
      if (target.id === "tab-result" && result?.tree && this.app.state.fields.length) {
        this._attachShareButton(target);
      }
    };
  }

  _hookChanges() {
    const origNotify = this.app.notifyChange.bind(this.app);
    this.app.notifyChange = () => {
      origNotify();
      if (!this._initialized || this._restoring) return;
      this._persistState();
    };
  }

  _tryBootRestore(fallbackRenderOutput) {
    const hash = location.hash;
    if (hash.startsWith(HASH_PREFIX)) {
      this._restoreFromHash(hash, () => {
        if (!this._restoreDraftFromStorage()) fallbackRenderOutput(null);
      });
      return true;
    }
    return this._restoreDraftFromStorage();
  }

  _onExternalHashChange() {
    if (!this._initialized || !this.app.meta) return;
    if (!location.hash.startsWith(HASH_PREFIX) || location.hash === this._lastOwnHash) return;
    this._restoreFromHash(location.hash);
  }

  async _restoreFromHash(hash, onInvalid) {
    const raw = await this._decodePayload(hash.slice(HASH_PREFIX.length));
    const preset = raw ? this._payloadToPreset(raw) : null;
    if (!preset) {
      this._clearUrlHash();
      onInvalid?.();
      return;
    }
    this._applyRestoredPreset(preset);
    this._saveDraftOnly();
  }

  _restoreDraftFromStorage() {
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
    this._applyRestoredPreset(preset);
    this._syncUrlHash(this.app.state.toPayload());
    return true;
  }

  _applyRestoredPreset(preset) {
    this._restoring = true;
    try {
      this.app.loadPreset(preset);
    } finally {
      this._restoring = false;
    }
  }

  _persistState() {
    if (!this.app.state.fields.length) {
      try {
        localStorage.removeItem(DRAFT_KEY);
      } catch {}
      this._clearUrlHash();
      return;
    }
    const payload = this._saveDraftOnly();
    if (payload) this._syncUrlHash(payload);
  }

  _saveDraftOnly() {
    if (!this._initialized || !this.app.state.fields.length) return null;
    const payload = this.app.state.toPayload();
    try {
      localStorage.setItem(
        DRAFT_KEY,
        JSON.stringify({ spec: payload, openTables: [...this.app.state.openTables] }),
      );
    } catch {}
    return payload;
  }

  async _syncUrlHash(payload) {
    const seq = ++this._encodeSeq;
    const encoded = await this._encodePayload(payload);
    if (seq !== this._encodeSeq || !this.app.state.fields.length) return;
    const nextHash = HASH_PREFIX + encoded;
    if (location.hash === nextHash) return;
    this._lastOwnHash = nextHash;
    history.replaceState(null, "", nextHash);
  }

  _clearUrlHash() {
    this._encodeSeq++;
    this._lastOwnHash = "";
    if (location.hash.startsWith(HASH_PREFIX)) {
      history.replaceState(null, "", location.pathname + location.search);
    }
  }

  // ------------------------------------------------------------ кнопка «↗ Ссылка» рядом с «↓ CSV»
  _attachShareButton(target) {
    const stats = target.querySelector(".result-stats");
    const csvBtn = stats?.querySelector("button");
    if (!stats || !csvBtn || stats.querySelector(".share-btn")) return;

    const btn = h(
      "button",
      {
        type: "button",
        class: "share-btn",
        title: "Скопировать или отправить ссылку на этот запрос",
        onclick: () => this._shareCurrentQuery(btn),
      },
      "↗ Ссылка",
    );
    csvBtn.before(btn);
  }

  async _shareCurrentQuery(btn) {
    const encoded = await this._encodePayload(this.app.state.toPayload());
    const url = location.origin + location.pathname + location.search + HASH_PREFIX + encoded;
    this._lastOwnHash = HASH_PREFIX + encoded;
    history.replaceState(null, "", this._lastOwnHash);

    if (this.mobileMedia.matches && navigator.share) {
      try {
        await navigator.share({ title: "VisualQuery — запрос", url });
        return;
      } catch (err) {
        if (err?.name === "AbortError") return;
      }
    }

    try {
      await navigator.clipboard.writeText(url);
      const orig = btn.textContent;
      btn.textContent = "✓ Скопировано";
      btn.disabled = true;
      setTimeout(() => {
        btn.textContent = orig;
        btn.disabled = false;
      }, 1500);
    } catch {
      prompt("Скопируйте ссылку на запрос:", url);
    }
  }

  // ------------------------------------------------------------ индексная конвертация для loadPreset
  _payloadToPreset(data) {
    const meta = this.app.meta;
    if (!meta || !data || !Array.isArray(data.fields) || !data.fields.length) return null;

    const colExists = (t, c) => Boolean(t && c && meta.column(t, c));
    for (const f of data.fields) {
      if (!colExists(f?.table, f?.column)) return null;
      if ((f.conditions || []).some((c) => !colExists(c?.table, c?.column))) return null;
    }
    for (const flt of data.filters || []) {
      if (!colExists(flt?.table, flt?.column)) return null;
    }

    const fields = data.fields.map((f) => new QueryField(f.table, f.column, f));
    const uidAt = (idx) => (idx != null && fields[idx] ? fields[idx].uid : null);

    return {
      fields,
      filters: (data.filters || []).map((f) => ({
        table: f.table,
        column: f.column,
        op: f.op || "=",
        value: f.value ?? "",
        measure_uid: uidAt(f.measure),
      })),
      computed: (data.computed || [])
        .map((c) => ({
          left_uid: uidAt(c.left),
          op: c.op || "-",
          right_uid: uidAt(c.right),
          alias: c.alias || "",
          sort: c.sort || "",
          left_neg: !!c.left_neg,
          right_neg: !!c.right_neg,
          before_uid: uidAt(c.before),
        }))
        .filter((c) => c.left_uid != null && c.right_uid != null),
      distinct: !!data.distinct,
      limit: data.limit || "",
    };
  }

  // ------------------------------------------------------------ компактное сжатие JSON в Base64url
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