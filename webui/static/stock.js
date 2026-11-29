// Раздел «Склад» в новом виде. Раскладка — как в старом экране: сверху
// «Расход по услугам», «+ Позиция», «Приход»; фильтры; таблица остатков
// («мало» — жёлтым, «в минусе» — красным); двойной щелчок — карточка
// позиции с правкой, пересчётом и историей.
'use strict';

const sk = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire',
  direction: PARAMS.get('direction') || '', kind: PARAMS.get('kind') || '', problems: PARAMS.get('problems') === '1',
  q: PARAMS.get('q') || '', data: null, selected: null, back: null, recipeDir: 'tire', recipeSvc: null, recipeRow: null};

// --- Окна: обычное, пошире и широкое; «назад» для вложенных окон ------------
function win(title, body, size, back) {
  const box = $('modal').querySelector('.modal');
  box.classList.toggle('sk-mid', size === 'mid');
  box.classList.toggle('sk-wide', size === 'wide');
  sk.back = back || null;
  openModal(title, body);
}
function ask(title, text, okText, danger) {
  $('modal').querySelector('.modal').classList.remove('sk-mid', 'sk-wide');
  sk.back = null;
  return confirmModal(title, text, okText, danger);
}
// Закрыли крестиком, Esc или щелчком мимо: вложенное окно — назад, остальные — свежий список
function closedByHand() {
  setTimeout(() => {
    if (!$('modal').hidden) return;
    const back = sk.back;
    sk.back = null;
    if (back) back(); else load();
  }, 0);
}
function closeTo(back) { sk.back = null; closeModal(); if (back) back(); else load(); }
const acts = (...buttons) => h('div', {class: 'acts2 sk-acts'}, buttons);
const cancel = (back, text) => h('button', {type: 'button', class: 'btn lg', onclick: () => closeTo(back)}, text || 'Отмена');

// --- Остатки -------------------------------------------------------------------
function query() {
  const p = new URLSearchParams();
  if (sk.direction) p.set('direction', sk.direction);
  if (sk.kind) p.set('kind', sk.kind);
  if (sk.problems) p.set('problems', '1');
  if (sk.q) p.set('q', sk.q);
  return p.toString();
}
async function load() {
  const data = await act(() => api('GET', '/api/stock?' + query()));
  if (!data) return;
  sk.data = data;
  sk.direction = data.direction;
  sk.kind = data.kind;
  draw();
}

function seg(box, options, value, onPick) {
  box.replaceChildren(...options.map(([key, title]) => h('button', {type: 'button', 'aria-pressed': String(key === value),
    onclick: () => { if (key !== value) onPick(key); }}, title)));
}

function draw() {
  const d = sk.data;
  const count = $('count');
  count.hidden = !d.problems;
  count.textContent = `Мало и в минусе: ${d.problems}`;
  count.setAttribute('aria-pressed', String(sk.problems));
  count.title = sk.problems ? 'Показать все позиции' : 'Показать только мало и минус';
  $('dirLabel').hidden = $('dirSeg').hidden = !d.directions.length;
  seg($('dirSeg'), d.directions, sk.direction, (v) => { sk.direction = v; sk.selected = null; load(); });
  seg($('kindSeg'), d.kinds, sk.kind, (v) => { sk.kind = v; sk.selected = null; load(); });
  $('problems').checked = sk.problems;
  $('note').hidden = !d.note;
  $('note').textContent = d.note || '';
  if (!d.items.some((i) => i.id === sk.selected)) sk.selected = null;
  $('rows').replaceChildren(...d.items.map((i) => h('tr', {
    class: i.state === 'ok' ? null : i.state, 'aria-selected': String(sk.selected === i.id),
    title: i.state_title ? `${i.state_title} — двойной щелчок: карточка` : 'Двойной щелчок — карточка позиции',
    onclick: () => { sk.selected = i.id; mark(); },
    ondblclick: () => { sk.selected = i.id; mark(); card(i.id); }},
  h('td', {class: 'sk-name'}, i.name), h('td', {class: 'sk-c'}, i.kind), h('td', {class: 'sk-c'}, i.where),
  h('td', {class: 'num sk-qty'}, i.qty), h('td', {class: 'num'}, i.min), h('td', {class: 'num'}, i.price),
  h('td', {class: 'num' + (i.purchase === '—' ? ' tone-muted' : '')}, i.purchase))));
  const none = $('none');
  none.hidden = d.items.length > 0;
  none.textContent = sk.q ? `По запросу «${sk.q}» ничего не нашлось`
    : (sk.problems ? 'Всего хватает: ни «мало», ни минуса нет' : 'Позиций нет — заведите: «+ Позиция»');
}
function mark() {
  for (const tr of $('rows').children) tr.setAttribute('aria-selected', 'false');
  const i = sk.data.items.findIndex((x) => x.id === sk.selected);
  if (i >= 0) $('rows').children[i].setAttribute('aria-selected', 'true');
}

$('problems').addEventListener('change', (e) => { sk.problems = e.target.checked; sk.selected = null; load(); });
$('count').addEventListener('click', () => { sk.problems = !sk.problems; sk.selected = null; load(); });
let searchTimer = null;
$('search').addEventListener('input', (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => { sk.q = e.target.value.trim(); load(); }, 250);
});

// --- Позиция: новая и карточка ----------------------------------------------------
function input(value, attrs) {
  return h('input', Object.assign({class: 'field', value: value || '', autocomplete: 'off'}, attrs || {}));
}
function unitSelect(units, value) {
  return h('select', {class: 'field sk-unit', 'aria-label': 'Единица'}, units.map((u) => h('option', {value: u, selected: u === value}, u)));
}
function priceRow(field, after) { return h('div', {class: 'sk-inline'}, field, after ? h('span', {class: 'muted sk-small'}, after) : null); }

async function newItem() {
  const f = await act(() => api('GET', '/api/stock/form?direction=' + encodeURIComponent(sk.direction)));
  if (!f) return;
  let direction = f.direction;
  let kind = '';
  const where = h('div', {class: 'seg', role: 'group', 'aria-label': 'Где'});
  const kinds = h('div', {class: 'seg', role: 'group', 'aria-label': 'Вид'});
  const drawWhere = () => seg(where, f.places, direction, (v) => { direction = v; drawWhere(); });
  const drawKind = () => seg(kinds, f.kinds, kind, (v) => { kind = v; drawKind(); });
  drawWhere();
  drawKind();
  const name = input('', {maxlength: 200, 'aria-label': 'Название'});
  const price = input('', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Цена, ₽'});
  const purchase = input('', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Закупка, ₽'});
  const min = input('0', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Минимум'});
  const qty = input('0', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Остаток сейчас'});
  const unit = unitSelect(f.units, f.unit);
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить');
  win('Новая позиция', h('form', {class: 'form sk-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('POST', '/api/stock/item', {direction, kind, name: name.value, price: price.value,
      purchase_price: purchase.value, min_quantity: min.value, quantity: qty.value, unit: unit.value}));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    sk.selected = res.id;
    closeTo(null);
  }},
  h('label', {}, 'Где'), where,
  h('label', {}, 'Вид'), kinds,
  h('label', {}, 'Название'), name,
  h('label', {}, 'Цена, ₽'), priceRow(price, 'отпускная: по ней продаётся товар и считается расход'),
  h('label', {}, 'Закупка, ₽'), priceRow(purchase, 'можно не заполнять'),
  h('label', {}, 'Единица'), unit,
  h('label', {}, 'Минимум'), priceRow(min, 'меньше — отметка «мало»'),
  h('label', {}, 'Остаток сейчас'), qty,
  h('div', {class: 'full'}, acts(cancel(null), save))), 'mid');
  name.focus();
}

async function card(id) {
  const c = await act(() => api('GET', `/api/stock/item/${id}`));
  if (!c) return;
  const name = input(c.name, {maxlength: 200, 'aria-label': 'Название'});
  const price = input(c.price, {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Цена, ₽'});
  const purchase = input(c.purchase_price, {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Закупка, ₽'});
  const min = input(c.min_quantity, {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Минимум'});
  const unit = unitSelect(c.units, c.unit);
  const save = h('button', {type: 'submit', class: 'btn accent'}, 'Сохранить');
  const history = c.history.length ? h('div', {class: 'sk-hist'}, h('table', {class: 'table'},
    h('thead', {}, h('tr', {}, h('th', {}, 'Когда'), h('th', {}, 'Что'), h('th', {class: 'num'}, 'Сколько'), h('th', {}, 'Наряд, заметка'))),
    h('tbody', {}, c.history.map((m) => h('tr', {},
      h('td', {}, m.when), h('td', {}, m.what), h('td', {class: 'num' + (m.tone ? ' tone-' + m.tone : '')}, m.change),
      h('td', {class: 'sk-wrap'}, [m.order_id ? `наряд №${m.order_id}` : '', m.note].filter(Boolean).join(' · ') || '—'))))))
    : h('p', {class: 'muted sk-small sk-p'}, 'Движений ещё не было');
  win('Позиция склада', h('form', {class: 'sk-cardform', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('PATCH', `/api/stock/item/${id}`, {name: name.value, price: price.value,
      purchase_price: purchase.value, min_quantity: min.value, unit: unit.value}));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    closeTo(null);
  }},
  h('div', {class: 'sk-head'},
    h('span', {class: 'muted'}, `${c.where} · ${c.kind}`),
    h('b', {class: 'sk-left' + (c.state !== 'ok' ? ' tone-' + c.state : '')}, `Остаток: ${c.quantity}`),
    c.state_title ? h('span', {class: 'sk-tag ' + c.state}, c.state_title) : null),
  h('div', {class: 'form'},
    h('label', {}, 'Название'), name,
    h('label', {}, 'Цена, ₽'), price,
    h('label', {}, 'Закупка, ₽'), priceRow(purchase, 'можно не заполнять'),
    h('label', {}, 'Минимум'), priceRow(min, 'меньше — отметка «мало»'),
    h('label', {}, 'Единица'), unit),
  h('div', {class: 'sk-sep'}, 'Последние движения'),
  history,
  h('div', {class: 'sk-acts4'},
    h('button', {type: 'button', class: 'btn', onclick: () => recount(c)}, 'Пересчитать'),
    h('button', {type: 'button', class: 'btn danger', onclick: () => removeItem(c)}, 'Убрать'),
    h('button', {type: 'button', class: 'btn', onclick: () => closeTo(null)}, 'Отмена'), save)), 'mid');
  if (document.activeElement) document.activeElement.blur();
}

// Пересчёт (инвентаризация): сколько фактически на полке
function recount(c) {
  const value = input('', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': `Сколько фактически, ${c.unit}`});
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Пересчитать');
  win('Пересчёт', h('form', {class: 'sk-stack', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('POST', `/api/stock/item/${c.id}/correct`, {quantity: value.value}));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    closeTo(null);
  }},
  h('p', {class: 'sk-p'}, h('b', {}, c.name), h('span', {class: 'muted'}, ` · в программе ${c.quantity}`)),
  h('div', {class: 'form'}, h('label', {}, `Сколько фактически, ${c.unit}`), value),
  h('p', {class: 'muted sk-small sk-p'}, 'Остаток станет таким, разница запишется в историю как «пересчёт».'),
  acts(cancel(() => card(c.id)), save)), null, () => card(c.id));
  value.focus();
}

async function removeItem(c) {
  if (!await ask('Убрать позицию', `Убрать «${c.name}» со склада?`, 'Убрать', true)) { card(c.id); return; }
  const res = await act(() => api('POST', `/api/stock/item/${c.id}/remove`, {}));
  if (res) toast(res.message);
  load();
}

$('newBtn').addEventListener('click', newItem);

// --- Приход -------------------------------------------------------------------------
async function receiveWin(itemId) {
  const f = await act(() => api('GET', '/api/stock/receive' + (itemId ? `?item=${itemId}` : '')));
  if (!f) return;
  if (!f.items.length) {
    win('Приход на склад', [h('p', {class: 'sk-p'}, f.message), acts(h('span'), cancel(null, 'Закрыть'))], null);
    return;
  }
  let items = f.items;
  const search = h('input', {class: 'field', type: 'search', placeholder: 'Найти позицию', autocomplete: 'off', 'aria-label': 'Найти позицию'});
  const pick = h('select', {class: 'field', 'aria-label': 'Позиция'});
  const amount = input('', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Пришло'});
  const unitText = h('span', {class: 'muted sk-small'});
  const purchase = input('', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Закупка за единицу'});
  const note = input('', {maxlength: 300, 'aria-label': 'От кого / заметка', placeholder: 'поставщик, накладная'});
  const fill = (chosen) => {
    pick.replaceChildren(...(items.length ? items.map((i) => h('option', {value: i.id, selected: i.id === chosen}, i.title))
      : [h('option', {value: ''}, 'ничего не нашлось')]));
    pick.disabled = !items.length;
    picked();
  };
  const picked = () => {
    const i = items.find((x) => String(x.id) === pick.value);
    unitText.textContent = i ? i.unit : '';
    purchase.placeholder = i && i.purchase ? `было ${i.purchase}` : '';
  };
  pick.addEventListener('change', picked);
  let timer = null;
  search.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const keep = Number(pick.value) || null;
      const r = await act(() => api('GET', '/api/stock/receive?q=' + encodeURIComponent(search.value.trim()) + (keep ? `&item=${keep}` : '')));
      if (!r) return;
      items = r.items;
      fill(r.item_id);
    }, 250);
  });
  fill(f.item_id);
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Оприходовать');
  win('Приход на склад', h('form', {class: 'form sk-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const res = await act(() => api('POST', '/api/stock/receive', {item_id: pick.value || null, amount: amount.value,
      purchase: purchase.value, note: note.value}));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    closeTo(null);
  }},
  h('label', {}, 'Позиция'), h('div', {class: 'sk-pick'}, search, pick),
  h('label', {}, 'Пришло'), priceRow(amount, unitText),
  h('label', {}, 'Закупка, ₽'), priceRow(purchase, 'за единицу, если поменялась'),
  h('label', {}, 'От кого'), note,
  h('div', {class: 'full'}, acts(cancel(null), save))), 'mid');
  amount.focus();
}
$('receiveBtn').addEventListener('click', () => receiveWin(sk.selected));

// --- Расход по услугам ------------------------------------------------------------------
async function recipes() {
  const list = await act(() => api('GET', `/api/stock/recipes?direction=${sk.recipeDir}`));
  if (!list) return;
  sk.recipeDir = list.direction;
  let services = list.services;
  if (!services.some((s) => s.id === sk.recipeSvc)) sk.recipeSvc = null;
  const dir = h('div', {class: 'seg', role: 'group', 'aria-label': 'Направление'});
  seg(dir, [['tire', 'Шиномонтаж'], ['wash', 'Мойка']], sk.recipeDir, (v) => { sk.recipeDir = v; sk.recipeSvc = null; recipes(); });
  dir.hidden = !list.wash;
  const search = h('input', {class: 'field', type: 'search', placeholder: 'Найти услугу', autocomplete: 'off', 'aria-label': 'Найти услугу'});
  const box = h('div', {class: 'sk-svcs', role: 'listbox', 'aria-label': 'Услуги'});
  const right = h('div', {class: 'sk-recipe'});
  const drawServices = () => box.replaceChildren(...(services.length ? services.map((s) => h('button', {type: 'button',
    class: 'sk-svc', role: 'option', 'aria-selected': String(s.id === sk.recipeSvc),
    onclick: () => { sk.recipeSvc = s.id; sk.recipeRow = null; drawServices(); drawRecipe(); }}, s.name))
    : [h('p', {class: 'muted sk-small sk-pad'}, search.value ? 'Ничего не нашлось' : 'Услуг нет')]));
  let timer = null;
  search.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const r = await act(() => api('GET', `/api/stock/recipes?direction=${sk.recipeDir}&q=${encodeURIComponent(search.value.trim())}`));
      if (!r) return;
      services = r.services;
      drawServices();
    }, 250);
  });
  async function drawRecipe() {
    if (!sk.recipeSvc) {
      right.replaceChildren(h('div', {class: 'sk-rtable sk-empty'}, h('p', {class: 'muted'}, 'Выберите услугу слева')));
      return;
    }
    const r = await act(() => api('GET', `/api/stock/recipes/${sk.recipeSvc}`));
    if (!r) return;
    if (!r.rows.some((x) => x.item_id === sk.recipeRow)) sk.recipeRow = null;
    const rows = r.rows.map((x) => h('tr', {'aria-selected': String(x.item_id === sk.recipeRow),
      onclick: () => { sk.recipeRow = x.item_id; drawRecipe(); }},
    h('td', {class: 'sk-wrap'}, x.name), h('td', {class: 'num'}, x.qty), h('td', {class: 'num'}, x.cost)));
    right.replaceChildren(
      h('div', {class: 'sk-rtable'}, h('table', {class: 'table'},
        h('thead', {}, h('tr', {}, h('th', {}, `Материал · ${r.name}`), h('th', {class: 'num'}, 'На 1 раз'), h('th', {class: 'num'}, '₽'))),
        h('tbody', {}, rows)),
      rows.length ? null : h('p', {class: 'muted sk-small sk-pad'}, 'Материалы не прописаны — расходник считается суммой из прайса')),
      h('div', {class: 'sk-rfoot'}, h('b', {}, r.total), h('span', {class: 'sk-grow'}),
        h('button', {type: 'button', class: 'btn', onclick: () => addMaterial(r)}, '+ материал'),
        h('button', {type: 'button', class: 'btn', disabled: !sk.recipeRow, onclick: async () => {
          if (!sk.recipeRow) return;
          const res = await act(() => api('DELETE', `/api/stock/recipes/${r.id}/${sk.recipeRow}`));
          if (res) { sk.recipeRow = null; drawRecipe(); }
        }}, 'Убрать')));
  }
  drawServices();
  win('Расход по услугам', [
    h('div', {class: 'sk-rhead'}, h('p', {class: 'muted sk-small sk-p'}, 'Какие материалы и сколько уходит на одно выполнение услуги. При оплате наряда спишутся со склада.'), dir),
    h('div', {class: 'sk-split'}, h('div', {class: 'sk-sleft'}, search, box), right),
    h('div', {class: 'sk-end'}, h('button', {type: 'button', class: 'btn', onclick: () => closeTo(null)}, 'Закрыть'))], 'wide');
  await drawRecipe();
  if (document.activeElement) document.activeElement.blur();
}
$('recipesBtn').addEventListener('click', recipes);

async function addMaterial(r) {
  const m = await act(() => api('GET', `/api/stock/recipes/${r.id}/materials`));
  if (!m) return;
  let chosen = null;
  const value = input('', {class: 'field sk-num', inputmode: 'decimal', 'aria-label': 'Сколько на одно выполнение'});
  const label = h('label', {}, 'Сколько на 1 раз');
  const unitText = h('span', {class: 'muted sk-small'});
  const box = h('div', {class: 'sk-mats', role: 'radiogroup', 'aria-label': 'Материал'});
  const draw = () => box.replaceChildren(...m.materials.map((x) => h('button', {type: 'button', role: 'radio',
    class: 'opt' + (x.id === chosen ? ' on' : ''), 'aria-checked': String(x.id === chosen),
    onclick: () => { chosen = x.id; unitText.textContent = x.unit; draw(); value.focus(); }},
  h('span', {class: 'sk-radio' + (x.id === chosen ? ' on' : '')}), h('span', {}, x.title))));
  draw();
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, 'Добавить');
  win('Материал на услугу', h('form', {class: 'sk-stack', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    if (!chosen) { toast('Выберите материал', true); return; }
    save.disabled = true;
    const res = await act(() => api('POST', `/api/stock/recipes/${r.id}`, {item_id: chosen, quantity: value.value}));
    save.disabled = false;
    if (!res) return;
    toast(res.message);
    sk.recipeRow = chosen;
    closeTo(recipes);
  }},
  h('p', {class: 'sk-p'}, h('span', {class: 'muted'}, 'Какой материал уходит на услугу '), h('b', {}, `«${m.service}»`)),
  box,
  h('div', {class: 'form'}, label, priceRow(value, unitText)),
  acts(cancel(recipes), save)), 'mid', recipes);
  if (document.activeElement) document.activeElement.blur();
}

// --- Выгрузка ---------------------------------------------------------------------------
$('exportBtn').addEventListener('click', async () => {
  const r = await act(() => api('POST', '/api/stock/export', {direction: sk.direction, kind: sk.kind, problems: sk.problems, q: sk.q}));
  if (!r) return;
  const open = h('button', {type: 'button', class: 'btn accent lg', onclick: async () => {
    const res = await act(() => api('POST', `/api/stock/export/${r.id}/open`, {}));
    if (res) closeTo(null);
  }}, 'Открыть');
  win('Список сохранён', [h('p', {class: 'sk-p'}, `Позиций: ${r.count} — как сейчас на экране (с фильтрами и поиском).`),
    h('p', {class: 'sk-path'}, r.path), acts(cancel(null, 'Закрыть'), open)], 'mid');
  if (document.activeElement) document.activeElement.blur();
});

// --- Запуск --------------------------------------------------------------------------------
function drawHeader() {
  drawMode(sk.enabled, sk.mode, (d) => { sk.mode = d; drawHeader(); });
  drawNav('Склад', sk.mode);
}

(async function start() {
  setupModal();
  $('modalClose').addEventListener('click', closedByHand);
  $('modal').addEventListener('click', (e) => { if (e.target === $('modal')) closedByHand(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closedByHand(); });
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  $('search').value = sk.q;
  const board = await act(() => api('GET', '/api/board'));
  if (board) {
    sk.enabled = board.enabled.length ? board.enabled : ['tire'];
    if (!sk.enabled.includes(sk.mode)) sk.mode = sk.enabled[0];
  }
  drawHeader();
  await load();
  // Для снимков и ссылок: открыть окно сразу (#open=new|receive|recipes|export|card-<id>|recount-<id>|remove-<id>)
  const open = PARAMS.get('open') || '';
  const num = Number(open.split('-')[1]) || null;
  if (open === 'new') newItem();
  else if (open === 'receive') receiveWin(num || sk.selected);
  else if (open.startsWith('receive-')) receiveWin(num);
  else if (open === 'recipes' || open.startsWith('recipes-')) { sk.recipeDir = PARAMS.get('rdir') || 'tire'; sk.recipeSvc = num; recipes(); }
  else if (open.startsWith('material-')) { sk.recipeSvc = num; addMaterial({id: num}); }
  else if (open === 'export') $('exportBtn').click();
  else if (open.startsWith('card-')) { sk.selected = num; mark(); card(num); }
  else if (open.startsWith('recount-') || open.startsWith('remove-')) {
    const c = await act(() => api('GET', `/api/stock/item/${num}`));
    if (c) (open.startsWith("recount-") ? recount : removeItem)(c);
  }
  // Наряды списывают со склада весь день — список обновляется сам, пока на него смотрят
  setInterval(() => { if ($('modal').hidden && !document.hidden) load(); }, 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && $('modal').hidden) load(); });
})();
window.addEventListener('resize', () => { clearTimeout(sk.resize); sk.resize = setTimeout(() => drawNav('Склад', sk.mode), 150); });
