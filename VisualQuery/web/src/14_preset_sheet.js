// Список примеров для телефона (PresetSheet): выезжающая снизу панель.
// Пункты берутся из <select id="presets">, выбор отдаётся ему же событием change,
// поэтому логика примеров остаётся в одном месте. Вид задаёт mobile.css.

class PresetSheet {
  constructor(select) {
    this.select = select;
    this.dialog = h("dialog", { id: "presetSheet" });
  }

  init() {
    this.select.before(h("button", { id: "presetBtn", onclick: () => this.open() }, "Примеры ▴"));
    // Тап по затемнению вокруг панели закрывает её.
    this.dialog.addEventListener("click", (ev) => ev.target === this.dialog && this.dialog.close());
    document.body.append(this.dialog);
  }

  open() {
    const groups = [...this.select.querySelectorAll("optgroup")];
    // Группа: цветной заголовок и общий список с разделителями.
    const items = groups.map((group) =>
      h(
        "div",
        {},
        h("h3", {}, group.label),
        h(
          "div",
          { class: "sheet-list" },
          [...group.children].map((opt) => h("button", { onclick: () => this.pick(opt.value) }, opt.textContent)),
        ),
      ),
    );
    const head = h(
      "div",
      { class: "sheet-head" },
      h("b", {}, "Примеры"),
      h("button", { "aria-label": "Закрыть", onclick: () => this.dialog.close() }, "✕"),
    );
    this.dialog.replaceChildren(head, h("div", {}, items));
    this.dialog.showModal();
  }

  pick(value) {
    this.dialog.close();
    this.select.value = value;
    this.select.dispatchEvent(new Event("change"));
  }
}

new PresetSheet($("#presets")).init();
