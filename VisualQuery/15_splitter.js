// Ручка между выборкой и панелью под ней (Splitter), только для телефона в портрете.
// Тянуть можно лишь за ручку, поэтому прокрутка таблицы и списков не мешает.
// Тап по ручке схлопывает выборку и возвращает прежнюю высоту.
// Здесь только жесты: высота лежит в --result-size, вид задаёт mobile.css.

const SPLIT = { def: 46, collapseBelow: 14, max: 80, tapSlop: 6, key: "vq-result-size" };

class Splitter {
  constructor(pane) {
    this.pane = pane;
    this.main = pane.parentElement;
    this.handle = h("button", { id: "splitter", "aria-label": "Высота выборки: потяните или коснитесь" });
    this.size = SPLIT.def; // проценты высоты main; 0 = схлопнуто
    this.last = SPLIT.def; // к чему вернуться после тапа
  }

  init() {
    this.pane.after(this.handle);
    this.handle.addEventListener("pointerdown", (ev) => this._start(ev));
    this.handle.addEventListener("pointermove", (ev) => this._move(ev));
    this.handle.addEventListener("pointerup", () => this._end());
    this.handle.addEventListener("pointercancel", () => (this.drag = null));
    let saved = NaN;
    try {
      saved = parseFloat(localStorage.getItem(SPLIT.key));
    } catch {
      /* приватный режим: просто не запоминаем */
    }
    this.apply(Number.isFinite(saved) ? saved : SPLIT.def);
  }

  apply(size) {
    this.size = size < SPLIT.collapseBelow ? 0 : Math.min(size, SPLIT.max);
    if (this.size) this.last = this.size;
    document.body.style.setProperty("--result-size", this.size + "%");
    document.body.classList.toggle("result-collapsed", !this.size);
  }

  _start(ev) {
    this.handle.setPointerCapture(ev.pointerId);
    this.drag = { y: ev.clientY, size: this.size, moved: false };
  }

  _move(ev) {
    if (!this.drag) return;
    const dy = ev.clientY - this.drag.y;
    this.drag.moved ||= Math.abs(dy) > SPLIT.tapSlop;
    if (this.drag.moved) this.apply(this.drag.size + (dy / this.main.clientHeight) * 100);
  }

  _end() {
    if (!this.drag) return;
    if (!this.drag.moved) this.apply(this.size ? 0 : this.last);
    this.drag = null;
    try {
      localStorage.setItem(SPLIT.key, this.size);
    } catch {
      /* см. выше */
    }
  }
}

new Splitter($("#resultPane")).init();
