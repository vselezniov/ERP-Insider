// Мобильная навигация (MobileLayout): нижние кнопки «Поля / Запрос / Результат».
// Класс переключает body[data-view], адаптирует подсказки под телефон,
// прячет предпросмотр при реальном появлении клавиатуры (visualViewport)
// и в альбоме объединяет панель вкладки «Результат» в одну верхнюю строку.

const LANDSCAPE_QUERY =
  "(pointer: coarse) and (min-width: 520px) and (max-height: 560px) and (orientation: landscape)";
const MOBILE_EMPTY_HINT =
  "Отметьте колонки во вкладке «Поля» («✓» в строки, «Σ / #» в итоги) или выберите пример:";
const MOBILE_GRID_EMPTY_HINT =
  "Отметьте «✓» у колонок во вкладке «Поля» — каждая станет столбцом запроса.";
const MOBILE_DIMS_HINT =
  "Чтобы посчитать итоги по группам, добавьте показатель кнопкой «Σ» или «#» во вкладке «Поля».";
const MOBILE_HELP_ITEMS = [
  "<b>Во вкладке «Поля»:</b> <b>✓</b> добавляет колонку в строки (или в группировку, если есть итоги); <b>Σ / #</b> добавляет итог; <b>⊳</b> добавляет фильтр.",
  "<b>Во вкладке «Запрос»:</b> зелёный край — строки и группировка, синий — итоги, фиолетовый — вычисляемые формулы. В примерах карточки свёрнуты; нажатие раскрывает настройки.",
  "<b>Точность и свой SQL:</b> показатели из разных таблиц считаются раздельными подзапросами без двойного счёта. Во вкладке <b>Результат → SQL</b> можно выполнить свой <code>SELECT</code>.",
];
const TEXT_INPUT_SELECTOR =
  '#fieldsPane input:not([type="checkbox"]), #queryPane input:not([type="checkbox"]), #queryPane textarea';

class MobileLayout {
  constructor(app) {
    this.app = app;
    this.buttons = [...document.querySelectorAll("#mobileNav button")];
    this.landscapeMedia = window.matchMedia(LANDSCAPE_QUERY);
    this._kbBaseline = 0;
  }

  init() {
    this.buttons.forEach((btn) => (btn.onclick = () => this.show(btn.dataset.view)));
    MOBILE_MEDIA.addEventListener("change", () => {
      if (!isMobileView()) $("#presetSheet")?.close();
      this._syncEmptyHint();
      this._syncQueryHints();
      this._syncHelpText();
      this._syncKeyboard?.();
      this._syncLandscapeResultBar();
    });
    this.landscapeMedia.addEventListener("change", () => {
      this._kbBaseline = 0;
      this._syncKeyboard?.();
      this._syncLandscapeResultBar();
    });
    $("#tabs")?.addEventListener("click", () => this._syncLandscapeResultBar());

    this._watch("#gridBox", { childList: true, subtree: true }, () => {
      this._count("query", $("#gridBox").querySelectorAll(".qcol").length);
      this._syncQueryHints();
    });
    this._watch("#tab-result", { childList: true, subtree: true }, () => {
      this._syncLandscapeResultBar();
      const countEl = $("#tab-result .result-stats b") || $("#tabs > .result-stats b");
      this._count("result", countEl?.textContent);
      this._syncEmptyHint();
    });
    // Тап по таблице на схеме раскрывает её в палитре: переходим туда.
    $("#map").addEventListener("click", (ev) => {
      if (!ev.target.closest(".node")) return;
      this.show("fields");
      const open = [...this.app.state.openTables].filter((name) => !name.startsWith("__")).pop();
      document.getElementById("pal-" + open)?.scrollIntoView({ block: "nearest" });
    });
    // Тап мимо открытой памятки только закрывает её (захват: раньше кнопок под ней).
    document.addEventListener("click", (ev) => this._closeHelpOutside(ev), true);
    this._watchKeyboardViewport();
    this._syncHelpText();
    this.show("fields");
  }

  _watchKeyboardViewport() {
    const viewportHeight = () => window.visualViewport?.height || window.innerHeight;
    const syncKeyboard = () => {
      if (!isMobileView() || document.body.dataset.view === "result") {
        document.body.classList.remove("kb-typing");
        return;
      }
      const inText = Boolean(document.activeElement?.matches?.(TEXT_INPUT_SELECTOR));
      const curH = viewportHeight();
      if (!inText) {
        this._kbBaseline = curH;
        document.body.classList.remove("kb-typing");
        return;
      }
      if (!this._kbBaseline) this._kbBaseline = curH;
      document.body.classList.toggle("kb-typing", this._kbBaseline - curH > 110);
    };

    this._syncKeyboard = syncKeyboard;
    document.addEventListener("focusin", (ev) => {
      if (!isMobileView() || !ev.target.matches?.(TEXT_INPUT_SELECTOR)) return;
      if (!this._kbBaseline) this._kbBaseline = viewportHeight();
      setTimeout(syncKeyboard, 150);
    });
    document.addEventListener("focusout", () => {
      setTimeout(syncKeyboard, 80);
    });
    window.visualViewport?.addEventListener("resize", syncKeyboard);
  }

  _closeHelpOutside(ev) {
    const box = $("#helpBox");
    if (!isMobileView() || getComputedStyle(box).display === "none") return;
    if (box.contains(ev.target) || ev.target.closest("#helpBtn")) return;
    ev.preventDefault();
    ev.stopPropagation();
    $("#helpClose")?.click();
  }

  show(view) {
    if (view === "result" && document.activeElement?.matches?.(TEXT_INPUT_SELECTOR)) {
      document.activeElement.blur();
    }
    document.body.dataset.view = view;
    this.buttons.forEach((btn) => btn.classList.toggle("on", btn.dataset.view === view));
    this._syncKeyboard?.();
    this._syncLandscapeResultBar();
  }

  // В альбоме на вкладке «Результат» при свёрнутой карте переносим .result-stats в верхнюю строку #tabs;
  // при раскрытой карте .result-stats остаётся под правой таблицей, как на «Полях» и «Запросе».
  _syncLandscapeResultBar() {
    const tabs = $("#tabs");
    const resultTab = $("#tab-result");
    if (!tabs || !resultTab) return;

    const wantInTabs =
      this.landscapeMedia.matches &&
      document.body.dataset.view === "result" &&
      resultTab.classList.contains("on") &&
      this.app.map.collapsed;

    const statsInTabs = tabs.querySelector(":scope > .result-stats");
    const statsInTab = resultTab.querySelector(":scope > .result-stats");

    if (wantInTabs) {
      if (!resultTab.querySelector(".scroll")) {
        statsInTabs?.remove();
        return;
      }
      if (statsInTab) {
        statsInTabs?.remove();
        tabs.append(statsInTab);
      }
    } else if (statsInTabs) {
      if (resultTab.querySelector(".scroll") && !statsInTab) resultTab.append(statsInTabs);
      else statsInTabs.remove();
    }
  }

  _watch(selector, options, update) {
    new MutationObserver(update).observe($(selector), options);
    update();
  }

  _count(view, value) {
    const btn = this.buttons.find((b) => b.dataset.view === view);
    btn.textContent = value ? `${btn.dataset.title} · ${value}` : btn.dataset.title;
  }

  _swapText(el, mobileText) {
    if (!el || !el.textContent.trim()) return;
    if (!el.dataset.desktopText) el.dataset.desktopText = el.textContent;
    const nextText = isMobileView() ? mobileText : el.dataset.desktopText;
    if (el.textContent !== nextText) el.textContent = nextText;
  }

  _syncEmptyHint() {
    this._swapText($("#tab-result .empty-cta .hint"), MOBILE_EMPTY_HINT);
  }

  _syncQueryHints() {
    this._swapText($("#gridBox > p.hint"), MOBILE_GRID_EMPTY_HINT);
    this._swapText($("#dimsHint"), MOBILE_DIMS_HINT);
  }

  _syncHelpText() {
    const items = document.querySelectorAll("#helpBox .help-list li");
    items.forEach((li, i) => {
      if (!li.dataset.desktopHtml) li.dataset.desktopHtml = li.innerHTML;
      const mobileHtml = MOBILE_HELP_ITEMS[i];
      if (!mobileHtml) return;
      const nextHtml = isMobileView() ? mobileHtml : li.dataset.desktopHtml;
      if (li.innerHTML !== nextHtml) li.innerHTML = nextHtml;
    });
  }
}

new MobileLayout(app).init();