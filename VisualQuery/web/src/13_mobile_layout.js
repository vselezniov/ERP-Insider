// Мобильная навигация (MobileLayout): нижние кнопки «Поля / Запрос / Результат».
// Класс только переключает body[data-view]; всё остальное делает mobile.css.
// Счётчики на кнопках берутся из уже нарисованной страницы (MutationObserver),
// поэтому остальные модули о мобильной версии ничего не знают.

class MobileLayout {
  constructor(app) {
    this.app = app;
    this.buttons = [...document.querySelectorAll("#mobileNav button")];
  }

  init() {
    this.buttons.forEach((btn) => (btn.onclick = () => this.show(btn.dataset.view)));
    this._watch("#gridBox", () => this._count("query", $("#gridBox").querySelectorAll(".qcol").length));
    this._watch("#tab-result", () => this._count("result", $("#tab-result .result-stats b")?.textContent));
    // Тап по таблице на схеме раскрывает её в палитре: переходим туда.
    $("#map").addEventListener("click", (ev) => {
      if (!ev.target.closest(".node")) return;
      this.show("fields");
      const open = [...this.app.state.openTables].filter((name) => !name.startsWith("__")).pop();
      document.getElementById("pal-" + open)?.scrollIntoView({ block: "nearest" });
    });
    this.show("fields");
  }

  show(view) {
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
}

new MobileLayout(app).init();
