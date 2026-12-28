// Определитель мобильного режима для модулей, которым нужна геометрия экрана
// (SVG-карта, адаптивная навигация, кнопка «Поделиться»). Пороги совпадают с mobile.css.

const MOBILE_QUERY = "(max-width: 720px), (pointer: coarse) and (max-height: 560px)";
const MOBILE_MEDIA = window.matchMedia(MOBILE_QUERY);
const isMobileView = () => MOBILE_MEDIA.matches;