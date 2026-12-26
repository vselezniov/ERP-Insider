// Мобильная навигация (MobileLayout): нижние кнопки «Поля / Запрос / Результат».
// Класс переключает body[data-view], адаптирует подсказки под телефон,
// прячет предпросмотр на время набора текста и в альбоме объединяет панель
// вкладки «Результат» в одну верхнюю строку.

const MOBILE_QUERY = "(max-width: 720px), (pointer: coarse) and (max-height: 500px)";
const LANDSCAPE_QUERY =
  "(pointer: coarse) and (min-width: 520px) and (max-height: 500px) and (orientation: landscape)";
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
    this.mobileMedia = window.matchMedia(MOBILE_QUERY);
    this.landscapeMedia = window.matchMedia(LANDSCAPE_QUERY);
  }

  init() {
    this.buttons.forEach((btn) => (btn.onclick = () => this.show(btn.dataset.view)));
    this.mobileMedia.addEventListener("change", () => {
      this._syncEmptyHint();
      this._syncQueryHints();
      this._syncHelpText();
      this._syncLandscapeResultBar();
    });
    this.landscapeMedia.addEventListener("change", () => this._syncLandscapeResultBar());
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
    this._watchKeyboardFocus();
    this._syncHelpText();
    this.show("fields");
  }

  _watchKeyboardFocus() {
    document.addEventListener("focusin", (ev) => {
      if (this.mobileMedia.matches && ev.target.matches?.(TEXT_INPUT_SELECTOR)) {
        document.body.classList.add("kb-typing");
      }
    });
    document.addEventListener("focusout", () => {
      setTimeout(() => {
        const active = document.activeElement;
        if (!this.mobileMedia.matches || !active?.matches?.(TEXT_INPUT_SELECTOR)) {
          document.body.classList.remove("kb-typing");
        }
      }, 60);
    });
  }

  _closeHelpOutside(ev) {
    const box = $("#helpBox");
    if (!this.mobileMedia.matches || getComputedStyle(box).display === "none") return;
    if (box.contains(ev.target) || ev.target.closest("#helpBtn")) return;
    ev.preventDefault();
    ev.stopPropagation();
    $("#helpClose")?.click();
  }

  show(view) {
    // Над «Полями» и «Запросом» вкладки скрыты, поэтому там всегда выборка.
    if (view !== "result") $('#tabs [data-tab="result"]')?.click();
    document.body.dataset.view = view;
    this.buttons.forEach((btn) => btn.classList.toggle("on", btn.dataset.view === view));
    this._syncLandscapeResultBar();
  }

  // В альбоме на вкладке «Результат» переносим статистику и «↗ Ссылка / ↓ CSV» в верхнюю строку #tabs.
  _syncLandscapeResultBar() {
    const tabs = $("#tabs");
    const resultTab = $("#tab-result");
    if (!tabs || !resultTab) return;

    const wantInTabs =
      this.landscapeMedia.matches &&
      document.body.dataset.view === "result" &&
      resultTab.classList.contains("on");

    const statsInTabs = tabs.querySelector(":scope > .result-stats");
    const statsInTab = resultTab.querySelector(":scope > .result-stats");

    if (wantInTabs) {
      if (!resultTab.querySelector(".scroll")) {
        statsInTabs?.remove();
        return;
      }
      if (statsInTab) {
        statsInTabs?.remove();
        const mapBtn = $("#mapToggleBtn");
        if (mapBtn) mapBtn.before(statsInTab);
        else tabs.append(statsInTab);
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
    const nextText = this.mobileMedia.matches ? mobileText : el.dataset.desktopText;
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
      const nextHtml = this.mobileMedia.matches ? mobileHtml : li.dataset.desktopHtml;
      if (li.innerHTML !== nextHtml) li.innerHTML = nextHtml;
    });
  }
}

new MobileLayout(app).init();