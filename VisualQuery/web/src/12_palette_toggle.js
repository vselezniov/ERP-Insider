// Раскладка: сворачивание левой палитры таблиц с сохранением выбора в браузере.

class PaletteLayout {
  constructor(mainSelector, buttonSelector) {
    this.main = document.querySelector(mainSelector);
    this.button = document.querySelector(buttonSelector);
    this.hidden = this._loadState();
  }

  _loadState() {
    try {
      return localStorage.getItem("vq-hide-palette") === "1";
    } catch {
      return false;
    }
  }

  init() {
    if (!this.main || !this.button) return;
    this.button.onclick = () => this.toggle();
    this._apply();
  }

  toggle() {
    this.hidden = !this.hidden;
    try {
      localStorage.setItem("vq-hide-palette", this.hidden ? "1" : "0");
    } catch {}
    this._apply();
  }

  _apply() {
    this.main.classList.toggle("hide-palette", this.hidden);
    this.button.textContent = this.hidden ? "▸ Таблицы" : "☰ Таблицы";
    this.button.title = this.hidden ? "Показать список таблиц и колонок" : "Скрыть список таблиц и колонок";
    this.button.classList.toggle("active", !this.hidden);
    this.button.setAttribute("aria-expanded", String(!this.hidden));
  }
}

new PaletteLayout("main", "#paletteBtn").init();