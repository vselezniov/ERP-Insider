// Мобильная навигация (MobileLayout): нижние кнопки «Поля / Запрос / Результат».
// Отвечает только за то, чего нельзя сделать чистым CSS: переключение экранов,
// отслеживание клавиатуры через visualViewport, счётчики кнопок, закрытие
// памятки тапом мимо и закрытие шторки примеров при выходе на широкий экран.

const LANDSCAPE_QUERY =
  "(pointer: coarse) and (min-width: 520px) and (max-height: 560px) and (orientation: landscape)";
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
      this._syncKeyboard?.();
    });
    this.landscapeMedia.addEventListener("change", () => {
      this._kbBaseline = 0;
      this._syncKeyboard?.();
    });

    this._watch("#gridBox", { childList: true, subtree: true }, () => {
      this._count("query", $("#gridBox").querySelectorAll(".qcol").length);
    });
    this._watch("#tab-result", { childList: true, subtree: true }, () => {
      this._count("result", $("#tab-result .result-stats b")?.textContent);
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
    if (!isMobileView() || !box.classList.contains("is-open")) return;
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
  }

  _watch(selector, options, update) {
    new MutationObserver(update).observe($(selector), options);
    update();
  }

  _count(view, value) {
    const btn = this.buttons.find((b) => b.dataset.view === view);
    btn.textContent = value ? `${btn.dataset.title} · ${value}` : btn.dataset.title;
  }
}

new MobileLayout(app).init();