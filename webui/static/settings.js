// Раздел «Настройки» в новом виде. Раскладка — как в старом окне: вход по
// ПИН, слева разделы двумя группами («Эта точка», «Программа и связь»),
// справа выбранный раздел; снизу «Сохранить» для полей, которые в старом окне
// ждали этой кнопки. Галочки и списки сохраняются сразу. Выключено — не видно.
'use strict';

const NEED_PIN = 'Введите ПИН администратора';
const FORM_PAGES = ['company', 'shift', 'print', 'sync', 'verify', 'tire_queue', 'tire_orders', 'tire_storage'];
const st = {key: null, d: null, page: PARAMS.get('page') || localGet('settings.page') || 'company', form: {}, saved: {},
  secrets: {}, bad: new Set(), party: {dir: 'tire', uid: null, q: '', data: null, list: null}, roleId: null,
  role: null, sel: {}, searchQ: ''};

// --- Ключ входа: живёт, пока открыта вкладка ------------------------------------------
function sessionGet(k) { try { return sessionStorage.getItem('rif.' + k); } catch (e) { return null; } }
function sessionSet(k, v) { try { if (v === null) sessionStorage.removeItem('rif.' + k); else sessionStorage.setItem('rif.' + k, v); } catch (e) { /* спросим ПИН снова */ } }
function setKey(key) { st.key = key; sessionSet('settings.key', key); }

async function sapi(method, path, body) {
  try {
    if (method === 'GET') return await api('GET', path + (path.includes('?') ? '&' : '?') + 'key=' + encodeURIComponent(st.key || ''));
    return await api(method, path, Object.assign({key: st.key}, body || {}));
  } catch (e) {
    if (e.message === NEED_PIN) { setKey(null); showLogin(); }
    throw e;
  }
}
const enc = encodeURIComponent;
function debounce(fn, ms) { let t = null; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// --- Окна: размер под содержимое, второе окно поверх первого ------------------------
function sized(size) {
  const m = $('modal').querySelector('.modal');
  m.classList.remove('st-md', 'st-lg');
  if (size) m.classList.add(size);
}
function openSt(title, body, size) { sized(size); openModal(title, body); }
function openModal2(title, body) {
  $('modal2Title').textContent = title;
  $('modal2Body').replaceChildren(...[body].flat(Infinity).filter(Boolean));
  $('modal2').hidden = false;
  const first = $('modal2Body').querySelector('input, select, button');
  if (first) { first.focus(); if (first.select) first.select(); }
}
function closeModal2() { $('modal2').hidden = true; }
$('modal2Close').addEventListener('click', closeModal2);
clickOutside($('modal2'), closeModal2);
window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('modal2').hidden) { e.stopImmediatePropagation(); closeModal2(); }
}, true);

// «Да / нет»: поверх окна — во втором окне, иначе в обычном
function ask(title, text, okText, danger) {
  if ($('modal').hidden) return confirmModal(title, text, okText, danger);
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => { if (!done) { done = true; closeModal2(); resolve(v); } };
    openModal2(title, [h('p', {class: 'st-text'}, text), h('div', {class: 'acts2'},
      h('button', {type: 'button', class: 'btn lg', onclick: () => finish(false)}, 'Нет'),
      h('button', {type: 'button', class: 'btn lg ' + (danger ? 'danger' : 'accent'), onclick: () => finish(true)}, okText))]);
    const watch = setInterval(() => { if ($('modal2').hidden) { clearInterval(watch); finish(false); } }, 200);
  });
}
// Название одной строкой (вместо системного окна ввода)
function askText(title, label, value, okText, note) {
  const second = !$('modal').hidden;
  return new Promise((resolve) => {
    let done = false;
    const close = second ? closeModal2 : closeModal;
    const finish = (v) => { if (!done) { done = true; close(); resolve(v); } };
    const input = h('input', {class: 'field', value: value || '', maxlength: 200, autocomplete: 'off', 'aria-label': label});
    const body = h('form', {class: 'form', onsubmit: (e) => { e.preventDefault(); finish(input.value); }},
      h('label', {}, label), input, note ? h('span', {class: 'hint'}, note) : null,
      h('div', {class: 'acts2 full st-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: second ? closeModal2 : closeModal}, 'Отмена'),
        h('button', {type: 'submit', class: 'btn lg accent'}, okText || 'Сохранить')));
    if (second) openModal2(title, body); else { sized(null); openModal(title, body); }
    input.focus(); input.select();
    const box = second ? $('modal2') : $('modal');
    const watch = setInterval(() => { if (box.hidden) { clearInterval(watch); finish(null); } }, 200);
  });
}
function info(title, lines) {
  openModal(title, [h('div', {class: 'st-lines'}, [lines].flat().map((t) => h('p', {class: 'st-text'}, t))),
    h('div', {class: 'acts2 st-acts'}, h('span'), h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Понятно'))], null, true);
}

// --- Мелкие элементы ----------------------------------------------------------------
const hint = (text) => text ? h('p', {class: 'st-hint'}, text) : null;
function card(block, title, ...kids) {
  return h('section', {class: 'card st-card', id: `b-${st.page}-${block}`}, h('h2', {}, title), ...kids);
}
function check(label, checked, onchange, attrs) {
  const box = h('input', Object.assign({type: 'checkbox', checked: checked || null, onchange: (e) => onchange(e.target.checked, e.target)}, attrs || {}));
  return h('label', {class: 'st-check' + (attrs && attrs.disabled ? ' off' : '')}, box, h('span', {}, label));
}
function seg(options, value, onPick, label) {
  return h('div', {class: 'seg st-seg', role: 'group', 'aria-label': label || null}, options.map(([k, t]) =>
    h('button', {type: 'button', 'aria-pressed': String(k === value), onclick: () => { if (k !== value) onPick(k); }}, t)));
}
function line(label, ...kids) { return h('div', {class: 'st-line'}, h('span', {class: 'st-label'}, label), ...kids); }
const btn = (text, onclick, cls, attrs) => h('button', Object.assign({type: 'button', class: 'btn' + (cls ? ' ' + cls : ''), onclick}, attrs || {}), text);
const btns = (...kids) => h('div', {class: 'st-btns'}, ...kids);

// Поля под «Сохранить»: значение живёт в st.form, страница перерисовывается без потерь
function fieldOf(key, attrs) {
  const el = h('input', Object.assign({class: 'field' + (st.bad.has(key) ? ' st-bad' : ''), id: 'f-' + key,
    value: st.form[key] ?? '', autocomplete: 'off', 'aria-label': (st.d.labels[key] || [])[1] || null,
    oninput: (e) => { st.form[key] = e.target.value; st.bad.delete(key); e.target.classList.remove('st-bad'); markDirty(); }}, attrs || {}));
  return el;
}
const numOf = (key) => fieldOf(key, {class: 'field st-num' + (st.bad.has(key) ? ' st-bad' : ''), inputmode: 'numeric'});
const timeOf = (key) => fieldOf(key, {class: 'field st-num' + (st.bad.has(key) ? ' st-bad' : ''), placeholder: 'ЧЧ:ММ'});
function flagOf(key, label) {
  return check(label, !!st.form[key], (v) => { st.form[key] = v; markDirty(); });
}
function selectOf(key, values) {
  const list = values.includes(st.form[key]) || !st.form[key] ? values : [st.form[key], ...values];
  return h('select', {class: 'field st-select', id: 'f-' + key, 'aria-label': (st.d.labels[key] || [])[1] || null,
    onchange: (e) => { st.form[key] = e.target.value; markDirty(); }},
  list.map((v) => h('option', {value: v, selected: v === st.form[key] || null}, v)));
}
// Сетка «подпись — короткое поле»
function grid(rows) {
  return h('div', {class: 'st-grid'}, rows.map(([key, el, label]) =>
    [h('label', {for: 'f-' + key}, label || (st.d.labels[key] || [])[1] || key), el]));
}

// Список с выбором одной строки
function listBox(items, selected, onSelect, opts) {
  opts = opts || {};
  const box = h('div', {class: 'st-list' + (opts.cls ? ' ' + opts.cls : ''), role: 'listbox', 'aria-label': opts.label || null});
  if (!items.length) box.append(h('p', {class: 'st-empty'}, opts.empty || 'Пусто'));
  for (const raw of items) {
    const it = typeof raw === 'string' ? {value: raw, text: raw} : raw;
    const value = it.value, text = it.text;
    box.append(h('button', {type: 'button', class: 'st-item', role: 'option', 'aria-selected': String(value === selected),
      onclick: () => onSelect(value), ondblclick: opts.dbl ? () => opts.dbl(value) : null},
    h('span', {class: 'st-item-t'}, text), it.sub ? h('span', {class: 'st-item-s'}, it.sub) : null));
  }
  return box;
}

// --- Изменения и «Сохранить» --------------------------------------------------------
function dirty() {
  if (Object.values(st.secrets).some((s) => s.touched)) return true;
  return Object.keys(st.form).some((k) => String(st.form[k]) !== String(st.saved[k]));
}
function markDirty() {
  const d = dirty();
  $('saveBtn').classList.toggle('accent', d);
  $('saveBtn').textContent = d ? 'Сохранить изменения' : 'Сохранить';
}
function barNote() {
  $('barNote').textContent = FORM_PAGES.includes(st.page)
    ? 'Поля — кнопкой «Сохранить». Галочки и списки сохраняются сразу.'
    : 'Правки в этом разделе сохраняются сразу.';
}

async function saveAll(createFolder) {
  const secrets = {};
  for (const [name, s] of Object.entries(st.secrets)) if (s.touched) secrets[name] = s.value;
  const res = await act(() => sapi('POST', '/api/settings/save',
    {values: st.form, secrets, create_folder: createFolder === undefined ? null : createFolder}));
  if (!res) return;
  if (res.ask_folder) {
    const yes = await ask('Папка не найдена', `Папки «${res.ask_folder}» нет. Создать её?`, 'Создать');
    return saveAll(yes);
  }
  const problems = res.problems || [];
  const keep = {};
  st.bad = new Set();
  for (const p of problems) {
    for (const k of [p.key, ...p.also]) { st.bad.add(k); keep[k] = st.form[k]; }
  }
  st.secrets = {};
  await reload(false, true);
  Object.assign(st.form, keep);
  if (!problems.length) {
    st.bad = new Set();
    drawPage();
    toast(res.message);
    return;
  }
  const first = problems[0];
  st.page = first.page || st.page;
  drawSide();
  drawPage();
  const el = $('f-' + first.key);
  if (el) { el.scrollIntoView({block: 'center'}); el.focus(); }
  info('Сохранено не всё', [res.message, ...problems.map((p) => `• ${p.page_title ? p.page_title + ' → ' : ''}${p.title}: ${p.text}`),
    'Поправьте поля, подсвеченные красным, и нажмите «Сохранить» ещё раз.']);
}
$('saveBtn').addEventListener('click', () => saveAll());

// --- Загрузка ----------------------------------------------------------------------
// fresh — взять поля с сервера целиком (после «Сохранить»); иначе несохранённые правки остаются
async function reload(redraw = true, fresh = false) {
  const d = await act(() => sapi('GET', '/api/settings/state'));
  if (!d) return false;
  const old = st.form;
  st.d = d;
  const next = Object.assign({}, d.form);
  if (!fresh) for (const k of Object.keys(old)) if (String(old[k]) !== String(st.saved[k])) next[k] = old[k];
  st.saved = Object.assign({}, d.form);
  st.form = next;
  st.page = resolvePage(st.page);
  if (redraw) { drawSide(); drawPage(); }
  markDirty();
  return true;
}
// Действие, после которого страница перечитывает себя
async function run(method, path, body, okText) {
  const res = await act(() => sapi(method, path, body));
  if (!res) { await reload(); return null; }
  if (okText || res.message) toast(okText || res.message);
  await reload();
  return res;
}

function drawHeader() {
  drawMode([], 'tire', () => {});
  drawNav('Настройки', localGet('mode') || 'tire');
}

function drawSide() {
  const box = $('pages');
  if (st.searchQ) return drawHits();
  box.replaceChildren(...st.d.groups.map((g) => h('div', {class: 'st-group'},
    h('div', {class: 'st-group-t'}, g.title),
    g.pages.map((p) => h('button', {type: 'button', class: 'st-page', 'aria-current': p.key === st.page ? 'page' : null,
      onclick: () => go(p.key)}, p.title)))));
}
let hits = [];
function drawHits() {
  const box = $('pages');
  if (!hits.length) { box.replaceChildren(h('p', {class: 'st-empty'}, 'Ничего не нашлось — попробуйте по-другому')); return; }
  box.replaceChildren(h('div', {class: 'st-group'}, h('div', {class: 'st-group-t'}, 'Найдено'),
    hits.map((r) => h('button', {type: 'button', class: 'st-page st-hitrow', onclick: () => go(r.page, r.block)},
      h('span', {}, r.title), h('span', {class: 'st-item-s'}, r.page_title)))));
}
$('search').addEventListener('input', debounce(async () => {
  st.searchQ = $('search').value.trim();
  if (!st.searchQ) { drawSide(); return; }
  const res = await act(() => sapi('GET', '/api/settings/search?q=' + enc(st.searchQ)));
  hits = res ? res.rows : [];
  drawSide();
}, 200));

// Прежние адреса разделов (page=intake и т. п.) — на новые места; раздел скрыт — первый видимый
function movedPage(page, block) {
  const moved = (st.d && st.d.moved) || {};
  const to = moved[page];
  return to ? (to[block || ''] || to[''] || page) : page;
}
function resolvePage(page, block) {
  const pages = st.d.groups.flatMap((g) => g.pages);
  const has = (key) => pages.some((p) => p.key === key);
  // Куда переехало: одно место или несколько (контрагенты — первый видимый из направлений)
  const target = [movedPage(page, block)].flat().find(has);
  return target || pages[0].key;
}
function go(page, block) {
  st.page = resolvePage(page, block);
  localSet('settings.page', st.page);
  drawSide();
  drawPage();
  if (block) {
    const el = $(`b-${st.page}-${block}`);
    if (el) {
      el.scrollIntoView({block: 'start'});
      el.classList.add('st-hit');
      setTimeout(() => el.classList.remove('st-hit'), 1600);
    }
  } else $('scroll').scrollTop = 0;
}

function drawPage() {
  const page = st.d.groups.flatMap((g) => g.pages).find((p) => p.key === st.page);
  const draw = PAGES[st.page];
  $('content').replaceChildren(h('div', {class: 'st-title'}, h('h1', {}, page.title), h('p', {class: 'muted'}, page.about)),
    ...[draw()].flat(Infinity).filter(Boolean));
  barNote();
}
const shown = (block) => (st.d.visible[st.page] || []).includes(block);

// --- Что работает ------------------------------------------------------------------
// Функция не из тарифа (30.11.2026): вместо галочки — замочек и где она есть
function lockLine(title, text) {
  return h('div', {class: 'st-lock'}, h('span', {}, '🔒 ' + title), h('span', {class: 'st-lock-t'}, text));
}
function pageWhat() {
  const w = st.d.what;
  const lk = w.locks || {};
  const setDir = (tire, wash) => run('POST', '/api/settings/directions', {tire, wash});
  const sw = (name, value) => run('POST', '/api/settings/switch', {name, value});
  return [
    card('directions', 'Что работает на этом объекте',
      hint('Шиномонтаж, мойка или оба. Когда работают оба, сверху в программе появляется переключатель «Шиномонтаж | Мойка». Сохраняется сразу.'),
      h('div', {class: 'st-checks'},
        check('Шиномонтаж', w.tire, (v) => setDir(v, w.wash)),
        lk.wash ? lockLine('Мойка', lk.wash) : check('Мойка', w.wash, (v) => setDir(w.tire, v)),
        lk.shop ? lockLine('Магазин', lk.shop)
          : check('Магазин — продажа товаров (аксессуары и т. п.)', w.shop, (v) => sw('shop', v))),
      w.wash ? grid([['wash_title', fieldOf('wash_title', {maxlength: 24, placeholder: 'Мойка'}), 'Как называется: мойка, детейлинг']]) : null,
      w.wash ? hint('Например «Детейлинг» или «Мойка и детейлинг» — так направление будет называться в шапке и в наряде. Настройки те же, что у мойки; услуги делятся на группы в прайсе («Группа…»). Сохраняется кнопкой «Сохранить».') : null,
      hint('Включено — сверху появляется «Магазин»: карточки товаров с фото, продажа без машины, а в любом наряде — «+ Товар из магазина». Остатки магазина ведутся всегда. Кому с продаж — в «Магазин → Продажи и зарплата».')),
    card('stock', 'Склад',
      lk.stock ? lockLine('Склад', lk.stock) : check('Вести склад: остатки товаров и материалов', w.stock, (v) => sw('stock', v)),
      hint('Включено — появляется раздел «Склад». При оплате наряда списываются проданные товары и материалы по услугам, при полном возврате — возвращаются. Остаток может уйти в минус: главному придёт сообщение в Telegram.'),
      line('Если товара нет на складе:', seg([['warn', 'продавать с предупреждением'], ['block', 'не давать продать']],
        w.stock_negative, (v) => sw('stock_negative', v), 'Если товара нет на складе'))),
    card('photo', 'Наряд по фото машины',
      lk.plates ? lockLine('Наряд по фото с распознаванием номера', lk.plates) :
      h('div', {class: 'st-checks'}, [['tire', 'Шиномонтаж'], ['wash', 'Мойка']].filter(([d]) => w[d]).map(([d, t]) =>
        check(`${t}: QR, номер по фото и обложка наряда`, w.photo[d], (v) => sw('photo_' + d, v)))),
      hint('Включено — рядом с «Создать наряд» кнопка «QR»: телефон снимает машину, номер читается сам, наряд получает обложку. Выключено — кнопки нет, телефон это направление не предлагает, обложка не видна.')),
    card('phone', 'Наряды с телефона',
      lk.master ? lockLine('Наряды с телефона', lk.master) : phoneBox(w)),
  ];
}
// Частые услуги — кнопками на телефоне сразу, остальные под «Ещё услуги»
function phoneBox(w) {
  const ph = w.phone;
  return h('div', {},
    hint(ph.people.length ? `Включено: ${ph.people.join(', ')}. Менять — «Настройки» → «Сотрудники».`
      : 'Пока никому не включено. Включают в «Настройки» → «Сотрудники».'),
    hint('Ниже — услуги, которые видны на телефоне сразу. Остальные открываются там под «Ещё услуги».'),
    Object.keys(ph.often).map((d) => {
      const sk = 'phone_' + d, names = ph.often[d];
      const need = () => { if (st.sel[sk] && names.includes(st.sel[sk])) return true; toast('Выберите услугу в списке'); return false; };
      return h('div', {},
        h('div', {class: 'st-col-t', style: 'margin:14px 0 8px'}, ph.titles[d] + ':'),
        h('div', {class: 'st-split'}, listBox(names, st.sel[sk], (v) => { st.sel[sk] = v; drawPage(); }, {label: 'Частые услуги', empty: 'Ничего не выбрано'}),
          h('div', {class: 'st-vbtns'},
            btn('Добавить из прайса', () => pickFromPrice(`/api/settings/phone/names?direction=${d}`, (add) => run('POST', '/api/settings/phone', {direction: d, add}))),
            btn('Выше', () => need() && run('POST', '/api/settings/phone', {direction: d, up: st.sel[sk]})),
            btn('Убрать', () => need() && run('POST', '/api/settings/phone', {direction: d, remove: st.sel[sk]})))));
    }));
}

// --- Приём машин -------------------------------------------------------------------
// Поле, которое сохраняется само, когда из него ушли (Enter или Tab)
function liveField(value, save, attrs) {
  let last = String(value ?? '');
  const el = h('input', Object.assign({class: 'field st-num', value: last, autocomplete: 'off'}, attrs || {}));
  const commit = async () => {
    if (el.value.trim() === last) return;
    const res = await act(() => save(el.value.trim()));
    if (!res) { el.classList.add('st-bad'); return; }
    el.classList.remove('st-bad');
    if (res.value !== undefined && res.value !== '') el.value = res.value;
    last = el.value.trim();
    reload(false).then(() => { const n = $('queueNote'); if (n && st.d.queue) n.textContent = st.d.queue.note; });
  };
  el.addEventListener('change', commit);
  el.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); commit(); } });
  return el;
}
function kitBox(assembled, title) {
  const names = st.d.queue.kits[assembled ? 'assembled' : 'tires'];
  const sk = 'kit' + (assembled ? 1 : 0);
  return h('div', {class: 'st-col'}, h('div', {class: 'st-col-t'}, `${title} — услуги в наряд`),
    listBox(names, st.sel[sk], (v) => { st.sel[sk] = v; drawPage(); }, {label: title, empty: 'Ничего не ставится'}),
    btns(btn('Добавить из прайса', () => pickFromPrice(`/api/settings/queue/names?assembled=${assembled ? 1 : 0}`,
      (add) => run('POST', '/api/settings/queue/kit', {assembled, add}))),
    btn('Убрать', () => {
      if (!st.sel[sk] || !names.includes(st.sel[sk])) { toast('Выберите услугу в списке'); return; }
      run('POST', '/api/settings/queue/kit', {assembled, remove: st.sel[sk]});
    })));
}
async function pickFromPrice(path, onAdd) {
  const res = await act(() => sapi('GET', path));
  if (!res) return;
  if (!res.names.length) { toast('Все услуги прайса уже в списке'); return; }
  const picked = new Set();
  const search = h('input', {class: 'field', type: 'search', placeholder: 'Поиск услуги', autocomplete: 'off', 'aria-label': 'Поиск услуги'});
  const list = h('div', {class: 'st-list st-picks'});
  const draw = (names) => {
    list.replaceChildren(...(names.length ? names.map((n) =>
      check(n, picked.has(n), (v) => { if (v) picked.add(n); else picked.delete(n); }))
      : [h('p', {class: 'st-empty'}, 'Ничего не нашлось — попробуйте по-другому')]));
  };
  // Поиск умный — как везде в программе: опечатки, раскладка (services/search_service)
  search.addEventListener('input', debounce(async () => {
    const r = await act(() => sapi('GET', path + (path.includes('?') ? '&' : '?') + 'q=' + enc(search.value.trim())));
    if (r) draw(r.names);
  }, 200));
  draw(res.names);
  openSt('Добавить из прайса', [h('p', {class: 'st-text muted'}, 'Отметьте услуги (можно несколько):'), search, list,
    h('div', {class: 'acts2 st-acts'}, btn('Отмена', closeModal, 'lg'),
      btn('Добавить', async () => { closeModal(); if (picked.size) await onAdd([...picked]); }, 'lg accent'))]);
}
function hoursTable(rows, save, takes) {
  return h('table', {class: 'table st-table st-hours'},
    h('thead', {}, h('tr', {}, h('th', {}, 'Пост'), h('th', {}, 'Работает с'), h('th', {}, 'до'), takes ? h('th', {}, 'Принимает запись') : null)),
    h('tbody', {}, rows.map((r) => {
      const mk = (v, label) => h('input', {class: 'field st-num', value: v, autocomplete: 'off', placeholder: 'ЧЧ:ММ', 'aria-label': label});
      const opens = mk(r.opens, `Пост ${r.post}: работает с`), closes = mk(r.closes, `Пост ${r.post}: до`);
      let last = [r.opens, r.closes];
      // Часы поста сохраняются парой «с» и «до», когда ушли из поля
      const pair = async () => {
        if (opens.value.trim() === last[0] && closes.value.trim() === last[1]) return;
        const res = await act(() => sapi('POST', save, {post: r.post, opens: opens.value, closes: closes.value}));
        for (const x of [opens, closes]) x.classList.toggle('st-bad', !res);
        if (!res) return;
        if (res.saved) { opens.value = res.saved[0]; closes.value = res.saved[1]; }
        last = [opens.value.trim(), closes.value.trim()];
      };
      for (const el of [opens, closes]) {
        el.addEventListener('change', pair);
        el.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); pair(); } });
      }
      return h('tr', {class: 'st-static'}, h('td', {}, h('b', {}, `Пост ${r.post}`)), h('td', {}, opens), h('td', {}, closes),
        takes ? h('td', {}, h('input', {type: 'checkbox', class: 'st-box', checked: r.takes || null, 'aria-label': `Пост ${r.post} принимает запись`,
          onchange: (e) => run('POST', '/api/settings/wash/takes', {post: r.post, yes: e.target.checked})})) : null);
    })));
}

// --- Шиномонтаж: посты и очередь ------------------------------------------------
// Время работы — часы точки; к записи не относятся (решение владельца 02.12.2026)
function workHours(prefix, title) {
  const w = (name, label) => liveField(st.d[prefix === 'tire' ? 'queue' : 'wash'].work[name],
    (v) => sapi('POST', '/api/settings/work/hours', {name, value: v}), {'aria-label': label, placeholder: 'ЧЧ:ММ'});
  return h('div', {class: 'st-inline'}, h('span', {}, title + ' с'), w(`${prefix}_work_opens_at`, 'Работает с'),
    h('span', {}, 'до'), w(`${prefix}_work_closes_at`, 'Работает до'));
}

function pageTireQueue() {
  const out = [];
  const q = st.d.queue;
  if (shown('work') && q) {
    const lock = st.d.what && st.d.what.locks && st.d.what.locks.posts;
    out.push(card('work', 'Время работы и посты',
      workHours('tire', 'Шиномонтаж работает'),
      hint('Это часы точки. К записи они не относятся: когда принимать запись — ниже, в «Запись через интернет». Сохраняется сразу.'),
      lock ? lockLine('Посты и график постов', lock)
        : check('Работаем с постами', q.posts, (v) => run('POST', '/api/settings/queue/mode', {mode: v ? 'on' : 'off'})),
      lock ? null : hint(q.posts
        ? 'Наряд встаёт на пост, время на посту считается: сколько машине осталось, «График постов». Запись раскладывается по постам. Часы каждого поста — ниже; не заданы — время работы шиномонтажа.'
        : 'Постов нет: наряд открывается без поста, время на постах не считается, машину принимают мастера. Запись — «N машин в час».')));
  }
  if (shown('tirehours') && st.d.tire_hours) {
    out.push(card('tirehours', 'Шиномонтаж — посты', grid([['default_posts', numOf('default_posts')]]),
      askPosts('tire', 'shift_ask_posts'), hoursTable(st.d.tire_hours, '/api/settings/tire/hours', false),
      hint('Не задано — время работы шиномонтажа. Время на посту идёт только в часы поста: ночью пауза.')));
  }
  const noPosts = st.d.no_posts;
  const day = (name, value) => liveField(value, (v) => sapi('POST', '/api/settings/queue/day', {name, value: v}), {'aria-label': name, placeholder: 'дд.мм'});
  const number = (name, value, label) => liveField(value, (v) => sapi('POST', '/api/settings/queue/number', {name, value: v}), {'aria-label': label, inputmode: 'numeric'});
  out.push(card('booking', 'Запись через интернет',
    flagOf('booking_enabled', 'Принимать запись через интернет'),
    q ? line('Когда:', seg([['always', 'Всегда'], ['season', 'По сезону']], q.season ? 'season' : 'always',
      (m) => run('POST', '/api/settings/booking/season', {on: m === 'season'}), 'Когда принимать запись')) : null,
    q && q.season ? h('div', {class: 'st-inline'}, h('span', {}, 'Осенью с'), day('live_queue_autumn_from', q.autumn), h('span', {}, 'весной с'),
      day('live_queue_spring_from', q.spring), h('span', {}, 'длится'), number('live_queue_season_days', q.days, 'Сколько дней длится сезон'), h('span', {}, 'дней')) : null,
    q && q.note ? h('p', {class: 'st-note'}, q.note) : null,
    hint('Выключите, если точка закрыта или вы ещё не готовы пускать клиентов. Выключение доходит до приложения при ближайшем обмене, в течение десяти минут.\nУже записанные никуда не денутся — они останутся в ленте, и их надо либо принять, либо обзвонить.'),
    grid([['booking_opens_at', timeOf('booking_opens_at')], ['booking_closes_at', timeOf('booking_closes_at')],
      ['booking_posts', numOf('booking_posts'), noPosts ? 'Машин в час под запись' : 'Постов под запись'],
      ['booking_lead_hours', numOf('booking_lead_hours')], ['booking_minutes_assembled', numOf('booking_minutes_assembled')],
      ['booking_minutes_tires', numOf('booking_minutes_tires')], ['booking_minutes_unknown', numOf('booking_minutes_unknown')]]),
    hint('Запись — строго на целый час: 9:00, 10:00… Ближе чем за указанные часы записаться нельзя — машину с улицы берут на пост, только если она успевает до записи.\nЧасы записи — только для записи, время работы точки задаётся выше. Отдельный день правится в разделе «Запись», прямо в ленте: настроенный день главнее общего числа.\nПриём записи, посты и часы записи владелец может поменять и из дашборда. Если поменяли с двух сторон, останется то, что поставили позже.'),
    q ? h('div', {class: 'st-col-t'}, 'Наряд из записи открывается сразу с услугами за комплект:') : null,
    q ? h('div', {class: 'st-cols'}, kitBox(true, 'Колёса в сборе'), kitBox(false, 'Только шины')) : null));
  return out;
}

// Спрашивать посты каждый день или работать по этой таблице (решение владельца 03.12.2026)
function askPosts(direction, name) {
  const ask = st.d.ask_posts[direction];
  return [line('Какие посты работают:', seg([['0', 'Всегда как здесь'], ['1', 'Спрашивать при открытии смены']], ask ? '1' : '0',
    (v) => run('POST', '/api/settings/switch', {name, value: v === '1'}), 'Какие посты работают')),
  hint(ask ? 'Каждый день при открытии смены отмечают, какие посты работают и до скольки. Часы ниже подставятся сами.'
    : 'При открытии смены не спрашиваем: работают все посты по часам ниже. Заболел мастер или ремонт — пост закрывают из цеха: «График постов», кнопка «Закрыть пост…».')];
}
function washPostsField() {
  return h('input', {class: 'field st-num', type: 'number', min: 1, max: 20, value: st.d.wash.posts, 'aria-label': 'Постов мойки',
    onchange: (e) => run('POST', '/api/settings/wash/posts', {count: e.target.value})});
}
// --- Мойка: посты и запись ---------------------------------------------------------
function pageWash() {
  const out = [];
  const w = st.d.wash;
  if (shown('wash') && w) {
    out.push(card('wash', 'Мойка', workHours('wash', 'Мойка работает'),
      hint('Это часы мойки. К записи на мойку они не относятся — её часы ниже. Сохраняется сразу.'),
      hint('Прайс мойки — в разделе «Прайс», кнопка «Мойка». Ставки мойки — в «Настройки» → «Сотрудники».')));
    out.push(card('washhours', 'Мойка — посты', line('Постов мойки:', washPostsField()),
      askPosts('wash', 'shift_ask_wash_posts'), hoursTable(w.hours, '/api/settings/wash/hours', true),
      hint('Не задано — время работы мойки. Пост без галочки «Принимает запись» — только для тех, кто приехал сам: в кабинете клиента его окон нет.\nВремя мойки идёт только в часы поста: ночью пауза.')));
    out.push(card('washbuttons', 'Кнопки услуг мойки в наряде',
      hint('Порядок кнопок: перетащите их, как удобно.'), btns(btn('Настроить порядок кнопок', () => openLayout('wash')))));
    const wf = (name, label, ph) => [h('label', {}, label), liveField(w.fields[name], (v) => sapi('POST', '/api/settings/wash/booking', {name, value: v}), {'aria-label': label, placeholder: ph || null})];
    out.push(card('washbooking', 'Запись на мойку',
      check('Принимать запись на мойку через личный кабинет', w.booking, (v) => run('POST', '/api/settings/switch', {name: 'wash_booking_enabled', value: v})),
      h('div', {class: 'st-grid'}, wf('wash_booking_opens_at', 'Запись с', 'ЧЧ:ММ'), wf('wash_booking_closes_at', 'Запись до', 'ЧЧ:ММ'),
        wf('wash_booking_slot_step', 'Шаг окон, мин'), wf('wash_booking_minutes', 'Сколько занимает мойка, мин')),
      hint('Клиент записывается на время. Часы записи — свои, время работы мойки — выше. Поля сохраняются сразу.')));
  }
  return out;
}

// --- Наряды ------------------------------------------------------------------------
function pageTireOrders() {
  const wh = st.d.wheels;
  return [
    card('main', 'Наряды', grid([['order_base_minutes', numOf('order_base_minutes')],
      ['order_autosave_minutes', numOf('order_autosave_minutes')]])),
    card('buttons', 'Кнопки услуг в наряде',
      hint('Кнопки берутся из прайс-листа: новая услуга получает кнопку сама. Здесь задаётся только порядок: перетащите кнопки, как удобно.'),
      btns(btn('Настроить порядок кнопок', () => openLayout('tire')))),
    card('wheels', 'Выбор колеса',
      hint('Когда в наряд пробивают услугу из списка, открывается схема машины сверху: приёмщик отмечает колёса, на которых делали работу. Количество в наряде встаёт по числу колёс, а сами колёса видны в строке наряда, в чеке и в истории машины — «Ремонт жгутом (ПЛ, ЗП)». Не знают, какое колесо, — «Пропустить». Правки здесь сохраняются сразу.'),
      check('Спрашивать колесо при ремонте и правке', wh.enabled, (v) => run('POST', '/api/settings/switch', {name: 'wheels', value: v})),
      h('div', {class: 'st-col-t'}, 'Услуги, у которых открывается схема:'),
      h('div', {class: 'st-split'}, listBox(wh.names, st.sel.wheel, (v) => { st.sel.wheel = v; drawPage(); }, {label: 'Услуги со схемой', empty: 'Ни у какой услуги'}),
        h('div', {class: 'st-vbtns'},
          btn('Добавить из прайса', () => pickFromPrice('/api/settings/wheels/names', (add) => run('POST', '/api/settings/wheels', {add}))),
          btn('Убрать', () => {
            if (!st.sel.wheel || !wh.names.includes(st.sel.wheel)) { toast('Выберите услугу в списке'); return; }
            run('POST', '/api/settings/wheels', {remove: st.sel.wheel});
          }),
          btn('Посмотреть схему', () => wheelScheme(st.sel.wheel || 'Ремонт жгутом'))))),
  ];
}

// Та же сетка, что в наряде: кнопку берут и тянут на место (решение владельца 04.12.2026)
async function openLayout(direction) {
  const res = await act(() => sapi('GET', `/api/settings/layout?direction=${direction}`));
  if (!res) return;
  const box = h('div', {class: 'st-svcs'});
  let cols = 0;
  try { cols = Number(localStorage.getItem('svcCols')) || 0; } catch (e) { /* по ширине окна */ }
  if (cols) box.style.gridTemplateColumns = `repeat(${Math.min(cols, 9)},minmax(0,1fr))`;
  const tiles = () => [...box.children];
  const save = () => act(() => sapi('POST', '/api/settings/layout', {direction, names: tiles().map((t) => t.dataset.name)}));
  let titles = res.titles || {};   // комплексы: «pkg:7» → «Комплекс: …»
  const fill = (names) => box.replaceChildren(...names.map((name) => h('button', {type: 'button', class: 'st-tile', 'data-name': name,
    onpointerdown: (e) => dragTile(e, box, save),
    onkeydown: (e) => {
      const step = {ArrowLeft: -1, ArrowRight: 1}[e.key], t = e.currentTarget;
      const near = step && (step < 0 ? t.previousElementSibling : t.nextElementSibling);
      if (!near) return;
      e.preventDefault();
      if (step < 0) near.before(t); else near.after(t);
      t.focus(); save();
    }}, titles[name] || name)));
  fill(res.names);
  openSt('Порядок кнопок услуг', [
    h('p', {class: 'st-text muted'}, 'Возьмите кнопку мышкой и перетащите на нужное место. Сохраняется сразу.'),
    box,
    h('div', {class: 'acts2 st-acts'}, btn('Вернуть как было', async () => {
      if (!await ask('Кнопки услуг', 'Вернуть обычный порядок? Ваша расстановка будет забыта.', 'Вернуть', true)) return;
      const r = await act(() => sapi('POST', '/api/settings/layout/reset', {direction}));
      if (r) { titles = r.titles || {}; fill(r.names); }
    }, 'lg'), btn('Готово', closeModal, 'lg accent'))], 'st-lg');
}

function dragTile(e, box, done) {
  if (e.button) return;
  const tile = e.currentTarget, r = tile.getBoundingClientRect();
  const from = {x: e.clientX, y: e.clientY}, at = {...from};
  const before = [...box.children].indexOf(tile);
  let ghost = null, timer = null, rest = 0;
  const tick = () => {
    const b = box.getBoundingClientRect();
    if (at.y < b.top + 30) box.scrollTop -= 12; else if (at.y > b.bottom - 30) box.scrollTop += 12;
    if (Date.now() < rest) return;   // соседи ещё раздвигаются
    const all = [...box.children];
    let over = document.elementFromPoint(at.x, at.y);
    over = over === box ? null : over && over.closest('.st-tile');
    if (!over) {
      // Пустое место после последней кнопки — в конец
      const last = all[all.length - 1].getBoundingClientRect();
      if (at.x > b.left && at.x < b.right && at.y < b.bottom && (at.y > last.bottom || (at.y > last.top && at.x > last.right))) over = all[all.length - 1];
    }
    if (!over || over === tile || over.parentNode !== box) return;
    const was = new Map(all.map((t) => [t, t.getBoundingClientRect()]));
    if (all.indexOf(over) > all.indexOf(tile)) over.after(tile); else over.before(tile);
    for (const t of all) {
      const a = was.get(t), n = t.getBoundingClientRect();
      if (t !== tile && (a.left !== n.left || a.top !== n.top)) {
        t.animate([{transform: `translate(${a.left - n.left}px,${a.top - n.top}px)`}, {transform: 'none'}], 140);
      }
    }
    rest = Date.now() + 160;
  };
  const move = (ev) => {
    at.x = ev.clientX; at.y = ev.clientY;
    if (!ghost) {
      if (Math.hypot(at.x - from.x, at.y - from.y) < 6) return;
      ghost = tile.cloneNode(true);
      ghost.classList.add('st-ghost');
      ghost.style.width = r.width + 'px'; ghost.style.height = r.height + 'px';
      document.body.append(ghost);
      tile.classList.add('st-hole');
      timer = setInterval(tick, 30);
    }
    ghost.style.left = r.left + at.x - from.x + 'px';
    ghost.style.top = r.top + at.y - from.y + 'px';
  };
  const stop = () => {
    for (const n of ['pointerup', 'pointercancel']) window.removeEventListener(n, stop);
    window.removeEventListener('pointermove', move);
    if (!ghost) return;
    clearInterval(timer);
    rest = 0; tick();
    ghost.remove();
    tile.classList.remove('st-hole');
    if ([...box.children].indexOf(tile) !== before) done();
  };
  window.addEventListener('pointermove', move);
  for (const n of ['pointerup', 'pointercancel']) window.addEventListener(n, stop);
}

async function wheelScheme(name) {
  const res = await act(() => sapi('GET', '/api/settings/wheels/scheme'));
  if (!res) return;
  let kind = 'car';
  const marks = [];
  const body = h('div', {class: 'st-scheme-box'});
  const draw = () => {
    const wheels = res[kind];
    const spot = (code, title) => h('button', {type: 'button', class: 'st-wheel', 'aria-pressed': String(marks.includes(code)),
      title, onclick: () => { const i = marks.indexOf(code); if (i >= 0) marks.splice(i, 1); else marks.push(code); draw(); }}, code);
    const get = (code) => { const w = wheels.find((x) => x[0] === code); return w ? spot(w[0], w[1]) : null; };
    const truck = kind === 'truck';
    body.replaceChildren(
      seg([['car', 'Легковая'], ['truck', 'Грузовая']], kind, (k) => { kind = k; marks.length = 0; draw(); }, 'Тип машины'),
      h('div', {class: 'st-scheme' + (truck ? ' truck' : '')},
        h('div', {class: 'st-axle'}, get('ПЛ'), h('div', {class: 'st-body-top'}, 'перед'), get('ПП')),
        h('div', {class: 'st-axle'}, truck ? h('span', {class: 'st-pair'}, get('ЗЛн'), get('ЗЛв')) : get('ЗЛ'),
          h('div', {class: 'st-body-bot'}, 'зад'), truck ? h('span', {class: 'st-pair'}, get('ЗПв'), get('ЗПн')) : get('ЗП')),
        h('div', {class: 'st-spare'}, get('Зап'))),
      h('p', {class: 'st-note'}, marks.length ? `${name} (${marks.join(', ')})` : 'Нажмите на колёса — так их отмечает приёмщик. Здесь ничего не сохраняется.'));
  };
  draw();
  openSt(`${name} — пример`, [body, h('div', {class: 'acts2 st-acts'}, h('span'), btn('Закрыть', closeModal, 'lg'))]);
}

// --- Магазин: продажи и зарплата ---------------------------------------------------
function pageShop() {
  const m = st.d.masters;
  const sw = (name, value) => run('POST', '/api/settings/switch', {name, value});
  if (!m.shop) return [];
  return [card('shop', 'Процент с продаж магазина',
    check('Процент с продаж сотрудникам (тому, кто продал)', m.shop.pay, (v) => sw('shop_pay', v)),
    check('Администратору — его процент и с продаж магазина (продал сам — процент продавца второй раз не получает)', m.shop.admin, (v) => sw('admin_shop', v)),
    h('div', {class: 'st-grid'}, h('span', {class: 'st-glabel'}, 'От чего'), seg([['sale', 'от суммы продажи'], ['margin', 'от наценки (продажа − закупка)']],
      m.shop.base, (v) => sw('shop_salary_base', v), 'Магазин: от чего')),
    hint('Включено — при продаже выбирают одного продавца (кто на смене), ему процент по его «ставке магазина» («Настройки» → «Сотрудники»). Администратор: с галочкой выше — свой процент со всех продаж магазина, без неё — только если продал сам. У карточки указан бонус, ₽ — по этому товару бонус вместо процента. Выключено — продажа просто пробивается, продавца не спрашиваем.'),
    hint('От чего считается зарплата мастеров и администратора — в «Общие → Мастера и зарплата».'))];
}
// --- Сотрудники (решение владельца 03.12.2026: из цеха — сюда, под ПИН) ------------------
// Слева люди, справа карточка выбранного. Всё сохраняется сразу
const crew = {d: null, id: null};
function pagePeople() {
  loadPeople();
  return [card('list', 'Сотрудники',
    hint('Имя видно там, где речь о зарплате. В наряде и чеке сотрудник остаётся номером.'),
    h('div', {class: 'st-parties'},
      h('div', {class: 'st-col st-party-list'}, h('div', {id: 'crewList'}), btn('+ Новый сотрудник', newPerson, 'wide'),
        btn('Убранные', removedPeople, 'wide', {id: 'crewRemoved', hidden: true})),
      h('div', {class: 'st-party', id: 'crewCard'}))),
  h('div', {id: 'crewVisible'})];
}
// full = false — человек пишет в соседнее поле: карточку не трогаем, только список
async function loadPeople(full = true) {
  const d = await act(() => sapi('GET', '/api/people/cards'));
  if (!d || st.page !== 'people' || !$('crewList')) return;
  crew.d = d;
  if (!d.employees.some((p) => p.id === crew.id)) crew.id = d.employees.length ? d.employees[0].id : null;
  const titles = Object.fromEntries(d.places.map((p) => [p.key, p.title]));
  const many = new Set(d.employees.map((p) => p.place)).size > 1;
  $('crewList').replaceChildren(listBox(d.employees.map((p) => ({value: p.id, text: p.title, sub: many ? titles[p.place] : p.role})), crew.id,
    (id) => { crew.id = id; loadPeople(); }, {label: 'Сотрудники', cls: 'st-plist', empty: 'Заведите первого сотрудника'}));
  $('crewRemoved').hidden = !d.removed;
  $('crewRemoved').textContent = `Убранные (${d.removed})`;
  $('crewVisible').replaceChildren(d.salary_on ? card('visible', 'Заработок в телефоне',
    check('Мастера видят свой заработок в телефоне: сегодня, неделя, к выплате', d.salary_visible, (v) => savePerson('salary-visible', {on: v}))) : '');
  if (full) drawPerson();
}
async function savePerson(path, body, full = true) {
  const res = await act(() => sapi('POST', '/api/people/' + path, body));
  if (res) toast(res.message);
  if (res || full) await loadPeople(full);
  return res;
}
function drawPerson() {
  const box = $('crewCard'), d = crew.d;
  const p = d.employees.find((e) => e.id === crew.id);
  if (!p) { box.replaceChildren(); return; }
  const live = (label, value, path, body, attrs) => liveField(value, (v) => savePerson(`${p.id}/${path}`, body(v), false), Object.assign({'aria-label': label}, attrs));
  const form = h('div', {class: 'st-grid st-pform'},
    h('label', {}, 'Имя'), live('Имя', p.name, 'name', (v) => ({name: v}), {class: 'field', maxlength: 100}),
    h('label', {}, 'Категория'), h('select', {class: 'field st-select st-crew-role', 'aria-label': 'Категория',
      onchange: (e) => savePerson(`${p.id}/role`, {role_id: e.target.value || null})},
    p.role_id === null ? h('option', {value: '', selected: true}, p.role) : null,
    p.roles.map((r) => h('option', {value: r.id, selected: r.id === p.role_id || null}, r.title))));
  // Администратор — везде; у остальных — где работает, если направлений несколько
  const places = d.places.filter((x) => x.key !== 'admin');
  if (places.length > 1 && p.place !== 'admin') form.append(h('span', {class: 'st-label'}, 'Работает'),
    seg(places.map((x) => [x.key, x.title]), p.place, (v) => savePerson(`${p.id}/role`, {role_id: p.role_id, place: v}), 'Где работает'));
  for (const r of p.rates) form.append(h('label', {}, p.rates.length > 1 ? `Ставка, % · ${r.title}` : 'Ставка, %'),
    live(`Ставка: ${r.title}`, r.value, 'rate', (v) => ({direction: r.key, percent: v}), {inputmode: 'decimal', maxlength: 6}));
  if (d.minimum_on) form.append(
    h('label', {}, 'Минимум за смену, ₽'), live('Минимум за смену', p.min_pay, 'minimum', (v) => ({amount: v}),
      {inputmode: 'decimal', maxlength: 8, placeholder: 'нет'}),
    h('label', {}, 'Если на участке не больше, чел.'), live('Если на участке не больше', p.min_people, 'minimum', (v) => ({people: v}),
      {inputmode: 'numeric', maxlength: 2, placeholder: 'любое'}),
    h('span'), hint('За 24 часа; час — 1/24 суммы. Не добрал сделкой — при закрытии смены доплата по часам. Пусто — только сделка.'));
  const phone = [h('div', {class: 'st-col-t st-gap'}, 'Телефон сотрудника')];
  if (d.phone_lock) phone.push(lockLine('Наряды и календарь с телефона', d.phone_lock));
  const pin = h('input', {class: 'field st-num', inputmode: 'numeric', maxlength: 4, autocomplete: 'off', 'aria-label': 'ПИН для телефона', placeholder: '4 цифры'});
  phone.push(h('div', {class: 'st-inline'}, h('span', {class: 'st-label'}, 'ПИН для телефона'), pin,
    btn(p.pin ? 'Сменить' : 'Задать', () => {
      if (!pin.value.trim()) { toast('Впишите 4 цифры', true); pin.focus(); return; }
      savePerson(`${p.id}/phone-pin`, {phone_pin: pin.value});
    }),
    p.pin ? btn('Снять', () => savePerson(`${p.id}/phone-pin`, {phone_pin: ''})) : null,
    h('span', {class: 'muted'}, p.pin ? 'ПИН есть' : 'без ПИН в телефон не войти')));
  const cal = (bit, text) => check(text, !!(p.calendar & bit), (v) => savePerson(`${p.id}/calendar`,
    {access: bit === 1 && !v ? 0 : v ? p.calendar | bit | 1 : p.calendar & ~bit}));
  phone.push(h('div', {class: 'st-checks'},
    d.phone_lock ? null : check('Наряды: заводит, ведёт, пишет клиенту', p.orders, (v) => savePerson(`${p.id}/orders`, {on: v})),
    check('Партнёры: переписка и цены работ на стороне', p.partners, (v) => savePerson(`${p.id}/partners`, {on: v})),
    d.phone_lock ? null : [cal(1, 'Календарь: видит записи и задачи'), cal(2, 'Календарь: записывает машины'), cal(4, 'Календарь: ставит задачи')]));
  box.replaceChildren(...[h('div', {class: 'st-role-t'}, `${p.title}${p.created ? ` · с ${p.created}` : ''}`), form, phone,
    servicesBlock(p),
    h('div', {class: 'st-btns st-gap'}, btn('Убрать сотрудника…', () => removePerson(p)))].flat(Infinity).filter(Boolean));
}
// С каких услуг получает (владелец 11.12.2026): у категории — базовый набор,
// каждому можно снять или добавить своё
function servicesBlock(p) {
  const box = h('div', {class: 'st-psvc'}, h('div', {class: 'st-col-t st-gap'}, 'С каких услуг получает'));
  const again = () => { if (crew.id === p.id) box.replaceWith(servicesBlock(p)); };
  sapi('GET', `/api/people/${p.id}/services`).then((d) => {
    if (crew.id !== p.id) return;
    if (!d.groups.length) { box.append(hint('Работает на мойке — процент мойки со всех услуг, отмечать нечего.')); return; }
    box.append(hint(`Галочка — начисляется. Сначала всё как в категории «${d.role}». Снимите или поставьте — `
      + 'изменится только у этого сотрудника, такие услуги помечены «своё». Категорию это не меняет.'));
    for (const g of d.groups) {
      if (g.title) box.append(h('div', {class: 'st-col-t'}, g.title));
      box.append(h('div', {class: 'st-svc'}, g.names.map((s) => check(s.own ? `${s.name} · своё` : s.name, s.paid, async (v) => {
        const res = await act(() => sapi('POST', `/api/people/${p.id}/services`, {name: s.name, paid: v}));
        if (res) toast(res.message);
        again();
      }))));
    }
    if (d.own) box.append(h('div', {class: 'st-btns'}, btn(`Как в категории (своё: ${d.own})`, async () => {
      if (!await ask('Как в категории', `Убрать у сотрудника всё своё и начислять, как всей категории «${d.role}»?`, 'Убрать своё')) return;
      const res = await act(() => sapi('POST', `/api/people/${p.id}/services/reset`, {}));
      if (res) toast(res.message);
      again();
    })));
  }).catch((e) => toast(e.message, true));
  return box;
}
// Ничего не удаляется: наряды и зарплата остаются, вернуть можно в «Убранные»
async function removePerson(p) {
  const res = await act(() => sapi('GET', `/api/people/${p.id}/owed`));
  if (!res) return;
  const owed = res.owed >= 0.01 ? ` Ему ещё к выдаче ${money(res.owed)} — выдать можно и после.` : '';
  if (await ask(`Убрать ${res.title}?`, `Пропадёт из списка и со смены. Наряды, зарплата и выплаты по нему остаются в отчётах. Вернуть можно в «Убранные».${owed}`, 'Убрать', true))
    savePerson(`${p.id}/remove`, {});
}
async function removedPeople() {
  const d = await act(() => sapi('GET', '/api/people/removed'));
  if (!d) return;
  openSt('Убранные сотрудники', [h('div', {class: 'st-col'}, d.people.map((p) => h('div', {class: 'opt'},
    h('span', {}, h('b', {}, p.title), p.owed >= 0.01 ? h('small', {class: 'muted'}, ` к выдаче ${money(p.owed)}`) : null),
    btn('Вернуть', async () => { if (await savePerson(`${p.id}/restore`, {})) { crew.id = p.id; closeModal(); loadPeople(); } }, 'r')))),
  h('div', {class: 'acts2 st-acts'}, h('span'), btn('Закрыть', closeModal, 'lg'))]);
}
function newPerson() {
  const d = crew.d;
  if (!d) return;
  let place = d.places[0].key;
  const field = (label, attrs) => h('input', Object.assign({class: 'field', autocomplete: 'off', 'aria-label': label}, attrs));
  const id = field('Номер', {class: 'field st-num', inputmode: 'numeric', maxlength: 6,
    value: String(Math.max(0, ...d.employees.map((p) => p.id)) + 1)});
  const name = field('Имя', {maxlength: 100});
  const role = h('select', {class: 'field', 'aria-label': 'Категория'});
  const percent = field('Процент от выручки', {class: 'field st-num', inputmode: 'decimal', maxlength: 6});
  const where = h('div'), more = h('div', {style: 'display:contents'});
  const draw = () => {
    where.replaceChildren(seg(d.places.map((x) => [x.key, x.title]), place, (v) => { place = v; draw(); }, 'Где работает'));
    const fit = d.roles.filter((r) => !r.is_admin && (place === 'both' || !r.place || r.place === place));
    role.replaceChildren(...(fit.length ? fit : [{id: '', title: 'Без категории'}]).map((r) => h('option', {value: r.id}, r.title)));
    more.replaceChildren(...(place === 'admin' ? [h('label', {}, '% от выручки'), percent, h('span', {class: 'hint'}, 'Процент — ' + d.admin_hint)]
      : [h('label', {}, 'Категория'), role]));
  };
  draw();
  openSt('Новый сотрудник', h('form', {class: 'form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const admin = place === 'admin';
    const res = await act(() => sapi('POST', '/api/people', {id: id.value, name: name.value, place,
      role_id: admin ? null : (role.value || null), admin_percent: percent.value}));
    if (!res) return;
    crew.id = Number(id.value);
    closeModal();
    toast(res.message);
    loadPeople();
  }}, h('label', {}, 'Работает'), where, h('label', {}, 'Номер'), id, h('label', {}, 'Имя'), name, more,
  h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, 'Добавить'))), 'st-md');
  name.focus();
}

// --- Мастера и зарплата ----------------------------------------------------------------
function pageMasters() {
  const m = st.d.masters;
  const sw = (name, value) => run('POST', '/api/settings/switch', {name, value});
  const out = [];
  if (shown('tire')) {
    out.push(card('tire', 'Мастера шиномонтажа',
      check('Выбирать мастеров на каждый наряд', m.tire_assign, (v) => sw('tire_assign', v), {disabled: m.assign_locked || null}),
      m.assign_locked ? hint('Мойка включена — мастеров шиномонтажа всегда выбирают в наряде: иначе мойщики со смены делили бы шиномонтаж.') : null,
      hint('Выключено — как всегда: шиномонтаж делят все, кто был на смене при создании наряда. Включено — наряд ставят на пост, а в наряд кнопкой «Мастера наряда» добавляют тех, кто на нём работает: делят только они. Мойка всегда назначается на сотрудника в строке.')));
  }
  out.push(card('sound', 'Звук «Зарплата!»',
    check('Играть звук, когда нажимают «Зарплата за смену»', m.salary_sound, (v) => sw('salary_sound', v)),
    hint('Звучит на этом компьютере, на вкладке «Сотрудники». Сохраняется сразу.')));
  const base = [['revenue', 'от выручки'], ['minus', 'от выручки минус расходники']];
  out.push(card('salary', 'От чего считается зарплата',
    h('div', {class: 'st-grid'}, m.bases.map((b) => [h('span', {class: 'st-glabel'}, b.title), seg(base, b.value, (v) => sw('salary_base_' + b.direction, v), b.title)])),
    hint('Выручка — сумма услуги после всех скидок. Минус расходники — то же, но без стоимости материалов услуги. Товары наряда (вентиль, ароматизатор): при «от выручки» процент идёт и с них, при «минус расходники» — нет. Не платить с одной позиции: «Прайс» → «Свойства позиций» → «Зарплата».'),
    h('div', {class: 'st-grid'}, h('span', {class: 'st-glabel'}, 'Администратор'), seg([['revenue', 'от всей суммы наряда'], ['minus', 'от суммы за вычетом расходников']], m.admin_base,
      (v) => sw('salary_base_admin', v), 'Администратор')),
    check('Администратору — его процент и с покраски дисков', m.admin_paint, (v) => sw('admin_paint', v)),
    check('Администратору — его процент и с остальных работ у партнёров (сварка, заказ шин)', m.admin_partner, (v) => sw('admin_partner', v)),
    hint('Мастерам с покраски и с работ у партнёров не начисляется. Нужно кому-то заплатить с одной работы — «Зарплата с этой работы» в её карточке.'),
    hint(m.admin_hint)));
  out.push(card('minimum', 'Минимум за смену',
    check('Минимум за смену: не добрал сделкой — доплата по часам', m.shift_minimum, (v) => sw('shift_minimum', v)),
    hint('Сумма минимума — за 24 часа, у каждого своя: «Настройки» → «Сотрудники». Час — 1/24 этой суммы: при 5 000 ₽ это 208,33 ₽. '
      + 'При закрытии смены: отработанные часы × цена часа против сделки с нарядов. Сделка больше — платится сделка, меньше — доплата разницы. '
      + 'Часы — по «Кто на смене» внутри смены. Можно поставить условие «если на участке не больше … человек». Выключено — только сделка.')));
  out.push(card('roles', 'Категории сотрудников',
    hint('Отмеченные услуги этой категории не начисляются. Их доля делится только между теми в наряде, кому начисляется: правку делал мастер — мастер и получает за неё полный процент. Категорию сотруднику ставят в «Настройки» → «Сотрудники».'),
    hint('Правки сохраняются сразу и действуют на следующие оплаты. Уже начисленное не пересчитывается.'),
    rolesEditor()));
  return out;
}

function rolesEditor() {
  const roles = st.d.roles;
  if (!roles.some((r) => r.id === st.roleId)) st.roleId = roles.length ? roles[0].id : null;
  const right = h('div', {class: 'st-role'});
  const role = st.role && st.role.id === st.roleId ? st.role : null;
  if (!role && st.roleId) loadRole(st.roleId);
  if (role) {
    const groups = role.groups;
    const names = new Set(role.excluded);
    const save = () => run('POST', `/api/settings/role/${role.id}/excluded`, {names: [...names]}).then(() => loadRole(role.id));
    right.append(...[h('div', {class: 'st-role-t'}, `«${role.title}»: отметьте услуги, с которых НЕ начислять`),
      role.places.length ? h('div', {class: 'st-grid'}, h('span', {class: 'st-glabel'}, 'Где работают все в этой категории'), seg(role.places, role.place, (v) =>
        run('POST', `/api/settings/role/${role.id}/flag`, {name: 'place', value: v}).then(() => loadRole(role.id)), 'Где работает')) : null,
      check('Может стоять на смене один (без мастера)', role.alone, (v) => run('POST', `/api/settings/role/${role.id}/flag`, {name: 'alone', value: v})),
      check('Администратор: свой процент с выручки, работу не делит', role.admin, (v) =>
        run('POST', `/api/settings/role/${role.id}/flag`, {name: 'admin', value: v}).then(() => loadRole(role.id))),
      role.note ? hint(role.note) : null,
      groups.map((g) => [g.title ? h('div', {class: 'st-col-t'}, g.title) : null,
        h('div', {class: 'st-svc'}, g.names.map((n) => check(n, names.has(n), (v) => { if (v) names.add(n); else names.delete(n); save(); })))]),
      role.admin_note ? hint(role.admin_note) : null,
      role.gone.length ? hint('Нет в прайсе, но исключены: ' + role.gone.join(', ')) : null].flat(Infinity).filter(Boolean));
  } else if (!roles.length) right.append(h('p', {class: 'st-empty'}, 'Добавьте категорию слева'));
  const left = h('div', {class: 'st-col st-role-list'},
    listBox(roles.map((r) => ({value: r.id, text: r.title, sub: r.excluded ? `без ${r.excluded}` : ''})), st.roleId,
      (id) => { st.roleId = id; loadRole(id); }, {label: 'Категории'}),
    h('div', {class: 'st-vbtns'},
      btn('Добавить', async () => {
        const title = await askText('Новая категория', 'Название категории', '', 'Добавить');
        if (!title) return;
        const res = await run('POST', '/api/settings/role', {title});
        if (res && res.id) { st.roleId = res.id; loadRole(res.id); }
      }),
      btn('Переименовать', async () => {
        if (!role) return;
        const title = await askText('Категория', 'Новое название', role.title, 'Переименовать');
        if (!title) return;
        await run('POST', `/api/settings/role/${role.id}/rename`, {title});
        loadRole(role.id);
      }),
      btn('Удалить', async () => {
        if (!role) return;
        let q = `Удалить категорию «${role.title}»?`;
        if (role.employees) q += ` Сотрудников в ней: ${role.employees}. Им станет начисляться со всех услуг, как мастеру.`;
        if (!await ask('Удалить категорию', q, 'Удалить', true)) return;
        st.roleId = null; st.role = null;
        run('POST', `/api/settings/role/${role.id}/delete`, {});
      })));
  return h('div', {class: 'st-split st-roles'}, left, right);
}
async function loadRole(id) {
  const res = await act(() => sapi('GET', `/api/settings/role/${id}`));
  if (!res || st.roleId !== id) return;
  st.role = res;
  if (st.page === 'masters') {
    const keep = $('scroll').scrollTop;
    drawPage();
    $('scroll').scrollTop = keep;
  }
}

// --- Смена и касса -----------------------------------------------------------------
function pageShift() {
  const time = h('input', {class: 'field st-num' + (st.bad.has('shift_autoclose_time') ? ' st-bad' : ''), id: 'f-shift_autoclose_time',
    list: 'closeTimes', value: st.form.shift_autoclose_time || '', autocomplete: 'off', 'aria-label': 'Время закрытия',
    oninput: (e) => { st.form.shift_autoclose_time = e.target.value; markDirty(); }});
  return [
    card('autoclose', 'Автоматическое закрытие смены',
      flagOf('shift_autoclose_enabled', 'Закрывать забытую смену автоматически'),
      grid([['shift_autoclose_time', time, 'Время закрытия']]),
      h('datalist', {id: 'closeTimes'}, st.d.autoclose_times.map((t) => h('option', {value: t}))),
      flagOf('shift_report_to_telegram', 'Отправлять сводку по смене в Telegram')),
    card('discount', 'Скидка в наряде',
      h('div', {class: 'st-inline'}, h('span', {class: 'st-label'}, 'От'), discountField('min', 0), h('span', {class: 'st-label'}, 'до'), discountField('max', 1), h('span', {class: 'muted'}, '%')),
      hint('Больше этого в наряде не поставить — ни на весь наряд, ни на одну услугу. Без скидки — можно всегда. Сохраняется сразу.\nСкидку заказчика и скидку клиента это не меняет. Отдельной услуге предел ставят в «Прайсе» — «Макс. скидка».')),
    card('money', 'Деньги под паролем',
      flagOf('cash_pin', 'Спрашивать ПИН администратора: депозиты, оплата партнёрам'),
      hint('Зарплату без ПИНа не выдать в любом случае. Приходные и расходные ордера и оплата нарядов ПИНа не просят.')),
    card('cash', 'Статьи кассовых ордеров',
      hint('Из этих списков выбирают статью в приходном и расходном ордере. Убранная статья остаётся у уже проведённых ордеров. Выдача зарплаты всегда идёт статьёй «Зарплата».'),
      h('div', {class: 'st-cols'}, cashBox('out', 'Статьи расхода'), cashBox('in', 'Статьи прихода')),
      hint('При открытии смены вводят, сколько наличных в кассе, при закрытии — пересчитывают. Без пересчёта смену из программы не закрыть.')),
  ];
}
const discountField = (name, at) => liveField(st.d.discount[at], (v) => sapi('POST', '/api/settings/discount', {name, value: v}),
  {'aria-label': name === 'min' ? 'Скидка от, %' : 'Скидка до, %', inputmode: 'numeric', maxlength: 3});
function cashBox(kind, title) {
  const names = st.d.cash[kind];
  const sk = 'cash' + kind;
  return h('div', {class: 'st-col'}, h('div', {class: 'st-col-t'}, title),
    listBox(names, st.sel[sk], (v) => { st.sel[sk] = v; drawPage(); }, {label: title}),
    btns(btn('+ Статья', async () => {
      const name = ((await askText('Касса', 'Название статьи', '', 'Добавить')) || '').trim();
      if (!name || names.includes(name)) return;
      run('POST', '/api/settings/cash', {kind, names: [...names, name]});
    }), btn('Убрать', () => {
      if (!st.sel[sk] || !names.includes(st.sel[sk])) return;
      if (names.length === 1) { toast('Нужна хотя бы одна статья', true); return; }
      run('POST', '/api/settings/cash', {kind, names: names.filter((n) => n !== st.sel[sk])});
    })));
}

// --- Способы оплаты (02.12.2026) --------------------------------------------------------
// Правки копятся в st.pay и уходят кнопкой «Сохранить способы» целиком
const DIR_TITLES = [['tire', 'Шиномонтаж'], ['wash', 'Мойка'], ['shop', 'Магазин']];
function pagePayments() {
  if (!st.pay || st.payFrom !== st.d.payments) {
    st.pay = st.d.payments.map((m) => Object.assign({}, m, {directions: [...m.directions]}));
    st.payFrom = st.d.payments;
    st.payDirty = false;
  }
  const list = st.pay;
  const sel = list.find((m) => m.id === st.sel.pay) || list[0];
  st.sel.pay = sel.id;
  const touch = () => { st.payDirty = true; drawPage(); };
  const kinds = st.d.pay_kinds;
  const titleOf = (m) => m.name + (m.shown ? '' : ' · скрыт') + (m.default ? ' · по умолчанию' : '');
  const subOf = (m) => {
    const k = (kinds.find((x) => x[0] === m.kind) || ['', ''])[1];
    const fee = m.kind === 'cash' ? '' : (m.fee_pct || m.fee_rub ? ` · комиссия ${m.fee_pct ? m.fee_pct + '%' : ''}${m.fee_pct && m.fee_rub ? ' + ' : ''}${m.fee_rub ? m.fee_rub + ' ₽' : ''}` : ' · без комиссии');
    return k + fee;
  };
  const move = (d) => {
    const i = list.indexOf(sel), j = i + d;
    if (j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    touch();
  };
  const num = (field, label) => h('input', {class: 'field st-num', inputmode: 'decimal', value: String(sel[field] || 0).replace('.', ','),
    'aria-label': label, disabled: sel.kind === 'cash' || null,
    oninput: (e) => { sel[field] = e.target.value.replace(',', '.'); st.payDirty = true; $('paySave').classList.add('accent'); }});
  const editor = h('div', {class: 'st-col'},
    line('Название', h('input', {class: 'field', value: sel.name, maxlength: 40, 'aria-label': 'Название способа',
      oninput: (e) => { sel.name = e.target.value; st.payDirty = true; $('paySave').classList.add('accent'); },
      onchange: () => drawPage()})),
    line('Вид', sel.builtin ? h('b', {}, (kinds.find((x) => x[0] === sel.kind) || ['', ''])[1])
      : seg(kinds, sel.kind, (k) => { sel.kind = k; touch(); }, 'Вид оплаты')),
    hint(sel.kind === 'cash' ? 'Наличные попадают в кассу смены. Комиссии у наличных нет.'
      : 'Мимо кассы смены: деньги идут на счёт. Комиссия банка считается с суммы, прошедшей этим способом.'),
    sel.kind === 'cash' ? null : grid([['pay-pct', num('fee_pct', 'Комиссия, %'), 'Комиссия, %'], ['pay-rub', num('fee_rub', 'Комиссия, ₽ за оплату'), 'Плюс ₽ за каждую оплату']]),
    sel.kind === 'cash' ? null : check('Зарплата — от суммы после комиссии банка', sel.salary_net, (v) => { sel.salary_net = v; touch(); }),
    sel.kind === 'cash' ? null : check('Спрашивать номер операции / чека терминала', sel.ask_ref, (v) => { sel.ask_ref = v; touch(); }),
    check('Показывать в окне оплаты', sel.shown, (v) => { sel.shown = v; touch(); }),
    check('Выбран по умолчанию', sel.default, (v) => { list.forEach((m) => { m.default = false; }); sel.default = v; touch(); }),
    h('div', {class: 'st-col-t'}, 'Где доступен (ничего не отмечено — везде)'),
    h('div', {class: 'st-btns'}, DIR_TITLES.map(([d, t]) => check(t, sel.directions.includes(d), (v) => {
      sel.directions = v ? [...sel.directions, d] : sel.directions.filter((x) => x !== d); touch(); }))));
  return [card('list', 'Способы оплаты',
    hint('Кнопки в окне оплаты — эти способы, в этом порядке. «Раздельно» — 2–3 части любыми способами (ППР + карта + наличные). Наличные и карту убрать нельзя: их можно переименовать или скрыть. Переименование не меняет уже пробитые наряды.'),
    h('div', {class: 'st-cols'},
      h('div', {class: 'st-col'}, listBox(list.map((m) => ({value: m.id, text: titleOf(m), sub: subOf(m)})), sel.id,
        (v) => { st.sel.pay = v; drawPage(); }, {label: 'Способы оплаты'}),
      btns(btn('+ Способ', () => {
        const id = 'new' + Date.now();
        list.push({id, name: 'Новый способ', kind: 'card', fee_pct: 0, fee_rub: 0, salary_net: false, ask_ref: false,
          directions: [], shown: true, default: false, builtin: false});
        st.sel.pay = id;
        touch();
      }), btn('Выше', () => move(-1)), btn('Ниже', () => move(1)),
      sel.builtin ? null : btn('Убрать', () => {
        if (!confirm(`Убрать «${sel.name}»? Пробитые им наряды останутся с этим названием.`)) return;
        list.splice(list.indexOf(sel), 1);
        st.sel.pay = null;
        touch();
      }))),
      editor),
    btns(h('button', {type: 'button', class: 'btn lg' + (st.payDirty ? ' accent' : ''), id: 'paySave', onclick: async () => {
      const res = await run('POST', '/api/settings/payments', {methods: list.map((m) => Object.assign({}, m, {id: m.id.startsWith('new') ? '' : m.id}))});
      if (res) { st.pay = null; }
    }}, 'Сохранить способы'),
    st.payDirty ? btn('Отменить правки', () => { st.pay = null; drawPage(); }) : null))];
}

// --- Клиенты и календарь -----------------------------------------------------------------
function pageClients() {
  const groups = st.d.groups_list;
  const sel = groups.find((g) => g.id === st.sel.group) || null;
  const need = () => { if (!sel) toast('Выберите группу в списке'); return sel; };
  return [
    card('groups', 'Группы клиентов',
      hint('Кому предлагать допы, а кому — только то, за чем приехал. Группу ставят в наряде или в карточке клиента кнопкой «⋯» рядом с именем: на экране видно только значок, код и название — лишь когда нажмёшь. Группы не уходят с этого компьютера: их нет ни на сервере, ни в личном кабинете, ни на чеке. Правки здесь сохраняются сразу.'),
      h('div', {class: 'st-tablebox'}, h('table', {class: 'table st-table'},
        h('thead', {}, h('tr', {}, h('th', {class: 'st-code'}, 'Код'), h('th', {}, 'Группа'), h('th', {}, 'Как говорить'))),
        h('tbody', {}, groups.map((g) => h('tr', {'aria-selected': String(g.id === st.sel.group),
          onclick: () => { st.sel.group = g.id; drawPage(); }, ondblclick: () => groupForm(g)},
        h('td', {class: 'st-code'}, h('b', {}, g.code)), h('td', {}, g.title), h('td', {class: 'st-wrap'}, g.hint)))))),
      btns(btn('Добавить', () => groupForm(null)), btn('Изменить', () => { if (need()) groupForm(sel); }),
        btn('Удалить', async () => {
          if (!need()) return;
          const res = await act(() => sapi('GET', `/api/settings/group/${sel.id}`));
          if (!res) return;
          let q = `Удалить группу ${sel.code} «${sel.title}»?`;
          if (res.clients) q += ` В ней клиентов: ${res.clients}. Они останутся без группы.`;
          if (!await ask('Удалить группу', q, 'Удалить', true)) return;
          st.sel.group = null;
          run('POST', `/api/settings/group/${sel.id}/delete`, {}, 'Группа удалена');
        }))),
    clientDiscount(),
    pageCalendar(),
  ];
}
// Скидка клиента (04.12.2026): начальная и накопительная — +1% за каждую оплаченную сумму
function clientDiscount() {
  const c = st.d.client_discount;
  const post = (name, value) => run('POST', '/api/settings/client-discount', {name, value});
  const field = (name, label) => h('input', {class: 'field st-num', value: String(c[name]), inputmode: 'numeric', autocomplete: 'off',
    'aria-label': label, onchange: (e) => post(name, e.target.value)});
  const word = (t) => h('span', {}, t);
  const at = Math.min(c.max, c.start + 2);
  return card('discount', 'Скидка клиента',
    h('div', {class: 'st-inline'}, word('Клиенту с именем и телефоном — сразу'), field('start', 'Начальная скидка, %'), word('%')),
    check('Накопительная скидка', c.on, (v) => post('on', v)),
    c.on ? h('div', {class: 'st-inline'}, word('+1% за каждые'), field('step', 'За какую сумму растёт на 1%, ₽'),
      word('₽, которые клиент оплатил, но не больше'), field('max', 'Наибольшая скидка, %'), word('%')) : null,
    c.on && at > c.start ? h('p', {class: 'st-note'}, `Например: оплатил ${((at - c.start) * c.step).toLocaleString('ru-RU')} ₽ — скидка ${at}%`) : null,
    hint((c.on ? 'Считаются все оплаченные наряды клиента, и прошлые тоже. Возвраты вычитаются, наряды заказчиков-организаций не считаются.\n' : '')
      + 'Встаёт в новый наряд сама. Если там есть другая скидка, действует большая. Сохраняется сразу.'));
}

// --- Шиномонтаж: хранение шин -------------------------------------------------------
function pageTireStorage() {
  return [
    card('storage', 'Хранение и сезон',
      hint('По этим числам приложение само пишет владельцам: что заканчивается хранение и что пора переобуваться. Пишет только тем, кто подключил напоминания в кабинете.\nСрок выдачи со склада — за сколько дней клиент должен записаться, если просит привезти свой комплект. Ближайшие дни в приложении при этом закрыты. 0 — выдавать в любой день.'),
      grid([['storage_months', numOf('storage_months')], ['storage_warn_days', numOf('storage_warn_days')],
        ['storage_lead_days', numOf('storage_lead_days')]]),
      hint('Вызов со склада — отсчёт со следующего дня: 13-го при 2 — запись с 16-го.'),
      flagOf('season_reminders_enabled', 'Звать на сезонную перекидку'),
      grid([['season_autumn_at', fieldOf('season_autumn_at', {class: 'field st-num' + (st.bad.has('season_autumn_at') ? ' st-bad' : ''), placeholder: 'дд.мм'})],
        ['season_spring_at', fieldOf('season_spring_at', {class: 'field st-num' + (st.bad.has('season_spring_at') ? ' st-bad' : ''), placeholder: 'дд.мм'})]])),
    // Старая программа (владелец 18.12.2026): сама программа её не ищет — только эти кнопки
    card('oldbase', 'Хранение из старой программы',
      hint('Программа сама старую базу не ищет и со старой программой никак не связана. Нужно перенести хранение — положите папку «старая» с файлом tire_shop.db рядом с программой и нажмите «Найти старую базу».'),
      h('p', {class: 'st-status', id: 'oldStatus'}, ''),
      btns(btn('Найти старую базу', oldBaseFind),
        btn('Взять хранение', oldBaseTake, '', {id: 'oldTake', hidden: true}),
        btn('Начать с чистого листа…', oldBaseStartOver, 'danger', {id: 'oldWipe', hidden: true}))),
    // Фото колёс при сдаче (решение владельца 29.11.2026): выключено — у мастеров нет вкладки
    card('storagephoto', 'Фото колёс при сдаче',
      hint('Мастера в кабинете на телефоне (вкладка «Хранение») снимают каждое колесо принятого комплекта и отмечают: «Без повреждений», «Царапина»… Снимать не обязательно. Фото видно здесь, в «Хранении шин» → «Фото при сдаче».'),
      check('Фото колёс при сдаче на хранение', !!st.form.storage_photo_enabled, (v) => {
        st.form.storage_photo_enabled = v;
        markDirty();
        drawPage();
      }),
      st.form.storage_photo_enabled ? flagOf('storage_photo_client', 'Показывать эти фото клиенту в личном кабинете') : null),
  ];
}
function oldStatus(text, ok) {
  const el = $('oldStatus');
  if (el) { el.textContent = text; el.className = 'st-status' + (ok === true ? ' ok' : ok === false ? ' bad' : ''); }
}
async function oldBaseFind() {
  const r = await act(() => sapi('GET', '/api/settings/oldbase'));
  if (!r) return;
  for (const id of ['oldTake', 'oldWipe']) { const b = $(id); if (b) b.hidden = !r.found; }
  if (!r.found) { oldStatus('Старой базы рядом с программой нет', false); return; }
  oldStatus(`Нашлась: ${r.path}. На хранении ${r.stored}, выдано ${r.released}, последняя приёмка ${r.last}`, true);
}
async function oldBaseTake() {
  if (!await ask('Хранение из старой программы', 'Добавить комплекты, которых здесь ещё нет? Наряды и всё остальное не трогаются.', 'Добавить')) return;
  const r = await act(() => sapi('POST', '/api/settings/oldbase/take', {}));
  if (r) { oldStatus(r.message, true); toast(r.message); }
}
async function oldBaseStartOver() {
  if (!await ask('Начать с чистого листа', 'Стереть наряды, смены, кассу, зарплату, клиентов, записи и задачи здесь и на сервере, а хранение взять из старой программы? Сотрудники, прайс и настройки останутся. Нужно разрешение на сервере.', 'Стереть и взять хранение', true)) return;
  const r = await act(() => sapi('POST', '/api/settings/oldbase/start-over', {}));
  if (r) { oldStatus(r.message, true); toast(r.message); for (const id of ['oldTake', 'oldWipe']) { const b = $(id); if (b) b.hidden = true; } }
}
function groupForm(group) {
  const code = h('input', {class: 'field st-short', value: group ? group.code : '', maxlength: 10, 'aria-label': 'Код'});
  const title = h('input', {class: 'field', value: group ? group.title : '', maxlength: 100, 'aria-label': 'Название'});
  const how = h('input', {class: 'field', value: group ? group.hint : '', maxlength: 300, 'aria-label': 'Как говорить'});
  openSt('Группа клиентов', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => sapi('POST', group ? `/api/settings/group/${group.id}` : '/api/settings/group',
      {code: code.value, title: title.value, hint: how.value}));
    if (!res) return;
    closeModal();
    run('GET', '/api/settings/state', undefined, 'Группа сохранена');
  }}, h('label', {}, 'Код'), code, h('span', {class: 'hint'}, 'Например, 11'), h('label', {}, 'Название'), title,
  h('label', {}, 'Как говорить'), how,
  h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить'))));
  code.focus();
}

// Разделы задач — на странице «Клиенты и календарь»
function pageCalendar() {
  const rows = st.d.sections;
  const sel = rows.find((r) => r.key === st.sel.section) || null;
  const need = () => { if (!sel) toast('Выберите раздел в списке'); return sel; };
  let where = st.sel.where || 'Шиномонтаж';
  return [card('sections', 'Разделы задач',
    hint('Встроенные разделы можно переименовать и скрыть, свои — добавить («От контрагента», «Закупка») и перекрасить. Удалить нельзя: у старых задач раздел остаётся, а в новых скрытый не предлагается. «Рабочую» не скрыть — в неё попадают задачи без раздела.\nКому уходят задачи каждого раздела — в «Telegram». Правки сохраняются сразу и доходят до дашборда при обмене.'),
    h('div', {class: 'st-tablebox'}, h('table', {class: 'table st-table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Раздел'), h('th', {}, 'Где'), h('th', {}, 'В новых задачах'))),
      h('tbody', {}, rows.map((r) => h('tr', {'aria-selected': String(r.key === st.sel.section),
        onclick: () => { st.sel.section = r.key; drawPage(); }, ondblclick: () => { st.sel.section = r.key; rename(r); }},
      h('td', {}, h('span', {class: 'st-tag', style: `color:${r.fg};background:${r.bg}`}, r.title)),
      h('td', {}, r.where), h('td', {class: r.hidden ? 'tone-muted' : ''}, r.state)))))),
    btns(btn('+ Раздел', async () => {
      const title = await askText('Новый раздел', 'Название', '', 'Добавить', 'Например, «От контрагента» или «Закупка»');
      if (title === null) return;
      const res = await run('POST', '/api/settings/section', {title, where: st.d.section_where ? where : null});
      if (res && res.key) { st.sel.section = res.key; drawPage(); }
    }), btn('Переименовать', () => { if (need()) rename(sel); }),
    btn('Другой цвет', () => { if (need()) run('POST', '/api/settings/section/color', {section: sel.key}); }),
    btn('Скрыть / показать', () => { if (need()) run('POST', '/api/settings/section/hidden', {section: sel.key}); }),
    st.d.section_where ? h('span', {class: 'st-inline'}, h('span', {class: 'muted'}, 'новый — для'),
      h('select', {class: 'field st-select', 'aria-label': 'Новый раздел — для', onchange: (e) => { where = e.target.value; st.sel.where = where; }},
        st.d.section_where.map((v) => h('option', {value: v, selected: v === where || null}, v)))) : null))];

  async function rename(row) {
    const title = await askText('Переименовать', 'Новое название', row.title, 'Переименовать');
    if (title === null) return;
    run('POST', '/api/settings/section/rename', {section: row.key, title});
  }
}

// --- Контрагенты --------------------------------------------------------------------
async function loadParties() {
  const p = st.party;
  const res = await act(() => sapi('GET', `/api/settings/parties?direction=${p.dir}&q=${enc(p.q)}`));
  if (!res) return;
  p.list = res;
  p.dir = res.direction;
  if (p.uid && !res.rows.some((r) => r.uid === p.uid) && !p.q) { p.uid = null; p.data = null; }
  if (st.page.startsWith('parties_')) drawPartyList();
}
async function loadParty(uid) {
  const p = st.party;
  p.uid = uid;
  p.data = null;
  if (uid) {
    const res = await act(() => sapi('GET', `/api/settings/party?uid=${enc(uid)}`));
    if (!res || p.uid !== uid) return;
    p.data = res;
    // Открыли или сохранили того, кого в этой вкладке нет, — показываем его вкладку
    if (!res['is_' + p.role]) p.role = res.is_customer ? 'customer' : 'executor';
  }
  p.form = Object.fromEntries((p.list ? p.list.fields : []).map(([k]) => [k, p.data ? p.data.values[k] : '']));
  partyRoles(p);
  if (st.page.startsWith('parties_')) { drawPartyList(); drawPartyForm(); }
}
const PARTY_TITLES = {tire: 'Контрагенты шиномонтажа', wash: 'Контрагенты мойки', shop: 'Контрагенты магазина'};
const PARTY_HINTS = {tire: 'Поставщики шин и расходников, правка дисков, партнёры шиномонтажа.',
  wash: 'Поставщики химии и расходников мойки.', shop: 'Поставщики товаров магазина.'};
// Контрагенты — у каждого направления свои: направление задаёт сама страница
function pageParties(dir) {
  if (st.party.dir !== dir) st.party = {dir, role: st.party.role, uid: null, q: '', data: null, list: null, form: null};
  const p = st.party;
  p.role = p.role || 'customer';
  if (!p.list) { loadParties().then(() => loadParty(p.uid)); }
  // Вернулись в раздел или страница перерисовалась — список и карточка рисуются заново
  else queueMicrotask(() => { drawPartyList(); drawPartyForm(); });
  const search = h('input', {class: 'field', type: 'search', placeholder: 'Поиск контрагента', value: p.q, autocomplete: 'off', 'aria-label': 'Поиск контрагента',
    oninput: debounce((e) => { p.q = e.target.value.trim(); loadParties(); }, 200)});
  return [card('main', PARTY_TITLES[dir],
    hint('Заказчики привозят машины и платят с депозита — их выбирают в наряде. Исполнителям отдаём работу — их выбирают в задачах и работах у партнёра. '
      + PARTY_HINTS[dir]),
    h('div', {class: 'st-parties'},
      h('div', {class: 'st-col st-party-list'}, h('div', {id: 'partyRoles'}), search, h('div', {id: 'partyList'}), btn('+ Добавить', () => { loadParty(null).then(() => { const f = $('pf-name'); if (f) f.focus(); }); }, 'wide')),
      h('div', {class: 'st-party', id: 'partyForm'})))];
}
// Кто он: исполнитель (отдаём ему работу), заказчик (его машины, депозит) или оба
function partyRoles(p) {
  const d = p.data;
  Object.assign(p.form, {is_executor: d ? d.is_executor : p.role === 'executor', is_customer: d ? d.is_customer : p.role === 'customer',
    discount_percent: d ? String(d.discount || 0) : '0'});
}
function drawPartyList() {
  const p = st.party, box = $('partyList');
  if (!box || !p.list) return;
  // Заказчики и исполнители — порознь (решение владельца 03.12.2026)
  const of = (role) => p.list.rows.filter((r) => r[role]);
  $('partyRoles').replaceChildren(seg([['customer', `Заказчики · ${of('customer').length}`], ['executor', `Исполнители · ${of('executor').length}`]], p.role,
    (role) => { p.role = role; loadParty(null); }, 'Кого показать'));
  box.replaceChildren(listBox(of(p.role).map((r) => ({value: r.uid, text: r.name, sub: r.kind})), p.uid, (uid) => loadParty(uid),
    {label: p.role === 'customer' ? 'Заказчики' : 'Исполнители', cls: 'st-plist',
      empty: p.q ? 'Ничего не нашлось' : p.role === 'customer' ? 'Заказчиков пока нет' : 'Исполнителей пока нет'}));
}
function drawPartyForm() {
  const p = st.party, box = $('partyForm');
  if (!box || !p.list) return;
  if (!p.form) { p.form = Object.fromEntries(p.list.fields.map(([k]) => [k, ''])); partyRoles(p); }
  if (p.form.is_executor === undefined) partyRoles(p);
  const hintEl = h('p', {class: 'st-hint st-tghint'}, p.data ? p.data.hint : 'Ник в Telegram, например @ivan_shiny. Задача с этим контрагентом придёт ему лично — если он нажал «Старт» у бота.');
  const form = h('div', {class: 'st-grid st-pform'});
  for (const [k, title] of p.list.fields) {
    const el = h('input', {class: 'field', id: 'pf-' + k, value: p.form[k] || '', autocomplete: 'off', 'aria-label': title, maxlength: k === 'note' ? 500 : 200,
      oninput: (e) => { p.form[k] = e.target.value; }});
    if (k === 'telegram') el.addEventListener('change', async () => {
      const r = await act(() => sapi('GET', '/api/settings/party/hint?nick=' + enc(el.value)));
      if (r) hintEl.textContent = r.hint;
    });
    form.append(h('label', {for: 'pf-' + k}, title), el);
    if (k === 'telegram') form.append(hintEl);
    if (k === 'name') {
      form.append(h('span', {class: 'st-label'}, 'Кто он'), h('div', {class: 'st-checks st-row-checks'},
        check('Исполнитель — отдаём ему работу', p.form.is_executor, (v) => { p.form.is_executor = v; drawPartyForm(); }),
        check('Заказчик — привозит машины, платит с депозита', p.form.is_customer, (v) => { p.form.is_customer = v; drawPartyForm(); })));
      if (p.form.is_customer) form.append(h('label', {for: 'pf-discount'}, 'Скидка ему, %'),
        h('div', {class: 'st-inline'}, h('input', {class: 'field st-num', id: 'pf-discount', value: p.form.discount_percent, inputmode: 'numeric',
          'aria-label': 'Скидка ему, %', oninput: (e) => { p.form.discount_percent = e.target.value; }}),
        h('span', {class: 'muted'}, 'сама встаёт в его наряды')));
    }
  }
  const d = p.data;
  // Депозит — у заказчика, когда карточка сохранена
  const deposit = p.form.is_customer ? [h('div', {class: 'st-col-t st-gap'}, 'Депозит заказчика'),
    d && d.is_customer ? depositBlock(d.uid) : h('p', {class: 'st-hint'}, 'Сохраните карточку — появится депозит: пополнить, вернуть, акт.')] : [];
  const executor = p.form.is_executor || (d && d.offerings.length);
  const need = () => { if (!d) toast('Сначала выберите или сохраните контрагента'); return d; };
  box.replaceChildren(form,
    btns(btn(d ? 'Сохранить карточку' : 'Сохранить нового', async () => {
      const res = await act(() => sapi('POST', '/api/settings/party', {uid: d ? d.uid : null, values: p.form, direction: p.dir}));
      if (!res) return;
      toast(res.message);
      await loadParties();
      await loadParty(res.uid);
      reload(false);
    }, d ? '' : 'accent'), btn('+ Задача с ним', () => { if (need()) taskForm(d); }),
    d ? btn('Удалить', async () => {
      if (!await ask('Контрагенты', `Удалить «${d.values.name}»?`, 'Удалить', true)) return;
      const res = await act(() => sapi('POST', '/api/settings/party/delete', {uid: d.uid}));
      if (!res) return;
      toast(res.message);
      await loadParties();
      await loadParty(null);
      reload(false);
    }) : null),
    ...deposit,
    executor ? h('div', {class: 'st-col-t st-gap'}, 'Его услуги (работы у партнёра)') : '',
    executor ? h('div', {class: 'st-tablebox'}, h('table', {class: 'table st-table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Услуга'), h('th', {class: 'num'}, 'Наша'), h('th', {class: 'num'}, 'Его'), h('th', {}, 'Зарплата'))),
      h('tbody', {}, (d ? d.offerings : []).map((o) => h('tr', {'aria-selected': String(o.uid === st.sel.offer),
        onclick: () => { st.sel.offer = o.uid; drawPartyForm(); }, ondblclick: () => offeringForm(d, o.uid)},
      h('td', {class: 'st-wrap'}, o.name), h('td', {class: 'num'}, o.our), h('td', {class: 'num'}, o.theirs), h('td', {class: 'st-wrap'}, o.salary))))),
      d && d.offerings.length ? null : h('p', {class: 'st-empty'}, d ? 'Постоянных услуг нет' : 'Выберите контрагента')) : '',
    executor ? btns(btn('+ Услуга', () => { if (need()) offeringForm(d, null); }),
      btn('Изменить', () => { if (need() && st.sel.offer && d.offerings.some((o) => o.uid === st.sel.offer)) offeringForm(d, st.sel.offer); }),
      btn('Убрать', async () => {
        const o = d && d.offerings.find((x) => x.uid === st.sel.offer);
        if (!o) return;
        if (!await ask('Услуги партнёра', `Убрать «${o.name}»?`, 'Убрать', true)) return;
        const res = await act(() => sapi('POST', '/api/settings/offering/delete', {uid: o.uid}));
        if (res) loadParty(d.uid);
      }), btn('+ Работа у партнёра', () => { if (need()) jobForm(d); })) : '',
    h('div', {class: 'st-col-t st-gap'}, 'Задачи и поставки'),
    h('div', {class: 'st-list st-tasks'}, (d && d.tasks.length ? d.tasks : []).map((t) => h('div', {class: 'st-item st-static'}, h('span', {class: 'st-item-t'}, t))),
      d && d.tasks.length ? null : h('p', {class: 'st-empty'}, d ? 'Задач с ним нет' : '—')));
}

// Блок «Зарплата с этой работы» (как SalaryBlock старого окна)
function salaryBlock(f, rule) {
  rule = Object.assign({to: f.sal_none, mode: f.default_mode, value: '', people: []}, rule || {});
  const box = h('div', {class: 'st-salary'});
  const value = h('input', {class: 'field st-num', value: rule.value || '', 'aria-label': 'Сколько', inputmode: 'decimal'});
  const mode = h('select', {class: 'field st-select', 'aria-label': 'Как'}, f.modes.map(([k, t]) => h('option', {value: k, selected: k === rule.mode || null}, t)));
  const people = new Set(rule.people || []);
  const draw = () => {
    box.replaceChildren(...[h('div', {class: 'st-col-t'}, 'Зарплата с этой работы'),
      line('Кому:', seg(f.salary_to, rule.to, (k) => { rule.to = k; draw(); }, 'Кому')),
      rule.to === f.sal_people ? h('div', {class: 'st-checks st-row-checks'}, f.people.map((p) =>
        check(p.name, people.has(p.id), (v) => { if (v) people.add(p.id); else people.delete(p.id); }))) : null,
      rule.to !== f.sal_none ? h('div', {class: 'st-inline'}, h('span', {}, 'Как:'), mode, h('span', {}, 'Сколько:'), value,
        h('span', {class: 'muted'}, '% или ₽; «вся маржа» — не нужно')) : null].filter(Boolean));
  };
  draw();
  box.rule = () => ({to: rule.to, mode: mode.value, value: value.value.trim(), people: [...people]});
  return box;
}

async function offeringForm(party, uid) {
  const f = await act(() => sapi('GET', `/api/settings/partner/form?party=${enc(party.uid)}`));
  if (!f) return;
  const o = uid ? f.offerings.find((x) => x.uid === uid) : null;
  let kind = o ? o.kind : 'work';
  const name = h('input', {class: 'field', value: o ? o.name : '', maxlength: 200, 'aria-label': 'Название'});
  const our = h('input', {class: 'field st-num', value: o ? o.our : '', inputmode: 'decimal', 'aria-label': 'Наша цена'});
  const theirs = h('input', {class: 'field st-num', value: o ? o.theirs : '', inputmode: 'decimal', 'aria-label': 'Цена партнёра'});
  const kindBox = h('div');
  const drawKind = () => kindBox.replaceChildren(seg(f.kinds, kind, (k) => { kind = k; drawKind(); }, 'Вид'));
  drawKind();
  const salary = salaryBlock(f, o ? o.salary : null);
  openSt('Услуга партнёра', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => sapi('POST', '/api/settings/offering', {party: party.uid, uid: o ? o.uid : null, name: name.value,
      kind, our: our.value, theirs: theirs.value, salary: salary.rule()}));
    if (!res) return;
    closeModal(); toast('Услуга сохранена'); loadParty(party.uid);
  }}, h('label', {}, 'Название'), name, h('label', {}, 'Вид'), kindBox,
  h('label', {}, 'Наша цена'), h('div', {class: 'st-inline'}, our, h('span', {class: 'st-label'}, 'Цена партнёра'), theirs),
  h('div', {class: 'full'}, salary),
  h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить'))), 'st-md');
  name.focus();
}

async function jobForm(party) {
  const f = await act(() => sapi('GET', `/api/settings/partner/form?party=${enc(party.uid)}`));
  if (!f) return;
  let kind = 'work';
  const needs = h('input', {type: 'checkbox'});
  const kindBox = h('div');
  const drawKind = () => { kindBox.replaceChildren(seg(f.kinds, kind, (k) => { kind = k; needs.checked = f.needs_client.includes(k); drawKind(); }, 'Вид')); };
  drawKind();
  const partySel = h('select', {class: 'field', 'aria-label': 'Партнёр'}, f.parties.map((p) => h('option', {value: p.uid, selected: p.uid === party.uid || null}, p.title)));
  partySel.disabled = true;     // из карточки контрагента — он и партнёр
  const offer = h('input', {class: 'field', list: 'offerList', maxlength: 200, autocomplete: 'off', 'aria-label': 'Услуга'});
  const offers = h('datalist', {id: 'offerList'}, f.offerings.map((o) => h('option', {value: o.name})));
  const plate = h('input', {class: 'field st-num', maxlength: 12, 'aria-label': 'Номер машины'});
  const client = h('input', {class: 'field', maxlength: 100, 'aria-label': 'Клиент'});
  const phone = h('input', {class: 'field st-mid', maxlength: 30, 'aria-label': 'Телефон', inputmode: 'tel'});
  const our = h('input', {class: 'field st-num', inputmode: 'decimal', 'aria-label': 'Цена клиенту'});
  const theirs = h('input', {class: 'field st-num', inputmode: 'decimal', 'aria-label': 'Цена партнёра'});
  const creator = h('select', {class: 'field', 'aria-label': 'Оформил'}, h('option', {value: ''}, '—'),
    f.people.map((p) => h('option', {value: p.id, selected: p.id === f.creator || null}, p.title)));
  const salaryHolder = h('div', {class: 'full'});
  let salary = salaryBlock(f, null);
  salaryHolder.append(salary);
  offer.addEventListener('change', () => {
    const o = f.offerings.find((x) => x.name === offer.value);
    if (!o) return;
    kind = o.kind; needs.checked = f.needs_client.includes(kind); drawKind();
    our.value = o.our; theirs.value = o.theirs;
    salary = salaryBlock(f, o.salary); salaryHolder.replaceChildren(salary);
  });
  openSt('Работа у партнёра', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => sapi('POST', '/api/settings/job', {party: party.uid, kind, name: offer.value, plate: plate.value,
      client: client.value, phone: phone.value, our: our.value, theirs: theirs.value, needs_client: needs.checked,
      creator_id: creator.value || null, salary: salary.rule()}));
    if (!res) return;
    closeModal(); toast(res.message); loadParty(party.uid);
  }}, h('label', {}, 'Вид'), kindBox, h('label', {}, 'Партнёр'), partySel,
  h('label', {}, 'Услуга'), offer, offers, h('span', {class: 'hint'}, 'Из списка партнёра — цены и зарплата подставятся; или напишите свою. Название — как в наряде и чеке.'),
  h('label', {}, 'Номер машины'), h('div', {class: 'st-inline'}, plate, h('span', {class: 'st-label'}, 'Клиент'), client),
  h('label', {}, 'Телефон'), phone,
  h('label', {}, 'Цена клиенту'), h('div', {class: 'st-inline'}, our, h('span', {class: 'st-label'}, 'Цена партнёра'), theirs, h('span', {class: 'muted'}, 'пусто — согласуем с партнёром')),
  h('span'), h('label', {class: 'st-check'}, needs, h('span', {}, 'Цену согласовать с клиентом, когда партнёр назовёт свою')),
  h('label', {}, 'Оформил'), creator, salaryHolder,
  h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, 'Оформить'))), 'st-md');
  offer.focus();
}

async function taskForm(party) {
  const f = await act(() => sapi('GET', `/api/settings/task/form?party=${enc(party.uid)}`));
  if (!f) return;
  const title = h('input', {class: 'field', maxlength: 200, 'aria-label': 'Что сделать'});
  const section = h('select', {class: 'field', 'aria-label': 'Раздел'}, f.sections.map(([k, t]) => h('option', {value: k, selected: k === f.section || null}, t)));
  const day = h('input', {class: 'field st-num', value: f.today, 'aria-label': 'День', placeholder: 'дд.мм.гггг'});
  const time = h('input', {class: 'field st-num', 'aria-label': 'Время с', placeholder: 'ЧЧ:ММ'});
  const end = h('input', {class: 'field st-num', 'aria-label': 'Время до', placeholder: 'ЧЧ:ММ'});
  const note = h('textarea', {class: 'field st-area', rows: 3, maxlength: 1000, 'aria-label': 'Подробности'});
  const personal = h('input', {type: 'checkbox', checked: true});
  openSt('Задача с контрагентом', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => sapi('POST', '/api/settings/task', {party: party.uid, title: title.value, section: section.value,
      day: day.value, time: time.value, end: end.value, note: note.value, personal: personal.checked}));
    if (!res) return;
    closeModal(); toast(res.message); loadParty(party.uid);
  }}, h('label', {}, 'Контрагент'), h('b', {}, party.values.name), h('label', {}, 'Что сделать'), title, h('label', {}, 'Раздел'), section,
  h('label', {}, 'День'), day, h('label', {}, 'Время'), h('div', {class: 'st-inline'}, h('span', {}, 'с'), time, h('span', {}, 'до'), end),
  h('label', {}, 'Подробности'), note,
  f.personal ? h('span') : null, f.personal ? h('label', {class: 'st-check'}, personal, h('span', {}, f.personal)) : null,
  h('span', {class: 'hint'}, 'Новая задача сразу уходит в Telegram — тем, кто отмечен у её раздела. Остальное — в «Календаре».'),
  h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить'))));
  title.focus();
}

// --- Реквизиты и печать -----------------------------------------------------------
// «Название и реквизиты»: название и короткое имя для шапки, ниже — реквизиты
function pageCompany() {
  const rest = st.d.company_fields.filter(([k]) => k !== 'company_name');
  const brand = fieldOf('brand_name', {maxlength: 30, placeholder: st.form.company_name || 'Заезд'});
  return [
    card('details', 'Название и реквизиты',
      grid([['company_name', fieldOf('company_name', {maxlength: 200}), 'Название'], ['brand_name', brand, 'Коротко — для шапки']]),
      h('p', {class: 'st-hint st-ghint'}, 'Пишется слева вверху вместо «Заезд», в заголовке окна и на чеке. До 30 знаков; пусто — берётся «Название».'),
      hint('Ниже — реквизиты. Печатаются в шапке чека и акта хранения. Переехали или сменили телефон — поправьте здесь, программу пересобирать не нужно. Пустое поле просто не печатается.'),
      grid(rest.map(([k, t]) => [k, fieldOf(k, {maxlength: 200}), t]))),
  ];
}
// «Печать и отчёты»: печать и папка отчётов
function printCards() {
  return [
    card('print', 'Печать',
      flagOf('label_printing_enabled', 'Печатать наклейки на комплекты шин'),
      grid([['label_size', selectOf('label_size', st.d.label_sizes)]]),
      flagOf('thermal_receipt_enabled', 'Печатать чек на термопринтер вместо листа A4'),
      grid([['thermal_receipt_width', selectOf('thermal_receipt_width', ['58', '80'])]]),
      hint('Печать идёт на принтер, назначенный в Windows основным. Если принтеров два, выбор конкретного добавим, когда будет известна модель.')),
    card('folder', 'Папка для сохранения отчётов',
      fieldOf('export_folder', {class: 'field st-wide' + (st.bad.has('export_folder') ? ' st-bad' : ''), placeholder: st.d.default_export, maxlength: 400}),
      hint('Путь к папке, например D:\\Отчёты. Если не заполнено, отчёты сохраняются в папку рядом с программой:\n' + st.d.default_export)),
  ];
}
// --- Связь с сервером ---------------------------------------------------------------
function syncBody() {
  // sync_key, а не key: key — ключ входа в настройки, иначе он затирался и просило ПИН (03.12.2026)
  return {url: st.form.sync_server_url, sync_key: st.form.sync_server_key, enabled: !!st.form.sync_enabled};
}
function syncStatus(text, ok) {
  const el = $('syncStatus');
  if (!el) return;
  el.textContent = text;
  el.className = 'st-status' + (ok === true ? ' ok' : ok === false ? ' bad' : '');
}
async function syncAction(path, wait) {
  syncStatus(wait);
  const res = await act(() => sapi('POST', path, syncBody()));
  if (!res) { syncStatus(''); return; }
  syncStatus(res.message, res.ok);
  // Проверка и обмен идут по сохранённым адресу и ключу — эти поля теперь сохранены
  for (const k of ['sync_server_url', 'sync_server_key', 'sync_enabled']) st.saved[k] = st.form[k];
  markDirty();
}
function planCard() {
  const p = st.d.plan;
  if (!p) return null;
  return card('plan', 'Тариф',
    h('p', {class: 'st-text'}, p.line),
    p.locked.length ? h('div', {class: 'st-checks'}, p.locked.map((x) => lockLine(x.title, x.lock))) : null,
    hint('Тариф меняет владелец в дашборде, раздел «Тариф». Программа узнаёт о нём при каждом обмене. Наряды, касса, прайс, сотрудники и зарплата работают всегда — даже без оплаты и без интернета.'));
}
// --- Классы машин (решение владельца 03.12.2026) -------------------------------------
function pageClasses() {
  const c = st.d.classes;
  const go = (body) => run('POST', '/api/settings/classes', body);
  const out = [];
  if (c.both) {
    out.push(card('mode', 'Раздельные или общие',
      seg([['separate', 'Раздельные'], ['common', 'Общие']], c.common ? 'common' : 'separate', async (m) => {
        const common = m === 'common';
        if (common === c.common) return;
        const ok = await ask(common ? 'Общие классы' : 'Раздельные классы', common
          ? 'Список классов станет один на шиномонтаж и мойку. Цены шиномонтажа для новых классов возьмём с похожих: у седана — как у легкового, у кроссовера, джипа и минивэна — как у джипа. Проверьте их в прайсе.'
          : 'У шиномонтажа и мойки снова будут свои списки. Прежние цены шиномонтажа вернутся.', common ? 'Сделать общими' : 'Разделить');
        if (ok) go({do: 'mode', common}); else drawPage();
      }, 'Классы машин'),
      hint(c.common ? 'Класс в наряде выбирают один раз — от него считаются цены и шиномонтажа, и мойки.'
        : 'У шиномонтажа и мойки свои классы: в наряде их выбирают отдельно.')));
  }
  for (const list of c.lists) out.push(classCard(c, list, go));
  return out;
}
function classCard(c, list, go) {
  const selKey = 'cls-' + list.name;
  const sel = list.rows.find((r) => r.key === st.sel[selKey]) || list.rows[0];
  const at = (extra) => Object.assign({list: list.name, class: sel.key}, extra);
  const title = h('input', {class: 'field', value: sel.title, maxlength: 30, 'aria-label': 'Название класса',
    onchange: (e) => go(at({do: 'rename', title: e.target.value}))});
  const form = (head, text, fields, okText, send) => {
    openSt(head, h('form', {class: 'form', onsubmit: async (e) => {
      e.preventDefault();
      const res = await act(() => sapi('POST', '/api/settings/classes', send()));
      if (!res) return;
      closeModal();
      reload();
    }}, text ? h('p', {class: 'st-text full'}, text) : null, fields,
    h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, okText))));
  };
  const pick = (rows, value, label) => h('select', {class: 'field', 'aria-label': label}, rows.map((r) => h('option', {value: r.key, selected: r.key === value}, r.title)));
  const add = () => {
    const name = h('input', {class: 'field', maxlength: 30, 'aria-label': 'Название класса'});
    const like = pick(list.rows, sel.key, 'Цены — как у');
    form('Новый класс', null, [h('label', {}, 'Название'), name, h('label', {}, 'Цены — как у'), like,
      h('span', {class: 'hint'}, 'Потом поправите в прайсе')], 'Добавить', () => ({do: 'add', list: list.name, title: name.value, like: like.value}));
    name.focus();
  };
  const remove = () => {
    const rest = list.rows.filter((r) => r !== sel);
    const to = pick(rest, rest[0].key, 'Перевести машины в класс');
    form(`Убрать «${sel.title}»`, 'В старых нарядах и отчётах класс останется. Добавите класс с тем же названием — вернётся со своими ценами.',
      [h('label', {}, 'Машины этого класса станут'), to], 'Убрать', () => at({do: 'remove', to: to.value}));
  };
  return card(list.name, list.title,
    h('div', {class: 'st-cols'},
      h('div', {class: 'st-col'}, listBox(list.rows.map((r) => ({value: r.key, text: r.title, sub: r.truck ? 'грузовой' : ''})), sel.key,
        (v) => { st.sel[selKey] = v; drawPage(); }, {label: list.title}),
      btns(list.rows.length < c.max ? btn('+ Класс', add) : null, btn('Выше', () => go(at({do: 'move', step: -1}))),
        btn('Ниже', () => go(at({do: 'move', step: 1}))), list.rows.length > 1 ? btn('Убрать', remove) : null)),
      h('div', {class: 'st-col'}, line('Название', title),
        list.truck ? check('Грузовой', sel.truck, (v) => go(at({do: 'truck', on: v}))) : null,
        hint(list.truck ? 'Грузовой — в прайсе диаметры R15–R19, на схеме спаренные задние колёса.' : 'Цены и время по классам — в прайсе мойки.'))));
}

// «Проверить обновления» (решение владельца 03.12.2026): сама программа узнаёт при обмене с сервером
function updateCard() {
  const status = h('p', {class: 'st-status', role: 'status'}, st.d.program_version ? `Стоит версия от ${st.d.program_version}.` : '');
  const say = (text, ok) => { status.textContent = text; status.className = 'st-status ' + (ok ? 'ok' : 'bad'); };
  const go = btn('Проверить обновления', async () => {
    go.disabled = true;
    status.textContent = 'Спрашиваем сервер…'; status.className = 'st-status';
    const res = await act(() => api('POST', '/api/update/check', {}));
    go.disabled = false;
    if (!res) { say('Проверить не получилось — попробуйте ещё раз', false); return; }
    if (!res.update) { say('Новых версий нет — у вас последняя', true); return; }
    sessionStorage.removeItem('update-later');
    drawUpdateStrip(res.update);
    say(`${res.update.title} — нажмите «Обновить» вверху`, true);
  });
  return card('update', 'Обновление программы',
    hint('Программа узнаёт о новой версии сама, за минуту-две. Вышла — вверху появится «Обновить».'),
    btns(go, btn('Что нового', () => nav(navHref('/news')))), status);
}
function pageSync() {
  return [planCard(), updateCard(), card('main', 'Приложение для клиентов',
    hint('Если обмен выключен, программа работает сама по себе — интернет ей не нужен.\nКогда обмен включён, записи переезжают на сервер: их меняют и приёмщик, и клиент из приложения, поэтому храниться они должны в одном месте. Без интернета записать будет нельзя — только посмотреть уже записанных. Наряды, оплата, зарплата и печать чеков интернета не касаются никогда.'),
    flagOf('sync_enabled', 'Обмениваться с сервером приложения'),
    grid([['sync_server_url', fieldOf('sync_server_url', {class: 'field st-wide', maxlength: 300})],
      ['sync_server_key', fieldOf('sync_server_key', {class: 'field st-wide', maxlength: 300})]]),
    btns(btn('Подключить по коду…', connectByCode), btn('Проверить связь', () => {
      if (!String(st.form.sync_server_url || '').trim() || !String(st.form.sync_server_key || '').trim()) { syncStatus('Заполните адрес и ключ', false); return; }
      syncAction('/api/settings/sync/test', 'Проверяем связь…');
    }), btn('Обменяться сейчас', () => syncAction('/api/settings/sync/run', 'Обмениваемся…')),
    btn('Восстановить с сервера…', () => restoreFromServer(false))),
    h('p', {class: 'st-status', id: 'syncStatus'}, st.d.sync_last))];
}
function connectByCode() {
  const code = h('input', {class: 'field st-pin-sm', inputmode: 'numeric', maxlength: 12, autocomplete: 'off', 'aria-label': 'Код подключения'});
  openSt('Подключить по коду', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    closeModal();
    syncStatus('Подключаемся…');
    const res = await act(() => sapi('POST', '/api/settings/sync/connect', {code: code.value, url: st.form.sync_server_url}));
    if (!res) { syncStatus(''); return; }
    await reload();
    syncStatus(res.status, true);
    info('Подключено', res.lines);
    if (res.fresh) setTimeout(() => restoreFromServer(true), 400);
  }}, h('p', {class: 'st-text full'}, 'Код подключения — 8 цифр. Его выдают в дашборде: «Точки» → «Переподключить» или «Заказчики» → «Код».'),
  h('label', {}, 'Код'), code,
  h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, 'Подключить'))));
  code.focus();
}
async function restoreFromServer(fresh) {
  const res = await act(() => sapi('GET', '/api/settings/sync/backup' + (fresh ? '?fresh=1' : '')));
  if (!res) return;
  if (!await ask('Восстановить с сервера', res.question, 'Восстановить', !fresh)) return;
  const done = await act(() => sapi('POST', '/api/settings/sync/restore', {}));
  if (done) info('Восстановить с сервера', done.message);
}

// --- Telegram ---------------------------------------------------------------------
function pageTelegram() {
  const t = st.d.telegram;
  const people = t.people;
  const sel = people.find((p) => p.index === st.sel.person) || null;
  const need = () => { if (!sel) toast('Сначала выберите получателя в списке'); return sel; };
  const out = [];
  // Бота подключают прямо здесь (решение владельца 02.12.2026): токен уходит на
  // сервер, назад не показывается — поле всегда пустое
  const token = h('input', {class: 'field', type: 'password', autocomplete: 'off', style: 'flex:1;max-width:460px;min-width:220px', placeholder: t.bot ? 'Новый токен — если меняете бота' : 'Токен от @BotFather: 123456:ABC…', 'aria-label': 'Токен бота'});
  const tgSay = (res) => { const el = $('tgStatus'); el.textContent = res.message; el.className = 'st-status ' + (res.ok ? 'ok' : 'bad'); };
  out.push(card('bot', '1. Бот',
    hint(t.bot ? (t.bot_local ? 'Бот подключён к программе на этом компьютере. Сменить бота — вставьте новый токен.' : 'Бот подключён и живёт на сервере — сообщения уходят, даже когда компьютер выключен. Сменить бота — вставьте новый токен.')
      : 'Создайте бота у @BotFather в Telegram (команда /newbot), он пришлёт токен — вставьте его сюда и нажмите «Подключить».'),
    h('div', {class: 'st-inline'}, token, btn(t.bot ? 'Сменить бота' : 'Подключить', async () => {
      if (!token.value.trim()) { toast('Вставьте токен от @BotFather', true); token.focus(); return; }
      const res = await act(() => sapi('POST', '/api/settings/tg/connect', {token: token.value}));
      token.value = '';
      if (!res) return;
      if (res.ok) { await reload(); toast(res.message); } else tgSay(res);
    })),
    btns(t.bot ? btn('Отключить бота', async () => {
      if (!await ask('Бот в Telegram', 'Отключить бота? Сообщения в Telegram перестанут уходить, пока не подключите снова.', 'Отключить', true)) return;
      const res = await act(() => sapi('POST', '/api/settings/tg/disconnect', {}));
      if (!res) return;
      if (res.ok) { await reload(); toast(res.message); } else tgSay(res);
    }) : null, btn(t.bot ? 'Проверить связь' : 'Обменяться сейчас', async () => {
      const el = $('tgStatus');
      el.textContent = 'Проверяем связь…'; el.className = 'st-status';
      const res = await act(() => sapi('POST', '/api/settings/tg/test', {}));
      if (!res) { el.textContent = ''; return; }
      el.textContent = res.message; el.className = 'st-status ' + (res.ok ? 'ok' : 'bad');
    })),
    h('p', {class: 'st-status' + (t.bot ? ' ok' : ''), id: 'tgStatus'}, t.bot ? (t.bot_local ? `✓ Бот @${t.bot} работает из программы на этом компьютере — сообщения уходят, пока программа открыта.`
      : `✓ Бот @${t.bot} работает на сервере.`) : 'Бот ещё не подключён.')));
  out.push(card('people', '2. Люди — кто нажал «Старт» у бота',
    hint('Дайте человеку «Ссылку на бота», он нажмёт «Старт» — и появится здесь после «Обновить список». Номера чатов вводить не нужно.\nРабочий чат — так же: добавьте бота в группу и нажмите «Обновить список», группа встанет в список.'),
    h('div', {class: 'st-tablebox'}, h('table', {class: 'table st-table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Кто'), h('th', {}, 'Ник'), h('th', {}, 'Что получает'))),
      h('tbody', {}, people.map((p) => h('tr', {'aria-selected': String(p.index === st.sel.person),
        onclick: () => { st.sel.person = p.index; drawPage(); }, ondblclick: () => { st.sel.person = p.index; recipientForm(p); }},
      h('td', {}, p.name), h('td', {}, p.nick), h('td', {class: 'st-wrap'}, p.gets))))),
      people.length ? null : h('p', {class: 'st-empty'}, 'Пока никого')),
    btns(btn('Обновить список', () => run('POST', '/api/settings/tg/fetch', {})),
      btn('Ссылка на бота', showBotLink), btn('Добавить вручную', () => recipientForm(null)),
      btn('Переименовать', () => { if (need()) recipientForm(sel); }),
      btn('Убрать', async () => {
        if (!need()) return;
        if (!await ask('Получатели', `Убрать получателя «${sel.title}»?`, 'Убрать', true)) return;
        st.sel.person = null;
        run('POST', '/api/settings/tg/remove', {index: sel.index});
      }))));
  const cols = t.columns;
  const matrix = cols.length ? h('div', {class: 'st-tablebox st-matrix'}, h('table', {class: 'table st-table'},
    h('thead', {}, h('tr', {}, h('th', {}, 'Сообщение'), cols.map((c) => h('th', {class: 'st-c'}, c.title)))),
    h('tbody', {}, t.rows.map((r) => h('tr', {class: 'st-static'}, h('td', {}, r.title), cols.map((c) =>
      h('td', {class: 'st-c'}, h('input', {type: 'checkbox', class: 'st-box', checked: t.chosen[r.kind].includes(c.chat) || null,
        'aria-label': `${r.title} — ${c.title}`, onchange: (e) => {
          const row = e.target.closest('tr');
          const chats = cols.filter((x, i) => row.querySelectorAll('input')[i].checked).map((x) => x.chat);
          run('POST', '/api/settings/tg/route', {kind: r.kind, chats});
        }})))))))) : hint('Сначала добавьте людей выше: «Ссылка на бота» → «Старт» → «Обновить список».');
  const digestTime = (name, value) => liveField(value, (v) => sapi('POST', '/api/settings/tg/digest', {name, value: v}), {'aria-label': name, placeholder: 'ЧЧ:ММ'});
  // «Пробная рассылка» (02.12.2026): каждому отмеченному — пример его сообщений
  const sample = btn('Пробная рассылка', async () => {
    const res = await act(() => sapi('POST', '/api/settings/tg/sample', {}));
    if (res) toast(res.message, !res.ok);
  });
  out.push(card('routes', '3. Что кому отправлять',
    hint('Кому идёт отчёт за смену, хранение, покраска и задачи — отмечайте здесь. Строка — сообщение, столбец — человек, галочка — получает. Сохраняется сразу.\nЗадачи из календаря уходят по разделу: задача «Покраска» — тем, кто отмечен у «Задачи: Покраска». В самой задаче людей можно поменять — блок «Уведомить». Разделы — в «Клиенты и календарь».\nЛюдям, заведённым в дашборде («Доступ»), отчёты отмечают там же — по нику; придут вдобавок к этим.'),
    matrix,
    cols.length ? btns(sample, h('span', {class: 'st-hint'}, 'Пришлёт каждому отмеченному по примеру каждого его сообщения — посмотреть, как выглядит.')) : null,
    h('div', {class: 'st-inline'}, check('Сводка задач: утром в', t.digest.on, (v) => run('POST', '/api/settings/switch', {name: 'task_digest_enabled', value: v})),
      digestTime('task_digest_morning', t.digest.morning), h('span', {}, 'и вечером в'), digestTime('task_digest_evening', t.digest.evening),
      h('span', {class: 'muted'}, '— кому, отмечено строкой «Сводка задач»'))));
  out.push(card('parties', '4. Контрагенты в Telegram',
    hint('Задача с контрагентом приходит ему лично. Ник вписывается в «Контрагентах»; сам контрагент один раз нажимает «Старт» у бота.'),
    h('div', {class: 'st-tablebox'}, h('table', {class: 'table st-table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Контрагент'), h('th', {}, 'Ник'), h('th', {}, 'Связь'))),
      h('tbody', {}, t.parties.map((p) => h('tr', {class: 'st-static'}, h('td', {}, p.name), h('td', {}, p.nick),
        h('td', {class: 'st-wrap ' + (p.ok ? 'tone-free' : 'tone-wait')}, p.state))))),
      t.parties.length ? null : h('p', {class: 'st-empty'}, 'Ни у кого из контрагентов не вписан ник')),
    btns(btn('Открыть «Контрагенты»', () => go('parties')))));
  out.push(...pageQuick());
  return out;
}
// «5. Быстрые кнопки» (решение владельца 02.12.2026): «Забрать на покраску» и
// подобные — задача в разделе + Telegram тем, кто отмечен у раздела
function pageQuick() {
  const q = st.d.quick;
  if (!st.qk || st.qkFrom !== q) { st.qk = q.buttons.map((b) => Object.assign({}, b, {ask: [...b.ask]})); st.qkFrom = q; st.qkDirty = false; }
  const list = st.qk;
  const sel = list.find((b) => b.id === st.sel.qk) || list[0] || null;
  if (sel) st.sel.qk = sel.id;
  const touch = () => { st.qkDirty = true; drawPage(); };
  const soft = () => { st.qkDirty = true; $('qkSave').classList.add('accent'); };
  const secTitle = (key) => (q.sections.find((x) => x[0] === key) || ['', '— раздел убран —'])[1];
  const move = (d) => {
    const i = list.indexOf(sel), j = i + d;
    if (!sel || j < 0 || j >= list.length) return;
    [list[i], list[j]] = [list[j], list[i]];
    touch();
  };
  const editor = sel ? h('div', {class: 'st-col'},
    line('Название', h('input', {class: 'field st-wide', value: sel.title, maxlength: 40, 'aria-label': 'Название кнопки',
      oninput: (e) => { sel.title = e.target.value; soft(); }, onchange: () => drawPage()})),
    line('Раздел', h('select', {class: 'field', 'aria-label': 'Раздел задачи', onchange: (e) => { sel.section = e.target.value; touch(); }},
      q.sections.map(([k, t]) => h('option', {value: k, selected: k === sel.section}, t)))),
    hint('От раздела зависит, кому уйдёт: тем, кто отмечен у «Задачи: ' + secTitle(sel.section).replace(' · скрыт', '') + '» в «Что кому отправлять».'),
    h('div', {class: 'st-col-t'}, 'Что спрашивать'),
    h('div', {class: 'st-btns'}, q.ask.map(([k, t]) => check(t, sel.ask.includes(k), (v) => {
      sel.ask = v ? [...sel.ask, k] : sel.ask.filter((x) => x !== k); touch(); }))),
    line('Текст', h('input', {class: 'field st-wide', value: sel.text, maxlength: 200, 'aria-label': 'Текст сообщения',
      oninput: (e) => { sel.text = e.target.value; soft(); }})),
    hint('Подставится само: {номер}, {размер}, {количество}, {комментарий}. Чего не указали — пропадёт вместе с запятой. Пример: «Забрать на покраску: {номер}, {размер} — {количество} шт.»')) : hint('Кнопок нет — добавьте первую.');
  return [card('quick', '5. Быстрые кнопки',
    hint('Кнопки в открытом наряде («Быстро:») и в календаре («Быстро ▾»). Нажали — номер и размер машины подставлены из наряда, количество — кнопками 1·2·3·4, «Отправить» — задача в разделе на сегодня и сообщение в Telegram.'),
    h('div', {class: 'st-cols'},
      h('div', {class: 'st-col'}, list.length ? listBox(list.map((b) => ({value: b.id, text: b.title, sub: secTitle(b.section)})), sel && sel.id,
        (v) => { st.sel.qk = v; drawPage(); }, {label: 'Быстрые кнопки'}) : null,
      btns(list.length < q.max ? btn('+ Кнопка', () => {
        const id = 'new' + Date.now();
        list.push({id, title: 'Новая кнопка', section: (q.sections[0] || [''])[0], ask: ['plate', 'size', 'qty', 'note'],
          text: 'Новая кнопка: {номер}, {размер} — {количество} шт.'});
        st.sel.qk = id;
        touch();
      }) : null, btn('Выше', () => move(-1)), btn('Ниже', () => move(1)),
      sel ? btn('Убрать', () => {
        if (!confirm(`Убрать кнопку «${sel.title}»? Поставленные ею задачи останутся.`)) return;
        list.splice(list.indexOf(sel), 1);
        st.sel.qk = null;
        touch();
      }) : null)),
      editor),
    btns(h('button', {type: 'button', class: 'btn lg' + (st.qkDirty ? ' accent' : ''), id: 'qkSave', onclick: async () => {
      const res = await run('POST', '/api/settings/quick', {buttons: list.map((b) => Object.assign({}, b, {id: b.id.startsWith('new') ? '' : b.id}))});
      if (res) st.qk = null;
    }}, 'Сохранить кнопки'),
    st.qkDirty ? btn('Отменить правки', () => { st.qk = null; drawPage(); }) : null))];
}
function recipientForm(person) {
  const name = h('input', {class: 'field', value: person ? person.raw_name || '' : '', maxlength: 100, 'aria-label': 'Имя (для себя)'});
  const chat = h('input', {class: 'field', value: person ? person.chat : '', maxlength: 40, 'aria-label': 'Номер чата'});
  openSt('Получатель отчётов', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => sapi('POST', '/api/settings/tg/recipient', {index: person ? person.index : null, name: name.value, chat_id: chat.value}));
    if (!res) return;
    closeModal(); reload();
  }}, h('label', {}, 'Имя (для себя)'), name, h('label', {}, 'Номер чата'), chat,
  h('div', {class: 'acts2 full st-acts'}, btn('Отмена', closeModal, 'lg'), h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить'))));
  name.focus();
}
async function showBotLink() {
  const res = await act(() => sapi('GET', '/api/settings/tg/link'));
  if (!res) return;
  let copied = '';
  try { await navigator.clipboard.writeText(res.link); copied = 'Ссылка скопирована — можно вставить в переписку.'; } catch (e) { /* без буфера — просто покажем */ }
  info('Ссылка на бота', [res.link, 'Откройте её и нажмите «Старт», потом вернитесь сюда и нажмите «Обновить список».', copied].filter(Boolean));
}

// --- Вход по звонку ---------------------------------------------------------------
function secretRow(name, label) {
  const s = st.secrets[name] || (st.secrets[name] = {value: '', touched: false, shown: false, loaded: false});
  const saved = st.d.secrets[name];
  const input = h('input', {class: 'field st-wide', id: 'f-' + name, type: s.shown ? 'text' : 'password', value: s.value, autocomplete: 'off',
    placeholder: saved && !s.touched && !s.loaded ? 'Ключ сохранён — вставьте новый, чтобы заменить' : 'Не задан',
    'aria-label': label, oninput: (e) => { s.value = e.target.value; s.touched = true; markDirty(); }});
  const flip = btn(s.shown ? 'Скрыть' : 'Показать', async () => {
    if (!s.shown && saved && !s.touched && !s.loaded) {
      const res = await act(() => sapi('GET', '/api/settings/secret?name=' + name));
      if (!res) return;
      s.value = res.value; s.loaded = true;
      input.value = s.value;
      input.placeholder = 'Не задан';
    }
    s.shown = !s.shown;
    input.type = s.shown ? 'text' : 'password';
    flip.textContent = s.shown ? 'Скрыть' : 'Показать';
  });
  return h('div', {class: 'st-grid st-secret'}, h('label', {for: 'f-' + name}, label), h('div', {class: 'st-inline st-fill'}, input, flip));
}
function pageVerify() {
  return [
    card('call', 'Подтверждение номера звонком',
      hint('Человек видит номер и кнопку «Позвонить». Вызов сбрасывается до соединения, номер подтверждается сам — вводить нечего, и для клиента звонок бесплатный.\nКлюч берётся в личном кабинете flashcall.ru.\nSMS мы не используем: пока ключ sms.ru ниже пуст, номер подтверждается только звонком — в дашборде, на сайте записи и при «Забыли ПИН». Без ключа flashcall.ru войти будет нельзя.'),
      secretRow('call_token', 'Ключ flashcall.ru'),
      st.d.call_usage ? hint(st.d.call_usage + '\nОстаток на счёте и пополнение — в личном кабинете flashcall.ru.') : null,
      btns(btn('Проверить ключ пробным звонком', callCheck),
           btn('Пополнить — кабинет flashcall.ru', () => { window.open('https://flashcall.ru', '_blank', 'noopener'); }))),
    card('sms', 'Код в SMS — запасной путь',
      hint('Нужен тем, кто не может позвонить: скрытый номер, корпоративный тариф с запретом исходящих, роуминг.\nКлюч берётся в личном кабинете sms.ru, раздел «API». Имя отправителя необязательно и согласовывается у провайдера; пусто — придёт с его общего номера.'),
      secretRow('sms_key', 'Ключ sms.ru'),
      grid([['sms_sender', fieldOf('sms_sender', {maxlength: 20, class: 'field st-mid'})]]),
      hint('Ключи уезжают на сервер при ближайшем обмене. Поменяли — через несколько секунд работает новый.')),
  ];
}

// Окно «Пробный звонок» (как ui/call_key_check.py)
async function callCheck() {
  const s = st.secrets.call_token || {};
  const token = s.touched ? (s.value || '').trim() : null;
  if (s.touched && !token) { toast('Сначала вставьте ключ flashcall.ru', true); return; }
  if (!s.touched && !st.d.secrets.call_token) { info('Вход по звонку', 'Сначала вставьте ключ flashcall.ru'); return; }
  const ph = await act(() => sapi('GET', '/api/settings/call/phone'));
  let check = null, timer = null, closed = false;
  const phone = h('input', {class: 'field st-mid', value: ph ? ph.phone : '', inputmode: 'tel', 'aria-label': 'С какого номера позвоните'});
  const dial = h('div', {class: 'st-dial'});
  const state = h('p', {class: 'st-status'});
  const say = (text, tone) => { state.textContent = text; state.className = 'st-status' + (tone ? ' ' + tone : ''); };
  const start = btn('Получить номер для звонка', async () => {
    start.disabled = true; dial.textContent = ''; say('Спрашиваем flashcall.ru…');
    try {
      const res = await sapi('POST', '/api/settings/call/start', {token, phone: phone.value});
      check = res.check; dial.textContent = res.dial; say(res.message);
      timer = setTimeout(poll, 2000);
    } catch (e) { start.disabled = false; say(e.message, 'bad'); }
  }, 'accent lg wide');
  const finish = (text, tone) => { check = null; start.disabled = false; start.textContent = 'Проверить ещё раз'; say(text, tone); };
  async function poll() {
    if (closed || check === null) return;
    let res;
    try { res = await sapi('POST', '/api/settings/call/poll', {check}); } catch (e) { finish(e.message, 'bad'); return; }
    if (closed) return;
    if (res.state === 'wait') { say(res.message); timer = setTimeout(poll, 2000); return; }
    finish(res.message, res.state);
    if (res.state === 'ok') { st.secrets.call_token = {value: '', touched: false, shown: false, loaded: false}; reload(); }
  }
  openSt('Проверка ключа flashcall.ru', [
    h('p', {class: 'st-text muted'}, 'Программа попросит у flashcall.ru номер, вы позвоните на него со своего телефона. Отвечать не надо — вызов сбросится сам. Звонок стоит 0,20 ₽, если не позвоните — бесплатно.'),
    h('div', {class: 'form'}, h('label', {}, 'С какого номера позвоните'), phone),
    start, dial, state,
    h('div', {class: 'acts2 st-acts'}, h('span'), btn('Закрыть', closeModal, 'lg'))]);
  const watch = setInterval(() => { if ($('modal').hidden) { closed = true; clearTimeout(timer); clearInterval(watch); } }, 300);
}

const PAGES = {company: pageCompany, what: pageWhat, shift: pageShift, payments: pagePayments, classes: pageClasses, people: pagePeople, masters: pageMasters, clients: pageClients,
  print: printCards, sync: pageSync, telegram: pageTelegram, verify: pageVerify,
  tire_queue: pageTireQueue, tire_orders: pageTireOrders, tire_storage: pageTireStorage, wash: pageWash, shop: pageShop,
  parties_tire: () => pageParties('tire'), parties_wash: () => pageParties('wash'), parties_shop: () => pageParties('shop')};

// --- Вход ---------------------------------------------------------------------------
function showLogin() {
  $('mainPage').hidden = true;
  $('loginPage').hidden = false;
  $('newsLink').href = navHref('/news');
  drawHeader();
  $('pin').focus();
}
$('loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const res = await act(() => api('POST', '/api/settings/login', {pin: $('pin').value}));
  $('pin').value = '';
  if (!res) { $('pin').focus(); return; }
  setKey(res.key);
  await enter();
  if (!$('mainPage').hidden && PARAMS.get('block')) go(st.page, PARAMS.get('block'));   // пришли из «Что нового»
});
$('lockBtn').addEventListener('click', async () => {
  if (dirty() && !await ask('Закрыть доступ', 'Есть несохранённые поля. Закрыть доступ и забыть их?', 'Закрыть доступ', true)) return;
  await act(() => api('POST', '/api/settings/logout', {key: st.key}));
  setKey(null);
  st.form = {}; st.saved = {}; st.secrets = {}; st.bad = new Set();
  markDirty();
  showLogin();
});

async function enter() {
  st.form = {}; st.saved = {};
  if (!await reload(false, true)) return;
  $('loginPage').hidden = true;
  $('mainPage').hidden = false;
  $('newsPage').href = navHref('/news');
  drawHeader();
  drawSide();
  drawPage();
}

window.addEventListener('beforeunload', (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });

async function openFromAddress() {
  // Для проверки вида: окно сразу открыто (&open=layout, scheme, role, group, recipient, call, connect, offering, job, task, pick, problems, search=…)
  const what = PARAMS.get('open');
  const q = PARAMS.get('search');
  if (PARAMS.get('block')) go(PARAMS.get('page') || st.page, PARAMS.get('block'));
  if (q) { $('search').value = q; $('search').dispatchEvent(new Event('input')); }
  if (!what) return;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  if (what === 'layout') openLayout();
  else if (what === 'scheme') wheelScheme('Ремонт жгутом');
  else if (what === 'pick') pickFromPrice('/api/settings/wheels/names', async () => {});
  else if (what === 'group') groupForm(st.d.groups_list[0] || null);
  else if (what === 'recipient') recipientForm(st.d.telegram.people[0] || null);
  else if (what === 'call') callCheck();
  else if (what === 'connect') connectByCode();
  else if (what === 'askname') askText('Новый раздел', 'Название', '', 'Добавить', 'Например, «От контрагента» или «Закупка»');
  else if (what === 'confirm') ask('Удалить группу', 'Удалить группу 11 «Постоянные»? В ней клиентов: 3. Они останутся без группы.', 'Удалить', true);
  else if (what === 'problems') {
    st.form.booking_opens_at = '25:00'; st.form.storage_months = 'шесть'; markDirty(); saveAll();
  } else if (['offering', 'job', 'task'].includes(what)) {
    for (let i = 0; i < 30 && !(st.party.data); i++) await wait(100);
    if (!st.party.data) return;
    if (what === 'offering') offeringForm(st.party.data, st.party.data.offerings[0] ? st.party.data.offerings[0].uid : null);
    else if (what === 'job') jobForm(st.party.data);
    else taskForm(st.party.data);
  }
}

(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  st.key = PARAMS.get('skey') || sessionGet('settings.key');
  if (PARAMS.get('skey')) sessionSet('settings.key', st.key);
  if (PARAMS.get('party')) st.party.uid = PARAMS.get('party');
  if (!st.key) { showLogin(); return; }
  await enter();
  if (!$('mainPage').hidden) openFromAddress();
})();
window.addEventListener('resize', () => { clearTimeout(st.resize); st.resize = setTimeout(drawHeader, 150); });
