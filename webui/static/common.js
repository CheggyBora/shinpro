// Общее для всех экранов нового вида: связь с программой, построение
// элементов (только textContent — номер машины или имя не «ломают»
// страницу), окна, подсказки, тема «День / Ночь».
'use strict';

const PARAMS = new URLSearchParams(location.hash.slice(1));
const TOKEN = PARAMS.get('token') || '';

// --- Окно поверх страницы (решение владельца 02.12.2026) ----------------------------
// Карточка клиента и «Всё по машине» из наряда открываются окном, а не
// переходом на другую страницу: та же страница в рамке (#embed=1) — видно
// только её окно; закрыли окно — рамка закрылась, наряд на месте
const EMBED = PARAMS.get('embed') === '1';
if (EMBED) document.documentElement.classList.add('embed');
let lastToast = null;
function embedClosed() {
  // «Сохранено» рамка показать уже не успеет — подсказку покажет страница под ней
  const said = lastToast && Date.now() - lastToast.at < 1500 ? lastToast : null;
  try { parent.postMessage({zaezd: 'close', said}, location.origin); } catch (e) { /* не в рамке */ }
}
// Окно страницы в рамке спрятали — закрыть рамку. Прячут и на миг, пока
// грузится следующее окно, — поэтому ждём, чтобы программа ответила
function embedWatch(el) {
  if (!EMBED || !el) return;
  const check = () => {
    if (!el.hidden) return;
    if (wins.busy) { setTimeout(check, 40); return; }
    embedClosed();
  };
  new MutationObserver(() => { if (el.hidden) setTimeout(check, 40); }).observe(el, {attributes: true, attributeFilter: ['hidden']});
}
// Открыть в рамке окно страницы; не открылось — рамка не остаётся пустой
async function embedOpen(opening) {
  embedWatch($('modal'));
  await opening;
  if (EMBED && $('modal').hidden) embedClosed();
}
// Переход со страницы в рамке: в наряды — во всём окне, остальное — в той же рамке
function nav(url) {
  if (EMBED && url.startsWith('/orders')) { top.location.href = url; return; }
  location.href = EMBED ? url + `&embed=1&theme=${document.documentElement.dataset.theme || 'light'}` : url;
}
function framePopup(path, params, onClose) {
  const back = h('div', {class: 'frame-back loading'});
  const frame = h('iframe', {class: 'frame-win', title: 'Окно', src: `${path}#token=${encodeURIComponent(TOKEN)}&embed=1&theme=${document.documentElement.dataset.theme || 'light'}&${params || ''}`});
  frame.addEventListener('load', () => { back.classList.remove('loading'); frame.contentWindow.focus(); });
  back.append(frame);
  document.body.append(back);
  const done = () => {
    window.removeEventListener('message', onMsg);
    back.remove();
    if (onClose) onClose();
  };
  const onMsg = (e) => {
    if (e.source !== frame.contentWindow || e.origin !== location.origin || !e.data || e.data.zaezd !== 'close') return;
    done();
    if (e.data.said) toast(e.data.said.text, e.data.said.error);
  };
  window.addEventListener('message', onMsg);
  return done;
}

// Название в кавычках, если своих нет: «Ромашка», но ООО «Ромашка»
const qn = (name) => (/[«»"]/.test(name || '') ? name : `«${name}»`);
function localGet(key) { try { return localStorage.getItem('rif.' + key); } catch (e) { return null; } }
function localSet(key, value) { try { localStorage.setItem('rif.' + key, value); } catch (e) { /* без хранилища — не страшно */ } }

// --- Тема: дневная и ночная смена ---------------------------------------
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme === 'dark' ? 'dark' : 'light';
  const button = document.getElementById('themeBtn');
  if (button) {
    button.textContent = theme === 'dark' ? 'Ночь' : 'День';
    button.setAttribute('aria-label', theme === 'dark' ? 'Ночная тема, включить дневную' : 'Дневная тема, включить ночную');
  }
}
const startTheme = () => PARAMS.get('theme') || localGet('theme') || 'light';
applyTheme(startTheme());
function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  localSet('theme', next);
  applyTheme(next);
}
// Другое окно (график) сменило тему — и здесь
window.addEventListener('storage', (e) => { if (e.key === 'rif.theme') applyTheme(e.newValue); });

// --- Пульс: программа живёт, пока открыта хоть одна страница ---------------
const PAGE_ID = Math.random().toString(36).slice(2, 12);
function ping() {
  if (!TOKEN) return;
  // Вышла новая версия — полоска «Обновить» появляется сама, раздел менять не надо
  fetch(`/api/ping?page=${PAGE_ID}`, {headers: {'X-Token': TOKEN}}).then((r) => r.json())
    .then((d) => { if (d.update) drawUpdateStrip(d.update); drawCarStrip(d.car); }).catch(() => {});
}
ping();
setInterval(ping, 5000);
// Программа только что запущена — о новой версии скажет через пару секунд
for (const wait of [2000, 5000, 9000]) setTimeout(ping, wait);
window.addEventListener('pagehide', () => {
  try { navigator.sendBeacon(`/bye?t=${encodeURIComponent(TOKEN)}&page=${PAGE_ID}`); } catch (e) { /* не страшно */ }
});
window.addEventListener('pageshow', ping);

// --- Связь с программой --------------------------------------------------
async function api(method, path, body) {
  const from = wins.cur;
  let res, data = {};
  wins.busy += 1;
  try {
    res = await fetch(path, {
      method, headers: {'X-Token': TOKEN, 'Content-Type': 'application/json'},
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    try { data = await res.json(); } catch (e) { /* пустой ответ */ }
  } finally { wins.busy -= 1; }
  if (!res.ok) {
    if (method !== 'GET') retryWindow();
    throw new Error(data.error || 'Не получилось');
  }
  // Форму уже отправили — «назад» к ней не возвращаем: нажали бы второй раз
  if (method !== 'GET') { wins.retry = false; if (from) from.sent = true; }
  return data;
}

// --- Элементы ------------------------------------------------------------
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid !== null && kid !== undefined && kid !== false)
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}
const $ = (id) => document.getElementById(id);

// --- Подсказки с умным поиском (02.12.2026) ---------------------------------
// Ищет и латиницей, и по-русски: «той» → Toyota, «камри» → Camry, «Х5»
// русскими буквами → X5. items() — [{value, hint}], hint — русские написания
// через запятую. Выбранное вписывается как value (как в справочнике)
const LOOKALIKE = {'а': 'a', 'в': 'b', 'е': 'e', 'к': 'k', 'м': 'm', 'н': 'h', 'о': 'o', 'р': 'p', 'с': 'c',
  'т': 't', 'у': 'y', 'х': 'x'};
const plainKey = (s) => String(s || '').toLowerCase().replace(/ё/g, 'е').replace(/[^0-9a-zа-я]/g, '');
const foldKey = (s) => plainKey(s).replace(/[авекмнорстух]/g, (ch) => LOOKALIKE[ch]);
function suggestMatch(item, q) {
  if (!q) return 2;
  const p = plainKey(q), f = foldKey(q);
  if (!p) return 2;
  const keys = [plainKey(item.value), foldKey(item.value),
    ...String(item.hint || '').split(',').map(plainKey).filter(Boolean)];
  if (keys.some((k) => k.startsWith(p) || k.startsWith(f))) return 0;
  if (keys.some((k) => k.includes(p) || (f.length > 1 && k.includes(f)))) return 1;
  return -1;
}
function suggest(input, items, limit) {
  limit = limit || 8;
  const box = h('div', {class: 'suggest', hidden: true, role: 'listbox'});
  document.body.append(box);
  let shown = [], active = -1;
  const place = () => {
    const r = input.getBoundingClientRect();
    box.style.left = r.left + 'px';
    box.style.top = (r.bottom + 4) + 'px';
    box.style.width = Math.max(r.width, 220) + 'px';
  };
  const close = () => { box.hidden = true; active = -1; };
  const pick = (item) => {
    input.value = item.value;
    close();
    input.dispatchEvent(new Event('input', {bubbles: true}));
    input.dispatchEvent(new Event('change', {bubbles: true}));
  };
  const draw = () => {
    const q = input.value.trim();
    const all = (typeof items === 'function' ? items() : items) || [];
    shown = all.map((item, i) => [suggestMatch(item, q), i, item]).filter(([s]) => s >= 0)
      .sort((a, b) => a[0] - b[0] || a[1] - b[1]).slice(0, limit).map(([, , item]) => item);
    // Вписано ровно то, что в списке, — подсказывать нечего
    if (!shown.length || (shown.length === 1 && plainKey(shown[0].value) === plainKey(q))) { close(); return; }
    active = Math.min(active, shown.length - 1);
    box.replaceChildren(...shown.map((item, i) => h('button', {type: 'button', class: 'suggest-row' + (i === active ? ' on' : ''),
      role: 'option', tabindex: '-1', onmousedown: (e) => { e.preventDefault(); pick(item); }},
    h('b', {}, item.value), item.hint ? h('span', {}, item.hint.split(',')[0]) : null)));
    place();
    box.hidden = false;
  };
  input.setAttribute('autocomplete', 'off');
  input.addEventListener('input', (e) => { if (e.isTrusted) { active = -1; draw(); } });
  input.addEventListener('focus', draw);
  input.addEventListener('blur', () => setTimeout(close, 120));
  input.addEventListener('keydown', (e) => {
    if (box.hidden) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      active = (active + (e.key === 'ArrowDown' ? 1 : -1) + shown.length) % shown.length;
      draw();
    } else if (e.key === 'Enter' && active >= 0) {
      e.preventDefault();
      pick(shown[active]);
    } else if (e.key === 'Escape') {
      e.stopPropagation();
      close();
    }
  });
  window.addEventListener('resize', () => { if (!box.hidden) place(); });
  document.addEventListener('scroll', () => { if (!box.hidden) place(); }, true);
  // Окно закрыли — подсказка не должна висеть
  new MutationObserver(() => { if (!input.isConnected) { box.remove(); } }).observe(document.body, {childList: true, subtree: true});
  return {refresh: () => { if (document.activeElement === input) draw(); }};
}
const money = (v) => Math.round(v).toLocaleString('ru-RU') + ' ₽';

let toastTimer = null;
function toast(text, error) {
  lastToast = {text, error, at: Date.now()};
  const el = $('toast');
  el.textContent = text;
  el.className = 'toast' + (error ? ' err' : '');
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, error ? 6000 : 3000);
}
async function act(fn) {
  try { return await fn(); } catch (e) { toast(e.message, true); return null; }
}

// Действие с деньгами — под ПИНом администратора (04.12.2026). Окошко своё,
// поверх всего: то, что вписали под ним, остаётся на месте
async function moneyApi(method, path, body) {
  if (!(await api('GET', '/api/cash/pin')).need) return api(method, path, body);
  let wrong = '';
  for (;;) {
    const pin = await askPin(wrong);
    if (!pin) { retryWindow(); return null; }
    try { return await api(method, path, {...body, pin}); } catch (e) {
      if (!/ПИН/.test(e.message)) throw e;
      wrong = e.message;
    }
  }
}
function askPin(wrong) {
  return new Promise((resolve) => {
    const was = document.activeElement;
    // Цифры ПИНа — не «ушли из окна»: к чему возвращаться, помним
    const left = wins.left, retry = wins.retry;
    const input = h('input', {class: 'field', type: 'password', inputmode: 'numeric', maxlength: 12, autocomplete: 'off', 'aria-label': 'ПИН администратора'});
    const done = (value) => { back.remove(); wins.left = left; wins.retry = retry; if (was && was.isConnected) was.focus(); resolve(value); };
    const back = h('div', {class: 'modal-back pin-back', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'ПИН администратора',
      // Esc и Enter — этому окошку, не тому, что под ним
      onkeydown: (e) => { e.stopPropagation(); if (e.key === 'Escape') done(null); }},
    h('form', {class: 'modal pin-win', autocomplete: 'off', onsubmit: (e) => { e.preventDefault(); if (input.value.trim()) done(input.value.trim()); }},
      h('div', {class: 'modal-head'}, h('h2', {}, 'ПИН администратора')),
      h('div', {class: 'modal-body'}, h('p', {class: wrong ? 'tone-bad' : 'muted', style: 'margin:0'}, wrong || 'Деньги меняет только администратор.'), input,
        h('div', {class: 'acts2'}, h('button', {type: 'button', class: 'btn lg', onclick: () => done(null)}, 'Отмена'),
          h('button', {type: 'submit', class: 'btn lg accent'}, 'Подтвердить')))));
    document.body.append(back);
    input.focus();
  });
}

// --- Окна (решение владельца 03.12.2026: «все закрытия и возвраты — чётко») ------------
// Правило одно на всю программу: закрыл окно — вернулся туда, откуда его
// открыли. Крестик, Esc, щелчок мимо и «Отмена» делают одно и то же.
// Окно открыли поверх другого — прежнее ждёт под ним, с тем, что вписали.
// back — своя функция возврата: когда прежнее окно надо показать свежим.
const wins = {cur: null, stack: [], left: [], retry: false, closed: null, busy: 0};

function stashWindow(w) {
  w.nodes = [...$('modalBody').childNodes];
  w.shown = $('modalTitle').textContent;
  w.top = [$('modalBody').scrollTop, w.box.scrollTop];
  return w;
}
function showWindow(w) {
  wins.cur = w;
  w.box.className = w.cls;
  $('modalTitle').textContent = w.shown;
  $('modalBody').replaceChildren(...w.nodes);
  $('modal').hidden = false;
  [$('modalBody').scrollTop, w.box.scrollTop] = w.top;
}
// Окно больше не покажут — сказать тому, кто ждал ответа
function dropWindows(list) {
  for (const w of list) for (const fn of w.gone.splice(0)) fn();
}
function onGone(fn) { if (wins.cur) wins.cur.gone.push(fn); }
const findWindow = (list, title) => list.map((w) => w.title).lastIndexOf(title);

function openModal(title, body, back, over) {
  const prev = $('modal').hidden ? null : wins.cur;
  if (!prev) {
    // Закрыли и сразу открыли прежнее заново (сохранили) — помним, что было под ним
    const i = findWindow(wins.left, title);
    wins.stack = i > 0 ? wins.left.slice(0, i) : [];
  } else if (over || prev.title !== title) {
    const i = over ? -1 : findWindow(wins.stack, title);
    if (i >= 0) dropWindows([...wins.stack.splice(i), prev]);
    else if (over || !prev.sent) wins.stack.push(stashWindow(prev));
    else dropWindows([prev]);
  } else dropWindows([prev]);
  wins.left = [];
  wins.retry = false;
  const box = $('modal').querySelector('.modal');
  const w = {title, back: back || null, box, cls: box.className, sent: false, gone: []};
  // Размер страница иногда задаёт сразу после открытия
  setTimeout(() => { if (wins.cur === w) w.cls = box.className; }, 0);
  wins.cur = w;
  $('modalTitle').textContent = title;
  $('modalBody').replaceChildren(...[body].flat(Infinity).filter(Boolean));
  $('modal').hidden = false;
  // Фокус — в первое поле ввода, не на кнопку: Enter не должен сам нажать
  // «Провести» или «Удалить»
  const first = $('modalBody').querySelector('input:not([type=checkbox]):not([type=radio]), select, textarea');
  if (first) first.focus();
}
// Сделали дело — закрыть всё. Кнопка «Отмена» (onclick: closeModal) — на шаг назад
function closeModal(e) {
  if (e instanceof Event) { dismissModal(); return; }
  const list = wins.cur ? [...wins.stack, stashWindow(wins.cur)] : [];
  wins.cur = null;
  wins.stack = [];
  wins.left = list;
  $('modal').hidden = true;
  dropWindows(list);
}
// Закрыли крестиком, Esc, щелчком мимо или «Отменой»: вернуться туда, откуда открыли
function dismissModal() {
  const w = wins.cur;
  if (!w) { $('modal').hidden = true; return; }
  if (w.back) { closeModal(); w.back(); return; }
  const under = wins.stack.pop();
  if (under) { showWindow(under); dropWindows([w]); return; }
  closeModal();
  wins.left = [];
  if (wins.closed) wins.closed();
}
// Сделали дело во вложенном окне — к окну, из которого его открыли
function backToParent() {
  if (wins.cur) { dismissModal(); return; }
  // Спрашивали «точно?» — окна уже закрыты, прежние помним
  const list = wins.left;
  const i = list.length - 2;
  wins.left = [];
  if (i < 0) return;
  wins.stack = list.slice(0, i);
  showWindow(list[i]);
}
// Ответили «Да», а программа отказала — вернуть окно, из которого спрашивали
function retryWindow() {
  if (!wins.retry || !$('modal').hidden || !wins.left.length) return;
  const list = wins.left;
  wins.left = [];
  wins.retry = false;
  wins.stack = list.slice(0, -1);
  showWindow(list[list.length - 1]);
}
// Щелчок мимо окна закрывает его, только если и нажали, и отпустили мимо — выделяли
// текст мышью, и окно не пропадёт — и если в окне ничего не вписали
function clickOutside(back, close) {
  let pressed = false;
  back.addEventListener('mousedown', (e) => { pressed = e.target === back; });
  back.addEventListener('click', (e) => {
    if (e.target === back && pressed && !back.querySelector('[data-typed]')) close();
  });
  back.addEventListener('input', (e) => { if (e.isTrusted && e.target.type !== 'search') e.target.dataset.typed = '1'; });
}
function setupModal() {
  const back = $('modal');
  $('modalClose').addEventListener('click', dismissModal);
  clickOutside(back, dismissModal);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !back.hidden) dismissModal(); });
  for (const name of ['pointerdown', 'keydown']) document.addEventListener(name, () => { wins.left = []; wins.retry = false; }, true);
  const theme = $('themeBtn');
  if (theme) theme.addEventListener('click', toggleTheme);
  applyTheme(startTheme());
}

// --- Шапка: разделы и направление (одинаковые на всех страницах) ------------
// --- Шапка в две строки (владелец 29.11.2026) ------------------------------------
// Сверху — название точки (из настроек, вместо «Заезд») и общие разделы.
// Ниже — «Шиномонтаж | Мойка | Магазин» и разделы выбранного направления:
// хранение и покраска только у шиномонтажа, у мойки свои, у магазина свои.
const DIRECTION_TITLES = {tire: 'Шиномонтаж', wash: 'Мойка', shop: 'Магазин'};
let navData = null;
const navState = {current: '', mode: null, onChange: null, title: null};

// Страница сообщает своё направление и что делать, когда его переключили
function drawMode(enabled, mode, onChange) {
  if (mode) navState.mode = mode;
  navState.onChange = onChange || null;
  if (navData) drawNavRows();
}

async function drawNav(current, mode) {
  navState.current = current;
  if (mode) navState.mode = mode;
  if (!navData) {
    const data = await act(() => api('GET', '/api/pages'));
    navData = data || {brand: 'Заезд', common: [], directions: []};
  }
  drawNavRows();
}

function navHref(path, mode, extra) {
  return `${path}#token=${encodeURIComponent(TOKEN)}` + (mode ? `&mode=${mode}` : '') + (extra ? `&${extra}` : '');
}

// Где мы: «Товары» магазина — это склад с отбором «Магазин»
function navCurrentKey() {
  if (navState.current === 'Склад' && PARAMS.get('direction') === 'shop') return 'Товары';
  return navState.current;
}

function navActiveDirection() {
  const dirs = navData.directions;
  const key = navCurrentKey();
  if (key === 'Магазин' || key === 'Товары') return 'shop';
  const wanted = navState.mode || localGet('mode') || 'tire';
  if (dirs.some((d) => d.key === wanted && d.key !== 'shop')) return wanted;
  const first = dirs.find((d) => d.key !== 'shop');
  return first ? first.key : (dirs[0] ? dirs[0].key : 'tire');
}

function navRow2() {
  let row = $('top2');
  if (!row) {
    row = h('div', {class: 'top2', id: 'top2'}, h('nav', {class: 'nav nav2', id: 'nav2', 'aria-label': 'Разделы направления'}));
    document.querySelector('.top').after(row);
  }
  const seg = $('mode');
  if (seg && seg.parentElement !== row) row.prepend(seg);
  return row;
}

function drawNavRows() {
  const data = navData;
  // Название точки вместо «Заезд»: в шапке и в заголовке окна
  const brand = document.querySelector('.top .brand');
  if (brand) brand.textContent = data.brand;
  if (navState.title === null) navState.title = document.title;
  document.title = navState.title.replace('Заезд', data.brand);
  const key = navCurrentKey();
  const active = navActiveDirection();
  // Верхняя строка — общее
  const link = (s, mode, extra) => h('a', {href: navHref(s.path, mode, extra), class: s.title === key || s.key === key ? 'on' : null,
    'aria-current': s.title === key || s.key === key ? 'page' : null,
    onclick: (e) => { if (s.title === key) e.preventDefault(); else if (mode) localSet('mode', mode); }}, s.title);
  const common = data.common.map((s) => link(s, null, ''));
  if (key === 'Товары') for (const a of common) if (a.textContent === 'Склад') { a.classList.remove('on'); a.removeAttribute('aria-current'); }
  fitNav($('nav'), common);
  // Нижняя строка — направление и его разделы
  const row = navRow2();
  const seg = $('mode');
  const dirs = data.directions;
  if (seg) {
    seg.hidden = dirs.length < 2;
    seg.replaceChildren(...dirs.map((d) => h('button', {type: 'button', 'data-dir': d.key, 'aria-pressed': String(d.key === active),
      onclick: () => switchDirection(d)}, d.title)));
  }
  const dir = dirs.find((d) => d.key === active) || {items: []};
  const items = dir.items.map((s) => h('a', {href: navHref(s.path, dir.key, s.extra),
    class: s.title === key || (s.key === key && key !== 'Склад') ? 'on' : null,
    'aria-current': s.title === key || (s.key === key && key !== 'Склад') ? 'page' : null,
    onclick: (e) => { if (s.title === key || (s.key === key && key !== 'Склад')) e.preventDefault(); else localSet('mode', dir.key); }}, s.title));
  $('nav2').replaceChildren(...items);
  row.hidden = !dirs.length;
  drawUpdateStrip(data.update);
  drawNewsStrip(data.news);
}

// После обновления (владелец 19.12.2026): что появилось нового. Висит, пока не
// нажмут «Посмотреть» или «Понятно»; тексты — services/whats_new.py
function drawNewsStrip(news) {
  let strip = $('news-strip');
  const top = $('top2') || document.querySelector('.top');
  if (EMBED || !news || !top || location.pathname === '/news') { if (strip) strip.remove(); return; }
  if (strip) return;
  const more = news.titles.length - 3;
  strip = h('div', {class: 'update-strip', id: 'news-strip', role: 'status'}, h('b', {}, 'Программа обновилась'),
    h('span', {class: 'muted'}, `Новое: ${news.titles.slice(0, 3).join('; ')}` + (more > 0 ? ` и ещё ${more}` : '')),
    h('button', {type: 'button', class: 'btn main', onclick: () => nav(navHref('/news'))}, 'Посмотреть'),
    h('button', {type: 'button', class: 'btn', onclick: async () => {
      if (!await act(() => api('POST', '/api/news/seen', {}))) return;
      navData.news = null;
      strip.remove();
    }}, 'Понятно'));
  top.after(strip);
}

// Новая версия программы (30.11.2026): полоска под шапкой с «Обновить»
function drawUpdateStrip(update) {
  let strip = $('update-strip');
  if (!update) { if (strip) strip.remove(); return; }
  // «Позже» прячет только эту версию: название у версий одного дня одинаковое
  if (sessionStorage.getItem('update-later') === update.id) return;
  if (strip && strip.dataset.id === update.id) return;
  if (!strip) {
    strip = h('div', {class: 'update-strip', id: 'update-strip', role: 'status'});
    ($('top2') || document.querySelector('.top')).after(strip);
  }
  strip.dataset.id = update.id;
  const go = h('button', {type: 'button', class: 'btn main', onclick: async () => {
    if (!confirm('Обновить программу сейчас? Она закроется и откроется заново через несколько секунд. Перед обновлением делается копия базы.')) return;
    go.disabled = true; go.textContent = 'Обновляем…';
    const res = await act(() => api('POST', '/api/update/install', {}));
    if (!res) { go.disabled = false; go.textContent = 'Обновить'; return; }
    strip.replaceChildren(h('b', {}, res.message));
  }}, 'Обновить');
  strip.replaceChildren(
    h('b', {}, update.title), update.note ? h('span', {class: 'muted'}, update.note) : null, go,
    h('button', {type: 'button', class: 'btn', onclick: () => { sessionStorage.setItem('update-later', update.id); strip.remove(); }}, 'Позже'));
}

// Сняли машину телефоном (03.12.2026): «Наряды» открывают её сами, остальные разделы зовут туда
function drawCarStrip(car) {
  if (EMBED) return;
  if (['/', '/orders'].includes(location.pathname)) { if (car && typeof checkArrivals === 'function') checkArrivals(); return; }
  let strip = $('car-strip');
  const top = $('top2') || document.querySelector('.top');
  if (!car || !top) { if (strip) strip.remove(); return; }
  if (strip && strip.dataset.id === String(car.id)) return;
  if (!strip) { strip = h('div', {class: 'update-strip', id: 'car-strip', role: 'status'}); top.after(strip); }
  strip.dataset.id = car.id;
  strip.replaceChildren(h('b', {}, `Машина с телефона: ${car.plate}`), h('span', {class: 'muted'}, 'ждёт наряда'),
    h('button', {type: 'button', class: 'btn main', onclick: () => nav(navHref('/orders'))}, 'Создать наряд'));
}

// Переключили направление: раздел есть и там (Наряды, Запись, Прайс) —
// остаёмся; общий раздел — остаёмся; иначе — в первый раздел направления
function switchDirection(d) {
  const key = navCurrentKey();
  const active = navActiveDirection();
  if (d.key === active) return;
  const first = d.items[0];
  if (d.key === 'shop') { location.href = navHref(first.path, null, first.extra); return; }
  localSet('mode', d.key);
  const here = d.items.some((s) => s.key === key || s.title === key);
  const common = navData.common.some((s) => s.title === key);
  if ((here || common) && active !== 'shop' && navState.onChange) {
    navState.mode = d.key;
    navState.onChange(d.key);
    drawNavRows();
    return;
  }
  if (common) { navState.mode = d.key; drawNavRows(); return; }
  location.href = navHref(first.path, d.key, first.extra);
}

// Верхняя строка не влезла — хвост под «Ещё ▾»; текущий раздел всегда на виду
function fitNav(nav, links) {
  nav.replaceChildren(...links);
  const fits = () => nav.scrollWidth <= nav.clientWidth + 1;
  if (fits()) return;
  const menu = h('div', {class: 'nav-menu', hidden: true, role: 'menu'});
  const button = h('button', {type: 'button', class: 'nav-more-btn', 'aria-haspopup': 'menu',
    onclick: (e) => { e.stopPropagation(); menu.hidden = !menu.hidden; }}, 'Ещё ▾');
  nav.append(h('div', {class: 'nav-more'}, button, menu));
  const moved = [];
  for (let i = links.length - 1; i >= 0 && !fits(); i--) {
    if (links[i].classList.contains('on')) continue;
    moved.unshift(links[i]);
    links[i].remove();
  }
  menu.replaceChildren(...moved);
  if (moved.some((a) => a.classList.contains('on'))) button.classList.add('on');
}
document.addEventListener('click', () => { for (const m of document.querySelectorAll('.nav-menu')) m.hidden = true; });

// Вопрос «да / нет» в своём окне (вместо системного confirm). «Нет» — вернуться
// к окну, из которого спросили, со всем, что в нём вписано
function confirmModal(title, text, okText, danger) {
  return new Promise((resolve) => {
    let done = false;
    const finish = (value) => {
      if (done) return;
      done = true;
      if (value) {
        wins.cur.gone = [];
        closeModal();
        wins.left.pop();
        wins.retry = true;
      }
      resolve(value);
    };
    $('modal').querySelector('.modal').className = 'modal';
    openModal(title, [h('p', {style: 'margin:0 0 6px'}, text),
      h('div', {class: 'acts2'},
        h('button', {type: 'button', class: 'btn lg', onclick: dismissModal}, 'Нет'),
        h('button', {type: 'button', class: 'btn lg ' + (danger ? 'danger' : 'accent'), onclick: () => finish(true)}, okText))], null, true);
    onGone(() => finish(false));
  });
}
const DAY_NAMES = ['понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье'];


// --- Быстрые кнопки (решение владельца 02.12.2026) ------------------------------
// «Забрать на покраску»: номер и размер — из наряда, количество — кнопками
// 1·2·3·4, «Отправить» — задача в своём разделе календаря и Telegram тем, кто
// отмечен у раздела. Кнопки настраивают: Настройки → Telegram → «Быстрые кнопки»
function quickDialog(button, ctx, onDone) {
  ctx = ctx || {};
  const asks = new Set(button.ask || []);
  const plate = h('input', {class: 'field', value: ctx.plate || '', maxlength: 15, placeholder: 'А123ВС77', 'aria-label': 'Номер машины',
    style: 'text-transform:uppercase;font-weight:700'});
  const size = h('input', {class: 'field', value: ctx.size || '', maxlength: 40, placeholder: 'R17 или 225/45 R17', 'aria-label': 'Размер'});
  // Номер из машин в цеху — размер подставится сам
  if (ctx.cars && ctx.cars.length) {
    suggest(plate, ctx.cars.map((c) => ({value: c.plate, hint: [c.size, c.title].filter(Boolean).join(' · ')})));
    plate.addEventListener('change', () => {
      const car = ctx.cars.find((c) => c.plate === plate.value.trim().toUpperCase());
      if (car && !size.value.trim()) size.value = car.size || '';
    });
  }
  let qty = '';
  const other = h('input', {class: 'field qk-other', inputmode: 'numeric', maxlength: 2, placeholder: 'другое', 'aria-label': 'Другое количество'});
  const qtyBox = h('div', {class: 'seg qk-qty', role: 'group', 'aria-label': 'Количество'});
  const drawQty = () => qtyBox.replaceChildren(...['1', '2', '3', '4'].map((n) => h('button', {type: 'button',
    'aria-pressed': String(qty === n), onclick: () => { qty = qty === n ? '' : n; other.value = ''; drawQty(); }}, n)), other);
  other.addEventListener('input', () => { qty = other.value.replace(/\D/g, ''); drawQty(); other.focus(); });
  drawQty();
  const note = h('input', {class: 'field', maxlength: 300, placeholder: 'Можно не писать', 'aria-label': 'Комментарий'});
  const send = h('button', {type: 'submit', class: 'btn lg accent wide'}, 'Отправить');
  const form = h('form', {class: 'form qk-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    send.disabled = true;
    const res = await act(() => api('POST', '/api/quick', {id: button.id, mode: ctx.mode || 'tire',
      plate: plate.value, size: size.value, qty, note: note.value}));
    send.disabled = false;
    if (!res) return;
    closeModal();
    toast(res.message);
    if (onDone) onDone(res);
  }},
  asks.has('plate') ? [h('label', {}, 'Машина'), plate] : null,
  asks.has('size') ? [h('label', {}, 'Размер'), size] : null,
  asks.has('qty') ? [h('label', {}, 'Сколько'), qtyBox] : null,
  asks.has('note') ? [h('label', {}, 'Комментарий'), note] : null,
  h('p', {class: 'muted small full', style: 'margin:0'}, `Задача — в «${button.section_title || 'календарь'}» на сегодня, в Telegram — тем, кто отмечен у этого раздела.`),
  h('div', {class: 'full'}, send));
  openModal(button.title, form);
  const first = asks.has('plate') && !plate.value ? plate : asks.has('size') && !size.value ? size : null;
  if (first) first.focus(); else send.focus();
}

// --- Звук (решение владельца 03.12.2026): своя запись на «Зарплата за смену» -----
// Файл лежит рядом со страницами (webui/static); не сыграл — скажет голосом Windows
function playSound(file, fallbackText) {
  try {
    const audio = new Audio(file);
    audio.play().catch(() => { if (fallbackText) say(fallbackText); });
  } catch (e) { if (fallbackText) say(fallbackText); }
}

// --- Голос Windows: запасной путь, если звук не сыграл -------------------------
// Голос Windows через браузер — без интернета; русского голоса нет — скажет как сможет
function say(text) {
  try {
    const synth = window.speechSynthesis;
    if (!synth) return;
    let done = false;
    const speak = () => {
      if (done) return;
      done = true;
      const u = new SpeechSynthesisUtterance(text);
      u.lang = 'ru-RU';
      const voice = synth.getVoices().find((v) => /^ru/i.test(v.lang));
      if (voice) u.voice = voice;
      u.rate = 1;
      u.pitch = 1.1;
      synth.cancel();
      synth.speak(u);
    };
    // Голоса подгружаются не сразу — первый раз подождём их
    if (synth.getVoices().length) speak();
    else { synth.addEventListener('voiceschanged', speak, {once: true}); setTimeout(speak, 400); }
  } catch (e) { /* без голоса — не страшно */ }
}
