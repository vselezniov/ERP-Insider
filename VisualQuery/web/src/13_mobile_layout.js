// Мобильная навигация (MobileLayout): нижние кнопки «Поля / Запрос / Результат».
// Класс только переключает body[data-view] и адаптирует подсказку пустого экрана;
// всё остальное делает mobile.css, поэтому десктопная версия остаётся нетронутой.

const MOBILE_QUERY = "(max-width: 720px), (pointer: coarse) and (max-height: 500px)";
const MOBILE_EMPTY_HINT =
  "Отметьте колонки во вкладке «Поля» («✓» в строки, «Σ / #» в итоги) или выберите пример:";

class MobileLayout {
  constructor(app) {
    this.app = app;
    this.buttons = [...document.querySelectorAll("#mobileNav button")];
    this.mobileMedia = window.matchMedia(MOBILE_QUERY);
  }

  init() {
    this.buttons.forEach((btn) => (btn.onclick = () => this.show(btn.dataset.view)));
    this.mobileMedia.addEventListener("change", () => this._syncEmptyHint());
    this._watch("#gridBox", () => this._count("query", $("#gridBox").querySelectorAll(".qcol").length));
    this._watch("#tab-result", () => {
      this._count("result", $("#tab-result .result-stats b")?.textContent);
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
    this.show("fields");
  }

  _closeHelpOutside(ev) {
    const box = $("#helpBox");
    if (!this.mobileMedia.matches || getComputedStyle(box).display === "none") return;
    if (box.contains(ev.target) || ev.target.closest("#helpBtn")) return;
    ev.preventDefault();
    ev.stopPropagation();
    box.querySelector("button").click();
  }

  show(view) {
    // Над «Полями» и «Запросом» вкладки скрыты, поэтому там всегда выборка.
    if (view !== "result") $('#tabs [data-tab="result"]')?.click();
    document.body.dataset.view = view;
    this.buttons.forEach((btn) => btn.classList.toggle("on", btn.dataset.view === view));
  }

  _watch(selector, update) {
    new MutationObserver(update).observe($(selector), { childList: true, subtree: true });
    update();
  }

  _count(view, value) {
    const btn = this.buttons.find((b) => b.dataset.view === view);
    btn.textContent = value ? `${btn.dataset.title} · ${value}` : btn.dataset.title;
  }

  _syncEmptyHint() {
    const hint = $("#tab-result .empty-cta .hint");
    if (!hint) return;
    if (!hint.dataset.desktopText) hint.dataset.desktopText = hint.textContent;
    const nextText = this.mobileMedia.matches ? MOBILE_EMPTY_HINT : hint.dataset.desktopText;
    if (hint.textContent !== nextText) hint.textContent = nextText;
  }
}

new MobileLayout(app).init();