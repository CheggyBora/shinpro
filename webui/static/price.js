// Раздел «Прайс» в новом виде. Раскладка и действия — как в старом экране:
// вход по PIN, сверху «Сменить PIN», «Свойства позиций», «Журнал действий»;
// тип машины, «+ Услуга», «+ Товар», «Скрытые», «Сохранить изменения»;
// цены хранения шин и таблица цен по диаметрам. Мойка (когда включена) —
// своим прайсом: цена и минуты по классу машины, цвет на графике постов.
'use strict';

const NEED_PIN = 'Введите PIN-код администратора';
// Классы машин — свои у точки: «Настройки» → «Классы машин» (03.12.2026)
const classTabs = () => pr.st.classes.map((c) => [c.key, c.title]);
const pr = {tab: PARAMS.get('tab') || 'prices', pkg: null, key: null, enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire', vehicle: '', st: null,
  tire: null, wash: null, edits: {}, storageEdits: {}, selected: null, washSelected: null, menuRow: null};

// --- Ключ входа: живёт, пока открыта вкладка ---------------------------------------
function sessionGet(k) { try { return sessionStorage.getItem('rif.' + k); } catch (e) { return null; } }
function sessionSet(k, v) { try { if (v === null) sessionStorage.removeItem('rif.' + k); else sessionStorage.setItem('rif.' + k, v); } catch (e) { /* без хранилища — спросим PIN снова */ } }
function setKey(key) { pr.key = key; sessionSet('price.key', key); }

async function papi(method, path, body) {
  try {
    if (method === 'GET') return await api('GET', path + (path.includes('?') ? '&' : '?') + 'key=' + encodeURIComponent(pr.key || ''));
    return await api(method, path, Object.assign({key: pr.key}, body || {}));
  } catch (e) {
    if (e.message === NEED_PIN) { setKey(null); showLogin(); }
    throw e;
  }
}

const num = (v) => Number(v || 0).toLocaleString('ru-RU', {maximumFractionDigits: 2});
const rub = (v) => num(v) + ' ₽';
function parseNum(text) {
  const t = String(text ?? '').trim().replace(',', '.').replace(/\s/g, '');
  if (t === '') return 0;
  const v = Number(t);
  return Number.isFinite(v) && v >= 0 ? v : null;
}
const dirty = () => Object.keys(pr.edits).length > 0 || Object.keys(pr.storageEdits).length > 0;
function needSaved() {
  if (!dirty()) return false;
  toast('Сначала сохраните изменённые цены — кнопка «Сохранить изменения»', true);
  return true;
}
function debounce(fn, ms) { let t = null; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

// --- Окна: размер под содержимое, второе окно поверх «Свойств» --------------------
function sized(size) {
  const m = $('modal').querySelector('.modal');
  m.classList.remove('pr-md', 'pr-lg');
  if (size) m.classList.add(size);
}
function openPr(title, body, size, back) { sized(size); openModal(title, body, back); }
const confirmPr = confirmModal;
function openModal2(title, body) {
  $('modal2Title').textContent = title;
  $('modal2Body').replaceChildren(...[body].flat(Infinity).filter(Boolean));
  $('modal2').hidden = false;
  const first = $('modal2Body').querySelector('input, button');
  if (first) { first.focus(); if (first.select) first.select(); }
}
function closeModal2() { $('modal2').hidden = true; }
$('modal2Close').addEventListener('click', closeModal2);
clickOutside($('modal2'), closeModal2);
window.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  if (!$('modal2').hidden) { e.stopImmediatePropagation(); closeModal2(); return; }
  if (!$('rowMenu').hidden) { e.stopImmediatePropagation(); hideMenu(); }
}, true);

const acts = (cancelText, okText, okClass) => h('div', {class: 'acts2 full pr-acts'},
  h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, cancelText),
  h('button', {type: 'submit', class: 'btn lg ' + (okClass || 'accent')}, okText));
const field = (attrs) => h('input', Object.assign({class: 'field', autocomplete: 'off'}, attrs));
const moneyField = (attrs) => field(Object.assign({inputmode: 'decimal', class: 'field pr-num'}, attrs));

// --- Шапка ---------------------------------------------------------------------------
function drawHeader() {
  drawMode(pr.key ? pr.enabled : [], pr.mode, onMode);
  drawNav('Прайс', pr.mode);
}
async function onMode(d) {
  if (dirty() && !await confirmPr('Несохранённые цены', 'Изменённые цены не сохранены. Перейти и забыть их?', 'Забыть и перейти', true)) {
    localSet('mode', pr.mode);
    return;
  }
  pr.edits = {}; pr.storageEdits = {};
  pr.mode = d;
  drawHeader();
  showPage();
}

// --- Вход -------------------------------------------------------------------------------
function showLogin() {
  $('mainPage').hidden = true;
  $('loginPage').hidden = false;
  drawHeader();
  $('pin').focus();
}
$('loginForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const res = await act(() => api('POST', '/api/price/login', {pin: $('pin').value}));
  $('pin').value = '';
  if (!res) { $('pin').focus(); return; }
  setKey(res.key);
  await enter();
});

async function loadState() {
  const st = await act(() => papi('GET', '/api/price/state'));
  if (!st) return false;
  pr.st = st;
  pr.enabled = st.enabled.length ? st.enabled : ['tire'];
  if (!pr.enabled.includes(pr.mode)) pr.mode = pr.enabled[0];
  $('pinWarn').hidden = !st.default_pin;
  return true;
}

async function enter() {
  if (!await loadState()) return;
  $('loginPage').hidden = true;
  $('mainPage').hidden = false;
  drawHeader();
  await showPage();
}

async function showPage() {
  const wash = pr.mode === 'wash';
  const packs = pr.tab === 'packages';
  for (const b of $('prTabs').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.tab === pr.tab));
  $('tirePage').hidden = wash || packs;
  $('washPage').hidden = !wash || packs;
  $('pkgPage').hidden = !packs;
  $('pageTitle').textContent = wash ? washPriceTitle() : 'Прайс-лист';
  if (packs) await loadPackages();
  else if (wash) await loadWash(); else await loadTire();
}
$('prTabs').addEventListener('click', async (e) => {
  const tab = e.target.dataset.tab;
  if (!tab || tab === pr.tab) return;
  if (dirty() && !await confirmPr('Несохранённые цены', 'Изменённые цены не сохранены. Перейти и забыть их?', 'Забыть и перейти', true)) return;
  pr.edits = {}; pr.storageEdits = {};
  pr.tab = tab;
  showPage();
});

// --- Комплексы (16.12.2026): одна кнопка в наряде — несколько строк -----------------
async function loadPackages(selectId) {
  const data = await act(() => papi('GET', `/api/price/packages?direction=${pr.mode}`));
  if (!data) return;
  pr.pkg = data;
  if (selectId) pr.pkgSelected = selectId;
  drawPackages();
}
const allOr = (list, titles) => (list ? list.map((k) => titles[k] || k).join(', ') : 'все');
function drawPackages() {
  const d = pr.pkg;
  const q = $('pkgSearch').value.trim().toLowerCase();
  const rows = d.packages.filter((p) => !q || p.name.toLowerCase().includes(q));
  const titles = Object.fromEntries(d.classes.map((c) => [c.key, c.title]));
  $('pkgRows').replaceChildren(...rows.map((p) => h('tr', {'aria-selected': String(p.id === pr.pkgSelected),
    onclick: () => { pr.pkgSelected = p.id; drawPackages(); }, ondblclick: () => packageEditor(p)},
  h('td', {}, h('b', {}, p.name)),
  h('td', {class: 'wrap'}, p.parts.length ? p.parts.map((x) => `${x.name} ×${x.qty}`).join(', ') : h('span', {class: 'muted'}, 'пусто — кнопки в наряде нет'),
    p.missing.length ? h('div', {class: 'tone-late'}, 'Нет в прайсе: ' + p.missing.join(', ')) : null),
  h('td', {}, d.diameters.length ? allOr(p.diameters, {}) : '—'),
  h('td', {}, allOr(p.classes, titles)))));
  $('pkgEmpty').hidden = rows.length > 0;
  $('pkgEmpty').textContent = d.packages.length ? 'Ничего не нашлось' : 'Комплексов пока нет — «+ Комплекс»';
  $('pkgHidden').textContent = d.hidden.length ? `Скрытые (${d.hidden.length})` : 'Скрытые';
  $('pageCount').textContent = `Комплексов: ${d.packages.length}`;
}
$('pkgSearch').addEventListener('input', debounce(() => pr.pkg && drawPackages(), 150));
$('pkgAdd').addEventListener('click', () => {
  const name = field({maxlength: 100, placeholder: 'Например: Переобувка на дисках', 'aria-label': 'Название комплекса'});
  openPr('Новый комплекс', h('form', {class: 'pr-form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', '/api/price/packages', {direction: pr.mode, name: name.value}));
    if (!res) return;
    toast(res.message);
    await loadPackages(res.id);
    const p = pr.pkg.packages.find((x) => x.id === res.id);
    if (p) packageEditor(p);
  }}, h('label', {}, 'Название'), name, acts('Отмена', 'Добавить')));
});
$('pkgHidden').addEventListener('click', () => openPackagesHidden());
function openPackagesHidden() {
  const d = pr.pkg;
  const list = d.hidden.length
    ? h('div', {class: 'pr-list'}, d.hidden.map((p) => h('div', {class: 'pr-list-row'},
      h('span', {}, p.name), h('button', {type: 'button', class: 'btn', onclick: async () => {
        const res = await act(() => papi('POST', `/api/price/packages/${p.id}/hide`, {hidden: false}));
        if (!res) return;
        toast(res.message);
        await loadPackages(p.id);
        openPackagesHidden();
      }}, 'Вернуть'))))
    : h('p', {class: 'pr-empty'}, 'Скрытых комплексов нет');
  openPr('Скрытые комплексы', [h('p', {class: 'pr-text muted'}, 'Их кнопок нет в наряде. Вернуть — кнопка появится снова.'),
    list, h('div', {class: 'pr-acts'}, h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть'))]);
}

// Окно комплекса: название, состав с количеством и порядком, диаметры, классы
function packageEditor(p) {
  const d = pr.pkg;
  const parts = p.parts.map((x) => ({...x}));
  const name = field({value: p.name, maxlength: 100, 'aria-label': 'Название комплекса'});
  const list = h('div', {class: 'pr-pkg-parts'});
  const pick = field({placeholder: 'Услуга или товар из прайса', 'aria-label': 'Добавить услугу'});
  const qty = field({type: 'number', min: 1, max: 99, value: d.direction === 'wash' ? 1 : 4, class: 'field pr-num pr-qty', 'aria-label': 'Сколько'});
  const draw = () => list.replaceChildren(...(parts.length ? parts.map((x, i) => h('div', {class: 'pr-pkg-row'},
    h('span', {class: 'pr-pkg-n'}, `${i + 1}.`),
    h('span', {class: 'pr-pkg-name' + (d.names.includes(x.name) ? '' : ' tone-late'), title: d.names.includes(x.name) ? null : 'Нет в прайсе — в наряд не встанет'}, x.name),
    h('input', {class: 'field pr-num pr-qty', type: 'number', min: 1, max: 99, value: x.qty, 'aria-label': `Сколько: ${x.name}`,
      oninput: (e) => { x.qty = Number(e.target.value) || 1; }}),
    h('button', {type: 'button', class: 'btn', title: 'Выше', disabled: i === 0 || null,
      onclick: () => { parts.splice(i - 1, 0, parts.splice(i, 1)[0]); draw(); }}, '↑'),
    h('button', {type: 'button', class: 'btn', title: 'Ниже', disabled: i === parts.length - 1 || null,
      onclick: () => { parts.splice(i + 1, 0, parts.splice(i, 1)[0]); draw(); }}, '↓'),
    h('button', {type: 'button', class: 'btn', title: 'Убрать', onclick: () => { parts.splice(i, 1); draw(); }}, '×')))
    : [h('p', {class: 'muted'}, 'Добавьте услуги — в наряд они встанут в этом порядке')]));
  const addPart = () => {
    const n = pick.value.trim();
    if (!n) { pick.focus(); return; }
    if (!d.names.includes(n)) { toast(`«${n}» нет в прайсе — выберите из списка`, true); return; }
    const count = Math.max(1, Math.min(99, Number(qty.value) || 1));
    const same = parts.find((x) => x.name === n);
    if (same) same.qty = count; else parts.push({name: n, qty: count});
    pick.value = '';
    draw();
    pick.focus();
  };
  // Подсказки — общий умный поиск программы; Enter по подсказке её выбирает, по вписанному — добавляет
  suggest(pick, d.names.map((n) => ({value: n})));
  pick.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.defaultPrevented) { e.preventDefault(); addPart(); } });
  // Диаметры и классы: «Все» или галочками
  const chooser = (title, options, chosen) => {
    const all = h('input', {type: 'checkbox', checked: !chosen || null});
    const boxes = options.map(([k, t]) => {
      const b = h('input', {type: 'checkbox', value: k, checked: (chosen && chosen.includes(k)) || null, disabled: !chosen || null});
      return [b, h('label', {class: 'pr-check'}, b, h('span', {}, t))];
    });
    all.addEventListener('change', () => { for (const [b] of boxes) { b.disabled = all.checked; if (all.checked) b.checked = false; } });
    const value = () => (all.checked ? [] : boxes.filter(([b]) => b.checked).map(([b]) => b.value));
    return {value, el: h('div', {class: 'pr-pkg-cond'}, h('div', {class: 'pr-pkg-ct'}, title),
      h('label', {class: 'pr-check'}, all, h('span', {}, 'Все')), h('div', {class: 'pr-pkg-checks'}, boxes.map(([, l]) => l)))};
  };
  const dia = d.diameters.length ? chooser('Диаметры', d.diameters.map((x) => [x, x]), p.diameters) : null;
  const cls = chooser('Классы машин', d.classes.map((c) => [c.key, c.title]), p.classes);
  draw();
  openPr(`Комплекс «${p.name}»`, h('form', {class: 'pr-form', onsubmit: async (e) => {
    e.preventDefault();
    if (dia && !dia.value().length && !dia.el.querySelector('input').checked) { toast('Отметьте диаметры или «Все»', true); return; }
    if (!cls.value().length && !cls.el.querySelector('input').checked) { toast('Отметьте классы машин или «Все»', true); return; }
    const body = {name: name.value, parts, classes: cls.value()};
    if (dia) body.diameters = dia.value();
    const res = await act(() => papi('POST', `/api/price/packages/${p.id}`, body));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadPackages(p.id);
  }},
  h('label', {}, 'Название'), name,
  h('div', {class: 'pr-pkg-ct'}, 'Что добавит в наряд — по порядку'), list,
  h('div', {class: 'pr-pkg-add'}, pick, qty, h('button', {type: 'button', class: 'btn', onclick: addPart}, 'Добавить')),
  dia ? dia.el : null, cls.el,
  h('div', {class: 'pr-pkg-more'},
    h('button', {type: 'button', class: 'btn', onclick: async () => {
      const res = await act(() => papi('POST', `/api/price/packages/${p.id}/hide`, {hidden: true}));
      if (res) { closeModal(); toast(res.message); loadPackages(); }
    }}, 'Скрыть'),
    h('button', {type: 'button', class: 'btn danger', onclick: async () => {
      if (!await confirmPr('Удалить комплекс', `Удалить комплекс «${p.name}»? В старых нарядах ничего не изменится — там обычные строки.`, 'Удалить', true)) return;
      const res = await act(() => papi('POST', `/api/price/packages/${p.id}/delete`, {}));
      if (res) { toast(res.message); loadPackages(); }
    }}, 'Удалить')),
  acts('Отмена', 'Сохранить')), 'pr-lg');
  name.focus();
}

// --- Шиномонтаж: таблица цен по диаметрам --------------------------------------------
async function loadTire(selectName) {
  const q = $('tireSearch').value.trim();
  const data = await act(() => papi('GET', `/api/price/tire?vehicle=${pr.vehicle}&q=${encodeURIComponent(q)}`));
  if (!data) return;
  pr.tire = data;
  if (selectName) {
    const found = data.rows.find((r) => r.name === selectName);
    pr.selected = found ? found.id : pr.selected;
  }
  drawTire();
  if (selectName) scrollToSelected('tireRows');
}

function scrollToSelected(bodyId) {
  const row = $(bodyId).querySelector('tr[aria-selected="true"]');
  if (row) row.scrollIntoView({block: 'nearest'});
}

function drawTire() {
  const d = pr.tire;
  pr.vehicle = d.vehicle;
  $('vehicle').replaceChildren(...classTabs().map(([k, t]) => h('button', {type: 'button', 'data-vehicle': k, 'aria-pressed': String(k === pr.vehicle)}, t)));
  $('hiddenBtn').textContent = d.hidden ? `Скрытые (${d.hidden})` : 'Скрытые';
  const q = $('tireSearch').value.trim();
  $('pageCount').textContent = q ? `найдено ${d.rows.length} из ${d.total}` : `${d.total} поз.`;
  $('tireHead').replaceChildren(h('tr', {}, h('th', {class: 'pr-name'}, 'Услуга'),
    d.radii.map((r) => h('th', {class: 'num'}, 'R' + r)), h('th', {class: 'pr-more-col'}, h('span', {class: 'sr'}, 'Действия'))));
  drawTireRows();
  drawStorage();
  $('tireEmpty').hidden = d.rows.length > 0;
  $('tireEmpty').textContent = d.total ? 'Ничего не нашлось — попробуйте по-другому' : 'Нет услуг для этого класса машин';
  updateDirty();
}

function priceOf(row, radius) {
  const e = pr.edits[row.id];
  return e && e[radius] !== undefined ? e[radius] : row.prices[radius];
}

function drawTireRows() {
  const d = pr.tire;
  $('tireRows').replaceChildren(...d.rows.map((row) => {
    const cells = row.flat
      ? [h('td', {class: 'pr-flat', colspan: d.radii.length, title: 'Двойной щелчок — изменить цену',
        ondblclick: () => editFlat(row)}, h('b', {}, rub(row.price)),
        h('span', {class: 'muted'}, row.goods ? ' · товар, одна цена на любой размер' : ' · одна цена на любой размер'))]
      : d.radii.map((r) => {
        const changed = pr.edits[row.id] && pr.edits[row.id][r] !== undefined;
        return h('td', {class: 'num pr-cell' + (changed ? ' pr-mod' : ''), 'data-r': r,
          ondblclick: (e) => startEdit(e.currentTarget, row, r)}, num(priceOf(row, r)));
      });
    return h('tr', {'aria-selected': String(pr.selected === row.id), 'data-id': row.id,
      onclick: () => selectTire(row.id),
      oncontextmenu: (e) => { e.preventDefault(); selectTire(row.id); showMenu(e.clientX, e.clientY, row); }},
    h('td', {class: 'pr-name'}, h('span', {class: 'pr-nm'}, row.name),
      row.editable && !row.flat ? h('span', {class: 'pr-tag'}, 'цена в наряде') : null),
    cells,
    h('td', {class: 'pr-more-col'}, h('button', {type: 'button', class: 'pr-more', 'aria-label': 'Действия: ' + row.name,
      onclick: (e) => { e.stopPropagation(); selectTire(row.id); const r = e.currentTarget.getBoundingClientRect(); showMenu(r.right, r.bottom, row, true); }}, '⋯')));
  }));
}

function selectTire(id) {
  if (pr.selected === id) return;
  pr.selected = id;
  for (const tr of $('tireRows').children) tr.setAttribute('aria-selected', String(Number(tr.dataset.id) === id));
}

function setEdit(row, radius, value) {
  const edits = pr.edits[row.id] || {};
  if (value === row.prices[radius]) delete edits[radius]; else edits[radius] = value;
  if (Object.keys(edits).length) pr.edits[row.id] = edits; else delete pr.edits[row.id];
}

function startEdit(td, row, radius) {
  if (td.querySelector('input')) return;
  // Поле поверх ячейки: колонка не раздвигается, соседние цифры не прыгают
  const input = h('input', {class: 'pr-cell-input', inputmode: 'numeric', value: String(priceOf(row, radius)),
    'aria-label': `${row.name}, R${radius}`});
  td.classList.add('pr-editing');
  td.append(input);
  input.focus();
  input.select();
  let done = false;
  const finish = (save, next) => {
    if (done) return;
    done = true;
    if (save) {
      const v = parseNum(input.value);
      if (v === null) toast('Цена — числом, не меньше нуля', true);
      else setEdit(row, radius, Math.trunc(v));
    }
    drawTireRows();
    updateDirty();
    if (next) {
      const radii = pr.tire.radii;
      const i = radii.indexOf(radius) + next;
      if (i >= 0 && i < radii.length) {
        const cell = $('tireRows').querySelector(`tr[data-id="${row.id}"] td[data-r="${radii[i]}"]`);
        if (cell) startEdit(cell, row, radii[i]);
      }
    }
  };
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(false); }
    else if (e.key === 'Tab') { e.preventDefault(); finish(true, e.shiftKey ? -1 : 1); }
  });
  input.addEventListener('blur', () => finish(true));
}

function drawStorage() {
  $('storageGrid').replaceChildren(...pr.tire.storage.map((s) => {
    const edited = pr.storageEdits[s.key];
    const input = moneyField({value: edited !== undefined ? edited : String(s.value), id: 'st-' + s.key,
      class: 'field pr-num' + (edited !== undefined ? ' pr-mod' : ''),
      oninput: (e) => {
        const v = e.target.value.trim();
        if (v === String(s.value)) delete pr.storageEdits[s.key]; else pr.storageEdits[s.key] = v;
        e.target.classList.toggle('pr-mod', pr.storageEdits[s.key] !== undefined);
        updateDirty();
      }});
    return h('div', {class: 'pr-st'}, h('label', {for: 'st-' + s.key}, s.label), input, h('span', {class: 'muted'}, '₽'));
  }));
}

function updateDirty() {
  // «Сохранить изменения» выделена, только когда есть что сохранять
  $('saveBtn').classList.toggle('accent', dirty());
}

$('vehicle').addEventListener('click', async (e) => {
  const v = e.target.dataset.vehicle;
  if (!v || v === pr.vehicle) return;
  if (Object.keys(pr.edits).length && !await confirmPr('Несохранённые цены',
    'Изменённые цены этого типа машин не сохранены. Переключиться и забыть их?', 'Забыть и переключить', true)) return;
  pr.edits = {};
  pr.vehicle = v;
  pr.selected = null;
  loadTire();
});
$('tireSearch').addEventListener('input', debounce(() => loadTire(), 200));

$('saveBtn').addEventListener('click', async () => {
  const res = await act(() => papi('POST', '/api/price/tire/save', {vehicle: pr.vehicle, rows: pr.edits, storage: pr.storageEdits}));
  if (!res) return;
  toast(res.message);
  if (!res.saved) return;
  pr.edits = {};
  pr.storageEdits = {};
  loadTire();
});

function editFlat(row) {
  const input = moneyField({value: String(row.price), 'aria-label': 'Цена, ₽'});
  openPr('Изменить цену', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', `/api/price/flat/${row.id}`, {price: input.value}));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadTire(row.name);
  }}, h('p', {class: 'full pr-text'}, `«${row.name}» — одна цена на любой размер. Сохраняется сразу.`),
  h('label', {}, 'Цена, ₽'), input, h('span', {class: 'hint'}, '0 — цена будет из таблицы по диаметрам'),
  acts('Отмена', 'Сохранить')));
}

// --- Меню строки --------------------------------------------------------------------
function showMenu(x, y, row, alignRight) {
  pr.menuRow = row;
  const menu = $('rowMenu');
  menu.hidden = false;
  const w = menu.offsetWidth, hgt = menu.offsetHeight;
  let left = alignRight ? x - w : x;
  let top = y + 2;
  left = Math.max(8, Math.min(left, innerWidth - w - 8));
  if (top + hgt > innerHeight - 8) top = Math.max(8, y - hgt - 2);
  menu.style.left = left + 'px';
  menu.style.top = top + 'px';
  menu.querySelector('button').focus();
}
function hideMenu() { $('rowMenu').hidden = true; }
document.addEventListener('click', (e) => { if (!$('rowMenu').contains(e.target)) hideMenu(); });
window.addEventListener('scroll', hideMenu, true);
$('rowMenu').addEventListener('click', (e) => {
  const act_ = e.target.dataset.act;
  if (!act_ || !pr.menuRow) return;
  const name = pr.menuRow.name;
  hideMenu();
  if (act_ === 'rename') renameDialog(name);
  else if (act_ === 'props') openProps(name);
  else if (act_ === 'hide') hideService(name);
  else if (act_ === 'delete') deleteService(name);
});

// Удалить насовсем (владелец 29.11.2026): по чему были наряды — в них остаётся
async function deleteService(name, after) {
  if (needSaved()) return;
  if (!await confirmPr('Удалить', `Удалить «${name}» насовсем? Вернуть будет нельзя. Если по ней уже были наряды — в них она останется. Чтобы убрать на время, лучше «Скрыть».`, 'Удалить', true)) { if (after) after(); return; }
  const res = await act(() => papi('POST', '/api/price/delete', {name}));
  if (res) toast(res.message);
  pr.selected = null;
  loadTire();
  if (after) after();
}

function renameDialog(name) {
  if (needSaved()) return;
  const input = field({value: name, maxlength: 200, 'aria-label': 'Новое название'});
  openPr('Переименовать', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', '/api/price/rename', {name, new_name: input.value}));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadTire(res.name);
  }}, h('label', {}, 'Название'), input,
  h('span', {class: 'hint'}, 'Поменяется везде: у всех типов машин, на кнопке наряда и в старых нарядах'),
  acts('Отмена', 'Переименовать')));
  input.select();
}

async function hideService(name) {
  if (needSaved()) return;
  if (!await confirmPr('Скрыть', `Скрыть «${name}» из прайса и кнопок наряда? В старых нарядах позиция останется. Вернуть — кнопкой «Скрытые».`, 'Скрыть', true)) return;
  const res = await act(() => papi('POST', '/api/price/hide', {name}));
  if (!res) return;
  toast(res.message);
  pr.selected = null;
  loadTire();
}

// --- Скрытые ------------------------------------------------------------------------
$('hiddenBtn').addEventListener('click', () => { if (!needSaved()) openHidden(); });
async function openHidden() {
  const data = await act(() => papi('GET', '/api/price/hidden'));
  if (!data) return;
  const list = data.names.length
    ? h('div', {class: 'pr-list'}, data.names.map((name) => h('div', {class: 'pr-list-row'},
      h('span', {}, name), h('button', {type: 'button', class: 'btn', onclick: async () => {
        const res = await act(() => papi('POST', '/api/price/restore', {name}));
        if (!res) return;
        toast(res.message);
        loadTire(name);
        openHidden();
      }}, 'Вернуть'),
      h('button', {type: 'button', class: 'btn', onclick: () => deleteService(name, openHidden)}, 'Удалить'))))
    : h('p', {class: 'pr-empty'}, 'Скрытых позиций нет');
  openPr('Скрытые позиции', [h('p', {class: 'pr-text muted'}, 'Их нет в прайсе и на кнопках наряда, но в старых нарядах они остались.'),
    list, h('div', {class: 'pr-acts'}, h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть'))]);
}

// --- + Услуга --------------------------------------------------------------------------
function looksMain(name) {
  const clean = String(name || '').trim().toLowerCase();
  return (pr.st.main_prefixes || []).some((p) => clean.startsWith(p));
}

function segOf(items, value, onPick, label) {
  const seg = h('div', {class: 'seg', role: 'group', 'aria-label': label});
  const draw = (v) => seg.replaceChildren(...items.map(([k, t]) => h('button', {type: 'button', 'aria-pressed': String(k === v),
    onclick: () => { draw(k); onPick(k); }}, t)));
  draw(value);
  return seg;
}

$('addService').addEventListener('click', () => { if (!needSaved()) newService(); });
function newService() {
  const tabs = classTabs();
  const main = tabs[0][0];
  const f = {direction: 'tire', mode: 'radius', kind: main, extraTouched: false};
  const name = field({maxlength: 200, 'aria-label': 'Название'});
  const extra = h('input', {type: 'checkbox', checked: true, id: 'nsExtra', onchange: () => { f.extraTouched = true; }});
  name.addEventListener('input', () => { if (!f.extraTouched) extra.checked = !looksMain(name.value); });
  const grids = {};
  for (const c of pr.st.classes) {
    grids[c.key] = h('div', {class: 'pr-radii', hidden: c.key !== main}, c.radii.map((r) => h('label', {class: 'pr-radius'},
      h('span', {}, 'R' + r), moneyField({'data-r': r, 'aria-label': `${c.title}, R${r}`}))));
  }
  const kindSeg = segOf(tabs, main, (k) => { f.kind = k; for (const [kk] of tabs) grids[kk].hidden = kk !== k; }, 'Класс машины');
  const radiusBox = h('div', {class: 'pr-box'}, kindSeg, Object.values(grids),
    tabs.length > 1 ? h('p', {class: 'pr-note'}, `Цены остальных классов можно не трогать — по умолчанию как у «${tabs[0][1]}».`) : null);
  const flat = moneyField({'aria-label': 'Цена, ₽'});
  const flatBox = h('div', {class: 'pr-box pr-inline'}, h('span', {class: 'muted'}, 'Цена, ₽'), flat);
  const editableBox = h('div', {class: 'pr-box'}, h('p', {class: 'pr-note'}, 'Цену мастер вписывает в наряде сам — для «Прочих услуг» и слесарных работ.'));
  const washEditable = h('input', {type: 'checkbox', id: 'nsWashEd'});
  const washBox = h('div', {class: 'pr-box'}, h('p', {class: 'pr-note'}, 'У мойки цена по классу машины — поставьте её в прайсе мойки (переключатель «Мойка» вверху).'),
    h('label', {class: 'pr-check', for: 'nsWashEd'}, washEditable, 'цену вписывают в наряде (плавающая)'));
  const modeLabel = h('label', {}, 'Цена');
  const modeSeg = segOf([['radius', 'по радиусам'], ['flat', 'одна на все размеры'], ['editable', 'вводят в наряде']], 'radius',
    (m) => { f.mode = m; show(); }, 'Как задаётся цена');
  const show = () => {
    const wash = f.direction === 'wash';
    modeLabel.hidden = wash; modeSeg.hidden = wash;
    radiusBox.hidden = wash || f.mode !== 'radius';
    flatBox.hidden = wash || f.mode !== 'flat';
    editableBox.hidden = wash || f.mode !== 'editable';
    washBox.hidden = !wash;
  };
  const cost = moneyField({'aria-label': 'Расходник, ₽'});
  const minutes = field({inputmode: 'numeric', class: 'field pr-num pr-short', 'aria-label': 'Время, мин'});
  const props = h('div', {class: 'pr-inline'},
    h('label', {class: 'pr-check', for: 'nsExtra'}, extra, 'допродажа'),
    h('span', {class: 'muted'}, 'расходник, ₽'), cost, h('span', {class: 'muted'}, 'время, мин'), minutes);
  const save = h('button', {type: 'submit', class: 'btn lg accent'}, 'Добавить услугу');
  const form = h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const prices = {};
    for (const [kind] of tabs) {
      prices[kind] = {};
      for (const input of grids[kind].querySelectorAll('input')) if (input.value.trim()) prices[kind][input.dataset.r] = input.value;
    }
    save.disabled = true;
    const res = await act(() => papi('POST', '/api/price/service', {name: name.value, direction: f.direction, mode: f.mode, prices,
      flat_price: flat.value, wash_editable: washEditable.checked, is_extra: extra.checked, cost: cost.value, minutes: minutes.value}));
    save.disabled = false;
    if (!res) return;
    closeModal();
    toast(res.direction === 'wash' ? `${res.message} — цены по классам поставьте в прайсе мойки` : res.message);
    await loadState();
    if (pr.mode === 'wash') loadWash(); else loadTire(res.name);
  }},
  h('label', {}, 'Название'), name,
  pr.st.wash ? [h('label', {}, 'Направление'), segOf([['tire', 'Шиномонтаж'], ['wash', 'Мойка']], 'tire',
    (d) => { f.direction = d; show(); }, 'Направление')] : null,
  modeLabel, modeSeg,
  h('div', {class: 'full'}, radiusBox, flatBox, editableBox, washBox),
  h('label', {}, 'Свойства'), props,
  h('p', {class: 'full pr-note'}, 'Свойства — общие для всех типов машин. Кнопка услуги сразу появится в нарядах, её место — в «Настройках».'),
  h('div', {class: 'acts2 full pr-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), save));
  show();
  openPr('Новая услуга', form, 'pr-md');
  name.focus();
}

// --- + Товар ---------------------------------------------------------------------------
$('addGoods').addEventListener('click', () => { if (!needSaved()) newGoods(); });
function newGoods() {
  const f = {direction: 'tire'};
  const name = field({maxlength: 200, 'aria-label': 'Название'});
  const price = moneyField({'aria-label': 'Цена продажи, ₽'});
  const purchase = moneyField({'aria-label': 'Закупка, ₽'});
  openPr('Новый товар', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', '/api/price/goods', {name: name.value, price: price.value, purchase: purchase.value, direction: f.direction}));
    if (!res) return;
    closeModal();
    toast(res.message);
    await loadState();
    if (pr.mode === 'wash') loadWash(); else loadTire(res.name);
  }},
  h('label', {}, 'Название'), name,
  h('label', {}, 'Цена продажи, ₽'), price,
  h('label', {}, 'Закупка, ₽'), purchase,
  pr.st.wash ? [h('label', {}, 'Направление'), segOf([['tire', 'Шиномонтаж'], ['wash', 'Мойка']], 'tire', (d) => { f.direction = d; }, 'Направление')] : null,
  h('p', {class: 'full pr-note'}, 'Цена одна на любую машину и размер. Мастерам с товара не начисляется — он продаётся, а не делается.' +
    (pr.st.stock ? ' Склад включён — товар появится и там, с нулевым остатком.' : '')),
  acts('Отмена', 'Добавить товар')));
  name.focus();
}

// --- Свойства позиций -------------------------------------------------------------------
const PROP_COLUMNS = [['title', 'Позиция'], ['machines', 'Для каких машин'], ['extra', 'Вид'], ['goods', 'Тип'], ['price', 'Цена, ₽'],
  ['cost', 'Расходник, ₽'], ['pay', 'Зарплата'], ['minutes', 'Время, мин'], ['discount', 'Макс. скидка, %'], ['editable', 'Цена в наряде'],
  ['line', 'В сводке смены']];
const TOGGLE_ASK = {
  extra: ['Сделать у всех типов машин «допродажа» или у всех «основная»?', 'Допродажа', 'Основная'],
  goods: ['Сделать у всех типов машин «товар» или у всех «работа»?', 'Товар', 'Работа'],
  pay: ['Начислять зарплату с этой позиции у всех типов машин?', 'Не начислять', 'Начислять'],
  editable: ['Вписывать цену в наряде у всех типов машин или у всех брать из прайса?', 'В наряде', 'Из прайса'],
  line: ['Показывать позицию в сводке смены отдельной строкой у всех типов машин?', 'Отдельно', 'В направлении'],
};
const props_ = {data: null, focus: null, selected: null};

$('propsBtn').addEventListener('click', () => openProps());
function openProps(focusName) {
  props_.focus = focusName || null;
  props_.selected = focusName ? 'tire:' + focusName : null;
  const search = field({type: 'search', placeholder: 'Поиск позиции', class: 'field pr-search', 'aria-label': 'Поиск позиции'});
  search.addEventListener('input', debounce(() => loadProps(search.value), 200));
  openPr('Свойства позиций', [
    h('p', {class: 'pr-text muted'}, 'Одна строка на позицию: меняете время или расходник — меняется сразу у легковых, джипов и категории С. ' +
      '«разное» — у типов машин значения не совпадают. Двойной щелчок по ячейке — изменить; вид, тип, зарплату и цену в наряде он переключает. «Зарплата: нет» — с позиции никому не начисляется. ' +
      '«В сводке смены: отдельно» — своя строка в сводке (утилизация, аргон), даже когда за смену её не было.'),
    h('div', {class: 'row'}, search, h('span', {class: 'pr-grow'}), h('span', {class: 'muted', id: 'propsCount'})),
    h('div', {class: 'pr-scroll pr-props-box'}, h('table', {class: 'table pr-table pr-props'},
      h('thead', {}, h('tr', {}, PROP_COLUMNS.map(([k, t]) => h('th', {class: k === 'title' || k === 'machines' ? null : 'pr-c'}, t)))),
      h('tbody', {id: 'propsRows'}))),
    h('div', {class: 'pr-acts'}, h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть')),
  ], 'pr-lg', showPage);
  return loadProps('');
}

async function loadProps(q) {
  const data = await act(() => papi('GET', '/api/price/props?q=' + encodeURIComponent(q || '')));
  if (!data) return;
  props_.data = data;
  drawProps();
  if (props_.focus) {
    const row = $('propsRows').querySelector('tr[aria-selected="true"]');
    if (row) row.scrollIntoView({block: 'center'});
    props_.focus = null;
  }
}

function drawProps() {
  const d = props_.data;
  const body = $('propsRows');
  if (!body) return;
  $('propsCount').textContent = d.rows.length === d.total ? `Позиций: ${d.total}` : `Найдено ${d.rows.length} из ${d.total}`;
  body.replaceChildren(...d.rows.map((row) => {
    const id = row.direction + ':' + row.name;
    return h('tr', {'aria-selected': String(props_.selected === id), onclick: (e) => {
      props_.selected = id;
      for (const tr of body.children) tr.setAttribute('aria-selected', String(tr === e.currentTarget));
    }}, PROP_COLUMNS.map(([k]) => {
      if (k === 'title' || k === 'machines') return h('td', {class: k === 'title' ? 'pr-name' : 'muted'}, row[k]);
      const diff = row[k] === 'разное';
      return h('td', {class: 'pr-c pr-edit' + (diff ? ' pr-diff' : ''), tabindex: 0, title: 'Двойной щелчок — изменить',
        ondblclick: () => propEdit(row, k), onkeydown: (e) => { if (e.key === 'Enter') propEdit(row, k); }}, row[k]);
    }));
  }));
}

async function propEdit(row, column) {
  if (TOGGLE_ASK[column]) {
    const res = await act(() => papi('POST', '/api/price/props/toggle', {direction: row.direction, name: row.name, column}));
    if (!res) return;
    if (res.ask) {
      const [question, yes, no] = TOGGLE_ASK[column];
      const send = async (value) => {
        closeModal2();
        if (await act(() => papi('POST', '/api/price/props/toggle', {direction: row.direction, name: row.name, column, value}))) afterProp();
      };
      openModal2(row.name, [h('p', {class: 'pr-text'}, question),
        h('div', {class: 'acts2'}, h('button', {type: 'button', class: 'btn lg', onclick: () => send(true)}, yes),
          h('button', {type: 'button', class: 'btn lg', onclick: () => send(false)}, no),
          h('button', {type: 'button', class: 'btn lg full', onclick: closeModal2}, 'Отмена'))]);
      return;
    }
    afterProp();
    return;
  }
  const info = props_.data.numbers[column];
  if (row.each.length === 1 || row[column] !== 'разное') askOne(row, column, info);
  else askEach(row, column, info);
}

function afterProp() { loadProps($('modalBody').querySelector('input[type="search"]').value); }

function askOne(row, column, info) {
  const first = row.each[0][column];
  const input = field({inputmode: 'decimal', class: 'field pr-num', value: String(first ?? 0), 'aria-label': info.title});
  openModal2(info.title, h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', '/api/price/props/set', {direction: row.direction, name: row.name, column, value: input.value}));
    if (!res) return;
    closeModal2();
    afterProp();
  }}, h('p', {class: 'full pr-text'}, h('b', {}, `«${row.name}»`), row.each.length > 1 ? ' — для всех типов машин' : ''),
  h('label', {}, info.prompt), input,
  h('div', {class: 'acts2 full pr-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal2}, 'Отмена'),
    h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить'))));
}

function askEach(row, column, info) {
  const inputs = row.each.map((t) => field({inputmode: 'decimal', class: 'field pr-num', value: t[column] === null ? '' : String(t[column]),
    'aria-label': t.title, 'data-id': t.id}));
  const firstShow = row.each[0][column];
  openModal2(`${row.name} — ${info.title.toLowerCase()}`, h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const values = {};
    for (const i of inputs) values[i.dataset.id] = i.value;
    const res = await act(() => papi('POST', '/api/price/props/set', {direction: row.direction, name: row.name, column, values}));
    if (!res) return;
    closeModal2();
    afterProp();
  }}, row.each.map((t, i) => [h('label', {}, t.title), inputs[i]]),
  h('button', {type: 'button', class: 'btn full', onclick: () => { for (const i of inputs) i.value = inputs[0].value; }},
    `Всем одинаково: ${firstShow === null ? 'по диаметру' : num(firstShow)}`),
  h('div', {class: 'acts2 full pr-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal2}, 'Отмена'),
    h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить'))));
}

// --- Журнал действий и PIN ------------------------------------------------------------
$('auditBtn').addEventListener('click', () => {
  const search = field({type: 'search', placeholder: 'Поиск в журнале', class: 'field pr-search', 'aria-label': 'Поиск в журнале'});
  const rows = h('tbody', {});
  const count = h('span', {class: 'muted'});
  const load = async () => {
    const d = await act(() => papi('GET', '/api/price/audit?q=' + encodeURIComponent(search.value)));
    if (!d) return;
    rows.replaceChildren(...d.rows.map((r) => h('tr', {}, h('td', {class: 'muted'}, r.when), h('td', {}, r.title), h('td', {class: 'pr-wrap'}, r.text))));
    count.textContent = !d.total ? 'Журнал пока пуст' : (search.value.trim() ? `Найдено ${d.rows.length} из ${d.total}` : `Записей: ${d.total}`);
  };
  search.addEventListener('input', debounce(load, 250));
  openPr('Журнал действий', [
    h('p', {class: 'pr-text muted'}, 'Записываются удаление нарядов, изменение цен и ставок зарплаты, выдача шин и неудачные попытки ввода PIN-кода.'),
    h('div', {class: 'row'}, search, h('span', {class: 'pr-grow'}), count),
    h('div', {class: 'pr-scroll pr-props-box'}, h('table', {class: 'table pr-table pr-audit'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Когда'), h('th', {}, 'Действие'), h('th', {}, 'Подробности'))), rows)),
    h('div', {class: 'pr-acts'}, h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть')),
  ], 'pr-lg');
  load();
});

$('pinBtn').addEventListener('click', () => {
  const pin = (label) => field({type: 'password', inputmode: 'numeric', maxlength: 12, 'aria-label': label, class: 'field pr-pin-sm'});
  const old = pin('Текущий PIN-код'), next = pin('Новый PIN-код'), repeat = pin('Повторите новый PIN-код');
  openPr('Смена PIN-кода', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', '/api/price/pin', {old: old.value, new: next.value, repeat: repeat.value}));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadState();
  }}, h('label', {}, 'Текущий PIN-код'), old, h('label', {}, 'Новый PIN-код'), next, h('label', {}, 'Повторите новый'), repeat,
  h('span', {class: 'hint'}, 'Только цифры, не короче 4, не 0000'),
  acts('Отмена', 'Сменить')));
});

// --- Мойка ------------------------------------------------------------------------------
async function loadWash(selectId) {
  const q = $('washSearch').value.trim();
  const data = await act(() => papi('GET', '/api/price/wash?q=' + encodeURIComponent(q)));
  if (!data) return;
  pr.wash = data;
  if (selectId) pr.washSelected = selectId;
  if (!data.rows.some((r) => r.id === pr.washSelected)) pr.washSelected = null;
  drawWash();
  if (selectId) scrollToSelected('washRows');
}

// Мойку можно назвать по-своему («Детейлинг») — заголовок прайса тогда с этим названием
function washPriceTitle() {
  const dir = navData && navData.directions.find((x) => x.key === 'wash');
  const title = dir ? dir.title : 'Мойка';
  return title === 'Мойка' ? 'Прайс мойки' : `Прайс · ${title}`;
}

function drawWash() {
  const d = pr.wash;
  $('pageTitle').textContent = washPriceTitle();
  const q = $('washSearch').value.trim();
  $('pageCount').textContent = q ? `найдено ${d.rows.length} из ${d.total}` : `${d.total} поз.`;
  $('washHidden').textContent = d.hidden ? `Скрытые (${d.hidden})` : 'Скрытые';
  $('washHead').replaceChildren(h('tr', {}, h('th', {class: 'pr-name'}, 'Услуга'), d.classes.map((c) => h('th', {class: 'num'}, c.title))));
  $('washRows').replaceChildren(...d.rows.map((row) => {
    const name = h('td', {class: 'pr-name'},
      row.goods ? h('i', {class: 'pr-dot pr-dot-goods'}) : h('i', {class: 'pr-dot', style: `background:${row.color}`}),
      h('span', {class: 'pr-nm'}, row.name),
      row.group ? h('span', {class: 'pr-tag'}, row.group) : null,
      row.goods ? h('span', {class: 'pr-tag'}, 'товар') : (row.editable ? h('span', {class: 'pr-tag'}, 'цена в наряде') : null));
    const cells = row.goods
      ? [h('td', {class: 'pr-flat', colspan: d.classes.length}, h('b', {}, rub(row.price)), h('span', {class: 'muted'}, ' · одна цена на все классы'))]
      : d.classes.map((c) => h('td', {class: 'num'}, h('b', {}, rub(row.classes[c.key].price)),
        h('span', {class: 'muted'}, ` · ${row.classes[c.key].minutes} мин`)));
    return h('tr', {'aria-selected': String(pr.washSelected === row.id), 'data-id': row.id,
      onclick: () => selectWash(row.id), ondblclick: () => { selectWash(row.id); openWashRow(row); }}, name, cells);
  }));
  $('washEmpty').hidden = d.rows.length > 0;
  $('washEmpty').textContent = d.total ? 'Ничего не нашлось — попробуйте по-другому' : 'В прайсе мойки пока пусто — «+ Услуга»';
}

function selectWash(id) {
  pr.washSelected = id;
  for (const tr of $('washRows').children) tr.setAttribute('aria-selected', String(Number(tr.dataset.id) === id));
}
function washRow() {
  const row = pr.wash && pr.wash.rows.find((r) => r.id === pr.washSelected);
  if (!row) toast('Выберите услугу в таблице');
  return row;
}
function openWashRow(row) { if (row.goods) washGoods(row); else washEditor(row); }

function washEditor(row) {
  const d = pr.wash;
  let color = row.color;
  const price = {}, minutes = {};
  const grid = h('div', {class: 'pr-wgrid'}, h('span', {class: 'pr-wh'}, 'Класс'), h('span', {class: 'pr-wh'}, 'Цена, ₽'), h('span', {class: 'pr-wh'}, 'Время, мин'),
    d.classes.map((c) => {
      price[c.key] = moneyField({value: String(row.classes[c.key].price), 'aria-label': `${c.title}: цена, ₽`});
      minutes[c.key] = field({inputmode: 'numeric', class: 'field pr-num', value: String(row.classes[c.key].minutes), 'aria-label': `${c.title}: время, мин`});
      return [h('span', {}, c.title), price[c.key], minutes[c.key]];
    }));
  const swatches = h('div', {class: 'pr-swatches', role: 'group', 'aria-label': 'Цвет на графике постов'});
  const drawSw = () => swatches.replaceChildren(...d.palette.map((c) => h('button', {type: 'button', class: 'pr-sw',
    style: `background:${c}`, 'aria-pressed': String(c === color), 'aria-label': 'Цвет ' + c, onclick: () => { color = c; drawSw(); }})));
  drawSw();
  openPr(row.name, h('form', {class: 'pr-wform', onsubmit: async (e) => {
    e.preventDefault();
    const body = {prices: {}, minutes: {}, color};
    for (const c of d.classes) { body.prices[c.key] = price[c.key].value; body.minutes[c.key] = minutes[c.key].value; }
    const res = await act(() => papi('POST', `/api/price/wash/${row.id}`, body));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadWash(row.id);
  }}, grid,
  h('div', {class: 'pr-colors'}, h('span', {class: 'muted'}, 'Цвет на графике постов'), swatches),
  h('p', {class: 'pr-note'}, 'Время подставляется в наряд по классу машины. В наряде его можно поменять для конкретной машины — прайс от этого не меняется.'),
  h('div', {class: 'acts2 pr-acts'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
    h('button', {type: 'submit', class: 'btn lg accent'}, 'Сохранить'))));
}

function washGoods(row) {
  const name = field({value: row ? row.name : '', maxlength: 200, 'aria-label': 'Название'});
  const price = moneyField({value: row ? String(row.price) : '', 'aria-label': 'Цена, ₽'});
  const purchase = moneyField({value: row && row.purchase ? String(row.purchase) : '', 'aria-label': 'Закупка, ₽'});
  openPr(row ? 'Товар мойки' : 'Новый товар мойки', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const body = {name: name.value, price: price.value, purchase: purchase.value};
    const res = await act(() => papi('POST', row ? `/api/price/wash/${row.id}/goods` : '/api/price/wash/goods', body));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadWash(row ? row.id : null);
  }}, h('label', {}, 'Название'), name, h('label', {}, 'Цена, ₽'), price, h('label', {}, 'Закупка, ₽'), purchase,
  h('span', {class: 'hint'}, 'Закупку можно не вписывать. Зарплата с товара не начисляется.'),
  acts('Отмена', row ? 'Сохранить' : 'Добавить товар')));
  name.focus();
}

$('washSearch').addEventListener('input', debounce(() => loadWash(), 200));
$('washAddGoods').addEventListener('click', () => washGoods(null));
$('washAdd').addEventListener('click', () => {
  const name = field({maxlength: 200, 'aria-label': 'Название'});
  const editable = h('input', {type: 'checkbox', id: 'waEd'});
  openPr('Новая услуга мойки', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', '/api/price/wash/service', {name: name.value, editable: editable.checked}));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadWash(res.id);
  }}, h('label', {}, 'Название'), name,
  h('span', {}), h('label', {class: 'pr-check', for: 'waEd'}, editable, 'цену вписывают в наряде (плавающая)'),
  h('span', {class: 'hint'}, 'Вписывают в наряде — цены по классам будут подсказкой. Иначе цена по классу машины из прайса. Цены и время — двойным щелчком по услуге.'),
  acts('Отмена', 'Добавить')));
  name.focus();
});
$('washRename').addEventListener('click', () => {
  const row = washRow();
  if (!row) return;
  const input = field({value: row.name, maxlength: 200, 'aria-label': 'Новое название'});
  openPr('Переименовать', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', `/api/price/wash/${row.id}/rename`, {name: input.value}));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadWash(row.id);
  }}, h('label', {}, 'Название'), input, acts('Отмена', 'Переименовать')));
  input.select();
});
// Группа услуги: «Мойка», «Детейлинг» — в прайсе и в наряде (01.12.2026)
$('washGroup').addEventListener('click', () => {
  const row = washRow();
  if (!row) return;
  const known = [...new Set((pr.wash ? pr.wash.rows : []).map((r) => r.group).filter(Boolean).concat(['Мойка', 'Детейлинг']))];
  const input = field({value: row.group || '', maxlength: 60, 'aria-label': 'Группа', list: 'washGroups'});
  const list = h('datalist', {id: 'washGroups'}, known.map((g) => h('option', {value: g})));
  openPr('Группа услуги', h('form', {class: 'form', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => papi('POST', `/api/price/wash/${row.id}/group`, {group: input.value}));
    if (!res) return;
    closeModal();
    toast(res.message);
    loadWash(row.id);
  }}, h('label', {}, 'Группа'), input, list,
  h('span', {class: 'hint'}, 'Например «Мойка» или «Детейлинг». В наряде услуги одной группы стоят вместе. Пусто — без группы.'),
  acts('Отмена', 'Сохранить')));
  input.select();
});
$('washEditable').addEventListener('click', async () => {
  const row = washRow();
  if (!row) return;
  if (row.goods) { toast('У товара цена одна — двойной щелчок по строке'); return; }
  const question = row.editable ? `«${row.name}»: снова брать цену по классу из прайса?`
    : `«${row.name}»: цену вписывать в наряде? Цены по классам останутся подсказкой.`;
  if (!await confirmPr('Цена в наряде', question, 'Да')) return;
  const res = await act(() => papi('POST', `/api/price/wash/${row.id}/editable`, {}));
  if (res) { toast(res.message); loadWash(row.id); }
});
$('washHide').addEventListener('click', async () => {
  const row = washRow();
  if (!row) return;
  if (!await confirmPr('Скрыть', `Скрыть «${row.name}» из прайса мойки? В старых нарядах позиция останется.`, 'Скрыть', true)) return;
  const res = await act(() => papi('POST', `/api/price/wash/${row.id}/hide`, {}));
  if (res) { toast(res.message); loadWash(); }
});

// Удалить услугу или товар мойки насовсем (владелец 29.11.2026)
async function deleteWash(row, after) {
  const name = row.name;
  if (!await confirmPr('Удалить', `Удалить «${name}» насовсем? Вернуть будет нельзя. Если по ней уже были наряды — в них она останется. Чтобы убрать на время, лучше «Скрыть».`, 'Удалить', true)) { if (after) after(); return; }
  const res = await act(() => papi('POST', `/api/price/wash/${row.id}/delete`, {}));
  if (res) toast(res.message);
  loadWash();
  if (after) after();
}
$('washDelete').addEventListener('click', () => {
  const row = washRow();
  if (row) deleteWash(row);
});

// Скрытые услуги мойки — вернуть (владелец 29.11.2026)
$('washHidden').addEventListener('click', openWashHidden);
async function openWashHidden() {
  const data = await act(() => papi('GET', '/api/price/wash/hidden'));
  if (!data) return;
  const list = data.rows.length
    ? h('div', {class: 'pr-list'}, data.rows.map((row) => h('div', {class: 'pr-list-row'},
      h('span', {}, row.name, row.goods ? h('span', {class: 'pr-tag'}, 'товар') : null),
      h('button', {type: 'button', class: 'btn', onclick: async () => {
        const res = await act(() => papi('POST', `/api/price/wash/${row.id}/restore`, {}));
        if (!res) return;
        toast(res.message);
        loadWash(res.id);
        openWashHidden();
      }}, 'Вернуть'),
      h('button', {type: 'button', class: 'btn', onclick: () => deleteWash(row, openWashHidden)}, 'Удалить'))))
    : h('p', {class: 'pr-empty'}, 'Скрытых позиций нет');
  openPr('Скрытые позиции мойки', [h('p', {class: 'pr-text muted'}, 'Их нет в прайсе мойки и на кнопках наряда. «Вернуть» — и позиция снова в прайсе со всеми ценами и минутами.'),
    list, h('div', {class: 'pr-acts'}, h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть'))]);
}

// --- Запуск --------------------------------------------------------------------------
window.addEventListener('beforeunload', (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });

async function openFromAddress() {
  // Для проверки вида: окно сразу открыто (&open=edit, props, new, goods, audit, pin, hidden, menu)
  const what = PARAMS.get('open');
  if (!what) return;
  if (what === 'wash-hidden') { openWashHidden(); return; }
  if (what === 'props') openProps();
  else if (what === 'props-each') {
    await openProps();
    const row = props_.data.rows.find((r) => r.minutes === 'разное');
    if (row) askEach(row, 'minutes', props_.data.numbers.minutes);
  }
  else if (what === 'audit') $('auditBtn').click();
  else if (what === 'pin') $('pinBtn').click();
  else if (pr.mode === 'wash') {
    const rows = pr.wash ? pr.wash.rows : [];
    if (what === 'new') $('washAdd').click();
    else if (what === 'goods') washGoods(rows.find((r) => r.goods) || null);
    else if (what === 'edit' && rows.find((r) => !r.goods)) { const r = rows.find((x) => !x.goods); selectWash(r.id); washEditor(r); }
  } else {
    const rows = pr.tire ? pr.tire.rows : [];
    if (what === 'new') newService();
    else if (what === 'goods') newGoods();
    else if (what === 'hidden') openHidden();
    else if (what === 'edit' || what === 'menu') {
      const row = rows.find((r) => !r.flat);
      if (!row) return;
      selectTire(row.id);
      const tr = $('tireRows').querySelector(`tr[data-id="${row.id}"]`);
      if (what === 'menu') { const b = tr.querySelector('.pr-more').getBoundingClientRect(); showMenu(b.right, b.bottom, row, true); }
      else startEdit(tr.querySelector('td[data-r="16"]') || tr.querySelector('td.pr-cell'), row, 16);
    }
  }
}

(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  pr.key = PARAMS.get('pkey') || sessionGet('price.key');
  if (PARAMS.get('pkey')) sessionSet('price.key', pr.key);
  if (!pr.key) { showLogin(); return; }
  await enter();
  if (!$('mainPage').hidden) openFromAddress();
})();
window.addEventListener('resize', () => { clearTimeout(pr.resize); pr.resize = setTimeout(() => drawNav('Прайс', pr.mode), 150); });
