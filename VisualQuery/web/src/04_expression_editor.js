// Редактор формул (ExpressionEditor) и выпадающее автодополнение (AutocompletePopup).

class AutocompletePopup {
  constructor(input, host, completions) {
    this.input = input;
    this.completions = completions;
    this.items = [];
    this.selectedIndex = 0;
    this.tokenRange = null;
    this.skipNextInput = false;
    this.isOpen = false;

    host.style.position = "relative";
    this.dropdown = h("div", { class: "ac-box" });
    this.dropdown.style.display = "none";
    host.appendChild(this.dropdown);

    this._bindEvents();
  }

  static buildCompletions(tableName, meta) {
    const ownCols = meta.table(tableName).columns.map((col) => ({
      insert: col.name,
      match: col.name.toLowerCase(),
      label: col.name,
      kind: "колонка",
    }));
    const linkedCols = meta.reachableOwners(tableName).flatMap((ownerName) => {
      const owner = meta.table(ownerName);
      return owner.columns.map((col) => ({
        insert: `${ownerName}.${col.name}`,
        match: `${ownerName}.${col.name}`.toLowerCase(),
        label: `${ownerName}.${col.name}`,
        kind: owner.label,
      }));
    });
    const functions = EXPR_FUNCTIONS.map((fnName) => ({
      insert: `${fnName}(`,
      match: fnName,
      label: fnName,
      kind: "функция",
    }));
    return [...ownCols, ...linkedCols, ...functions];
  }

  _bindEvents() {
    this.input.addEventListener("input", () => {
      if (this.skipNextInput) {
        this.skipNextInput = false;
        return;
      }
      const found = this._findSuggestions();
      if (found) this._open(found);
      else this._close();
    });

    this.input.addEventListener("keydown", (ev) => {
      if (!this.isOpen) {
        if ((ev.ctrlKey || ev.metaKey) && ev.key === " ") {
          ev.preventDefault();
          const found = this._findSuggestions();
          if (found) this._open(found);
        }
        return;
      }
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        this.selectedIndex = (this.selectedIndex + 1) % this.items.length;
        this._highlight();
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        this.selectedIndex = (this.selectedIndex - 1 + this.items.length) % this.items.length;
        this._highlight();
      } else if (ev.key === "Enter" || ev.key === "Tab") {
        ev.preventDefault();
        this._applySelection(this.selectedIndex);
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        this._close();
      }
    });

    // Задержка при blur позволяет успеть обработать mousedown по пункту списка.
    this.input.addEventListener("blur", () => setTimeout(() => this._close(), 150));
  }

  _findSuggestions() {
    const cursorPos = this.input.selectionStart ?? this.input.value.length;
    const token = this._wordBeforeCursor(this.input.value, cursorPos);
    if (!token) return null;

    const prefix = token.word.toLowerCase();
    const list = this.completions.filter((item) => item.match.startsWith(prefix));
    if (!list.length) return null;
    if (list.length === 1 && token.word && list[0].insert === token.word) return null;
    return { ...token, list };
  }

  _wordBeforeCursor(text, cursorPos) {
    let start = cursorPos;
    while (start > 0 && /[A-Za-z0-9_.]/.test(text[start - 1])) start--;

    const word = text.slice(start, cursorPos);
    const prevChar = start > 0 ? text[start - 1] : "";
    const afterSeparator = !prevChar || /[\s(,+\-*/]/.test(prevChar);
    if (!afterSeparator) return null;
    if (!word && start > 0 && !/[(,]/.test(prevChar)) return null;
    return { start, end: cursorPos, word };
  }

  _open(data) {
    this.tokenRange = data;
    this.items = data.list;
    this.selectedIndex = 0;

    this.dropdown.replaceChildren(
      ...this.items.map((item, idx) =>
        h("div", {
          class: "ac-item" + (idx === 0 ? " on" : ""),
          onmousedown: (ev) => {
            ev.preventDefault(); // не отдаём фокус из поля ввода при клике мышкой
            this._applySelection(idx);
          },
        }, h("span", {}, item.label), h("span", { class: "ac-kind" }, item.kind)),
      ),
    );
    this.dropdown.style.display = "block";
    this.dropdown.scrollTop = 0;
    this.isOpen = true;
  }

  _close() {
    this.dropdown.style.display = "none";
    this.items = [];
    this.tokenRange = null;
    this.isOpen = false;
  }

  _highlight() {
    [...this.dropdown.children].forEach((node, idx) => {
      node.className = "ac-item" + (idx === this.selectedIndex ? " on" : "");
    });
    const optionEl = this.dropdown.children[this.selectedIndex];
    if (!optionEl) return;
    const top = optionEl.offsetTop;
    const bottom = top + optionEl.offsetHeight;
    if (top < this.dropdown.scrollTop) this.dropdown.scrollTop = top;
    else if (bottom > this.dropdown.scrollTop + this.dropdown.clientHeight) {
      this.dropdown.scrollTop = bottom - this.dropdown.clientHeight;
    }
  }

  _applySelection(idx) {
    const chosen = this.items[idx];
    if (!this.tokenRange || !chosen) return;

    const before = this.input.value.slice(0, this.tokenRange.start);
    const after = this.input.value.slice(this.tokenRange.end);
    this.input.value = before + chosen.insert + after;

    const nextCursor = before.length + chosen.insert.length;
    this.input.focus();
    this.input.setSelectionRange(nextCursor, nextCursor);

    // После имени функции (например, iif() остаёмся открытыми, чтобы подсказать аргументы.
    this.skipNextInput = !chosen.insert.endsWith("(");
    if (this.skipNextInput) this._close();
    this.input.dispatchEvent(new Event("input", { bubbles: true }));
  }
}


class ExpressionEditor {
  constructor({ tableName, target, meta, api, label = "Формула:", fid = "", onChange }) {
    this.tableName = tableName;
    this.target = target;
    this.meta = meta;
    this.api = api;
    this.label = label;
    this.fid = fid;
    this.onChange = onChange;
    this._checkTimer = null;
  }

  render() {
    const statusEl = h("div", { class: "expr-status" });
    const hintBox = this._buildHintBox();

    const input = h("input", {
      type: "text",
      class: "expr-input",
      "data-fid": this.fid,
      placeholder: `${this.target.column} — или своя формула`,
      value: this.target.expression || "",
      oninput: (ev) => {
        this.target.expression = ev.target.value;
        this._scheduleCheck(statusEl, this.target.expression);
        this.onChange();
      },
    });

    const helpBtn = h("button", {
      type: "button",
      class: "expr-help-btn" + (this.target.ui.showExprHelp ? " active" : ""),
      title: "Показать или скрыть справку по формулам",
      onclick: () => {
        this.target.ui.showExprHelp = !this.target.ui.showExprHelp;
        hintBox.classList.toggle("open", this.target.ui.showExprHelp);
        helpBtn.classList.toggle("active", this.target.ui.showExprHelp);
      },
    }, "?");

    const head = h("div", { class: "expr-head" }, h("span", { class: "fl-label" }, this.label), input, helpBtn);
    new AutocompletePopup(input, head, AutocompletePopup.buildCompletions(this.tableName, this.meta));

    // Закрываем справку по Esc только если автодополнение не перехватило этот Esc первым.
    input.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && !ev.defaultPrevented && this.target.ui.showExprHelp) {
        this.target.ui.showExprHelp = false;
        hintBox.classList.remove("open");
        helpBtn.classList.remove("active");
      }
    });

    this._scheduleCheck(statusEl, this.target.expression);
    return h("div", { class: "expr-wrap" }, head, statusEl, hintBox);
  }

  _buildHintBox() {
    const ownCols = this.meta.table(this.tableName).columns.map((col) => col.name).join(", ");
    const linkedTables = this.meta.reachableOwners(this.tableName).map((name) => `${name}.*`).join(", ");

    return h(
      "div",
      { class: "expr-hint" + (this.target.ui.showExprHelp ? " open" : "") },
      h("div", {}, h("b", {}, `Колонки «${this.tableName}»: `), ownCols),
      linkedTables ? h("div", {}, h("b", {}, "Из связанных таблиц: "), `${linkedTables} — например docs.doc_type`) : "",
      h("div", {}, h("b", {}, "Функции: "), EXPR_HINT),
      h("div", {}, h("b", {}, "Операции: "), "+ − × ÷, скобки; в iif — сравнения == != < <= > >=, and, or, not; текст в кавычках '…'"),
      h("div", { class: "expr-examples" }, h("b", {}, "Примеры: "),
        "substr(doc_date, 1, 4) · round(qty * price, 2) · qty * price * 1.18 · iif(docs.doc_type == 'IN', qty, -qty)"),
      h("div", { class: "expr-note" }, "Ctrl+Space — автодополнение; связанные таблицы подключаются сами."),
    );
  }

  // Живая проверка формулы на сервере через 250 мс после последней нажатой клавиши.
  _scheduleCheck(statusEl, text) {
    clearTimeout(this._checkTimer);
    if (!text || !text.trim()) {
      statusEl.textContent = "";
      statusEl.className = "expr-status";
      return;
    }
    this._checkTimer = setTimeout(async () => {
      try {
        const result = await this.api.checkExpression(this.tableName, text);
        statusEl.className = "expr-status " + (result.ok ? "ok" : "bad");
        statusEl.textContent = result.ok ? "✓ формула верна" : `✗ ${result.error}`;
      } catch {
        statusEl.textContent = "";
      }
    }, 250);
  }
}

function shortenExpression(expr) {
  if (!expr) return "";
  return expr.length > 24 ? expr.slice(0, 24) + "…" : expr;
}