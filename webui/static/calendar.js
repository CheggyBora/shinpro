// Раздел «Календарь» в новом виде. Раскладка — как в старом экране: месяц
// (справа — список выбранного дня), неделя и день по часам, фильтры по
// направлению и разделам; окно задачи или комментария, «всё по машине»,
// разделы задач. Считает и проверяет программа (webui/calendar_api.py).
'use strict';

const VIEWS = ['month', 'week', 'day'];
const cl = {view: VIEWS.includes(PARAMS.get('view')) ? PARAMS.get('view') : 'month', day: PARAMS.get('day') || null,
  data: null, slot: null, enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire',
  saved: null, openedAt: 0, resize: null};

const fmtDay = (iso) => iso.split('-').reverse().join('.');
const pad = (n) => String(n).padStart(2, '0');
const hhmm = (m) => `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
const catStyle = (it) => (it.color ? `--c:${it.color};--b:${it.background}` : null);

// --- Окна: размер, «назад» к окну задачи ------------------------------------
function win(title, body, size) {
  const box = $('modal').querySelector('.modal');
  box.classList.toggle('cl-mid', size === 'mid');
  box.classList.toggle('cl-wide', size === 'wide');
  cl.openedAt = Date.now();
  openModal(title, body);
}
// Запомнить открытое окно (поля остаются как есть) — и вернуться к нему
function keepModal() {
  const box = $('modal').querySelector('.modal');
  cl.saved = {title: $('modalTitle').textContent, nodes: [...$('modalBody').childNodes],
    size: box.classList.contains('cl-wide') ? 'wide' : box.classList.contains('cl-mid') ? 'mid' : null};
}
function backModal() {
  const s = cl.saved;
  cl.saved = null;
  if (s) win(s.title, s.nodes, s.size); else closeModal();
}
// Второй щелчок двойного щелчка не должен тут же закрыть только что открытое окно
$('modal').addEventListener('click', (e) => {
  if (e.target === $('modal') && Date.now() - cl.openedAt < 450) e.stopImmediatePropagation();
}, true);

// --- Загрузка и шапка ------------------------------------------------------------
function drawHeader() {
  drawMode(cl.enabled, cl.mode, (d) => { cl.mode = d; drawHeader(); });
  drawNav('Календарь', cl.mode);
}

async function load() {
  const data = await act(() => api('GET', `/api/calendar?view=${cl.view}` + (cl.day ? `&day=${cl.day}` : '')));
  if (!data) return;
  cl.data = data;
  cl.day = data.day;
  if (data.enabled && data.enabled.length) cl.enabled = data.enabled;
  if (!cl.enabled.includes(cl.mode)) cl.mode = cl.enabled[0];
  draw();
}

function draw() {
  const d = cl.data;
  $('range').textContent = d.title;
  $('overdue').hidden = !d.overdue;
  $('overdue').textContent = d.overdue ? `Просрочено: ${d.overdue}` : '';
  $('overdue').title = 'Неотмеченные задачи, у которых срок прошёл';
  for (const b of $('views').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.view === d.view));
  $('dirRow').hidden = !d.wash;
  $('dirs').replaceChildren(...d.directions.map((c) => h('button', {type: 'button', class: 'cl-f dir ' + c.key + (c.on ? ' on' : ''),
    'aria-pressed': String(c.on), onclick: () => setFilter({direction: c.key})}, c.title)));
  $('filters').replaceChildren(...d.filters.map((c) => h('button', {type: 'button',
    class: 'cl-f' + (c.on ? ' on' : '') + (c.color ? ' cat' : '') + (c.note ? ' note' : '') + (c.key === 'all' ? ' all' : ''),
    style: catStyle(c), 'aria-pressed': String(c.on), onclick: () => setFilter({toggle: c.key})},
  c.color ? h('span', {class: 'cl-dot'}) : null, c.note ? '✎ ' : null, c.title)));
  if (d.view === 'month') drawMonth(); else drawGrid();
  $('hint').textContent = d.view === 'month'
    ? 'Щелчок по дню — его записи справа, двойной щелчок по пустому месту дня — задача или комментарий. Щелчок по записи — открыть.'
    : 'Щелчок по свободному времени — выделить его, двойной — задача или комментарий. Щелчок по записи — открыть, наведение — полный текст.';
}

async function setFilter(body) {
  const res = await act(() => api('POST', '/api/calendar/filter', body));
  if (res) load();
}

// --- Запись: в клетке, на сетке, в списке --------------------------------------
function toneClass(it) { return 'tone-' + it.tone; }

function itemEl(it, extra) {
  return h('button', {type: 'button', class: 'cl-it ' + toneClass(it) + (extra ? ' ' + extra : ''), style: catStyle(it),
    title: it.tip, onclick: (e) => { e.stopPropagation(); openItem(it); }, ondblclick: (e) => e.stopPropagation()}, it.short);
}

function openItem(it) {
  if (it.partner) { openJob(it.id); return; }
  taskForm(it.id);
}
// Работа у партнёра — своя карточка (раздел «Касса»), как в старом окне
function openJob(id) { nav(`/cash#token=${encodeURIComponent(TOKEN)}&open=card-${id}`); }

function rowEl(it) {
  const tags = [];
  if (it.dir_title) tags.push(h('span', {class: 'cl-tag dir ' + it.direction}, it.dir_title));
  tags.push(it.note ? h('span', {class: 'cl-tag note'}, 'комментарий')
    : h('span', {class: 'cl-tag cat', style: catStyle(it)}, it.cat_title));
  if (it.overdue) tags.push(h('span', {class: 'cl-tag late'}, 'просрочено'));
  else if (it.soon) tags.push(h('span', {class: 'cl-tag soon'}, 'скоро'));
  return h('div', {class: 'cl-row' + (it.note ? ' note' : '') + (it.overdue ? ' late' : '') + (it.done ? ' done' : ''),
    role: 'button', tabindex: '0', title: it.tip, onclick: () => openItem(it),
    onkeydown: (e) => { if (e.key === 'Enter') openItem(it); }},
  h('span', {class: 'cl-when' + (it.overdue || it.past ? ' tone-late' : '')}, it.when),
  h('div', {class: 'cl-text'},
    h('div', {class: 'cl-tags'}, tags),
    h('div', {class: 'cl-title'}, it.body),
    it.plate ? h('button', {type: 'button', class: 'cl-plate', title: 'Всё по машине',
      onclick: (e) => { e.stopPropagation(); carInfo(it.plate); }}, it.plate) : null,
    it.sub ? h('div', {class: 'cl-sub'}, it.sub) : null),
  it.note ? null : h('button', {type: 'button', class: 'cl-check' + (it.done ? ' on' : ''),
    'aria-label': it.done ? 'Вернуть в работу' : 'Отметить: сделано', title: it.done ? 'Вернуть в работу' : 'Сделано',
    onclick: (e) => { e.stopPropagation(); toggleDone(it.id, !it.done); }}, it.done ? '✓' : ''));
}

async function toggleDone(id, done) {
  const res = await act(() => api('POST', `/api/calendar/task/${id}/done`, {done}));
  if (res) { toast(res.message); load(); }
}

// --- Месяц ------------------------------------------------------------------------
function drawMonth() {
  const m = cl.data.month;
  const weeks = m.cells.length / 7;
  const grid = h('div', {class: 'cl-month', style: `--weeks:${weeks}`},
    ...m.weekdays.map((w, i) => h('div', {class: 'cl-wd' + (i > 4 ? ' end' : '')}, w)),
    ...m.cells.map(cellEl));
  const side = h('aside', {class: 'cl-side', id: 'side'});
  $('body').className = 'cl-body month';
  $('body').replaceChildren(h('div', {class: 'cl-mscroll'}, grid), side);
  fitCells();
  drawSide(cl.data.side);
}

// Не влезло в клетку — прячем последние записи в «ещё N»: ничего не режется
function fitCells() {
  for (const cell of document.querySelectorAll('.cl-cell')) {
    const items = [...cell.querySelectorAll('.cl-it')];
    let more = cell.querySelector('.cl-more');
    let extra = Number(cell.dataset.more || 0);
    while (cell.scrollHeight > cell.clientHeight + 1 && items.length) {
      items.pop().remove();
      extra += 1;
      if (!more) { more = h('span', {class: 'cl-more'}); cell.append(more); }
      more.textContent = `ещё ${extra}`;
    }
  }
}

function cellEl(c) {
  return h('div', {class: 'cl-cell' + (c.other ? ' other' : '') + (c.today ? ' today' : '') + (c.date === cl.day ? ' on' : ''),
    'data-date': c.date, 'data-more': c.more, onclick: () => selectDay(c.date), ondblclick: () => choose({due_date: c.date})},
  h('span', {class: 'cl-num'}, String(c.day)),
  ...c.items.map((it) => itemEl(it)),
  c.more ? h('span', {class: 'cl-more'}, `ещё ${c.more}`) : null);
}

// Выделить день: сетку не перестраиваем — только рамку и список справа
async function selectDay(date) {
  cl.day = date;
  for (const cell of document.querySelectorAll('.cl-cell')) cell.classList.toggle('on', cell.dataset.date === date);
  const side = await act(() => api('GET', `/api/calendar/day?day=${date}`));
  if (side && cl.day === date) { cl.data.side = side; drawSide(side); }
}

function drawSide(s) {
  const list = h('div', {class: 'cl-list'},
    s.rows.length ? s.rows.map(rowEl)
      : h('p', {class: 'cl-empty'}, 'На этот день записей нет. «+ Задача» или «+ Комментарий».'));
  $('side').replaceChildren(h('h2', {}, s.title), list);
}

// --- Неделя и день — по часам ------------------------------------------------------
// Всё по часам — в процентах от высоты дня: на большом мониторе страница
// увеличена (zoom), и пиксели, измеренные скриптом, не совпали бы с CSS
const HOUR_MIN = 36;   // час не мельче — иначе запись не прочитать
function drawGrid() {
  const g = cl.data.grid;
  const [first, last] = g.hours;
  const hours = Math.max(last - first, 1);
  const pct = (minutes) => ((minutes / 60 - first) / hours * 100).toFixed(3) + '%';
  const cols = g.columns.map((c) => c.weight + 'fr').join(' ');
  if (cl.slot && !g.columns.some((c) => c.date === cl.slot.date)) cl.slot = null;
  const head = h('div', {class: 'cl-ghead', style: `grid-template-columns:${cols}`},
    ...g.columns.map((c) => h('button', {type: 'button', class: 'cl-dh' + (c.today ? ' today' : '') + (c.main ? ' main' : ''),
      title: c.main ? null : 'Открыть день', onclick: () => openDay(c.date)},
    c.side === 'prev' ? '‹ ' + c.head : c.side === 'next' ? c.head + ' ›' : c.head)));
  const band = h('div', {class: 'cl-band'},
    h('span', {class: 'cl-bl'}, 'без времени'),
    h('div', {class: 'cl-bcells', style: `grid-template-columns:${cols}`},
      ...g.columns.map((c) => h('div', {class: 'cl-bcell' + (c.today ? ' today' : '')}, c.loose.map((it) => itemEl(it))))));
  const labels = h('div', {class: 'cl-hours'});
  for (let n = 0; n < hours; n++) labels.append(h('span', {style: `top:${pct((first + n) * 60)}`}, `${first + n}:00`));
  const columns = h('div', {class: 'cl-gcols', style: `grid-template-columns:${cols};--hours:${hours}`});
  g.columns.forEach((c) => columns.append(columnEl(c, first, hours, pct, g.now)));
  const scroll = h('div', {class: 'cl-gscroll'},
    h('div', {class: 'cl-gbody', style: `height:${hours * HOUR_MIN}px`}, labels, columns));
  const before = document.querySelector('.cl-gscroll');
  const keep = before ? before.scrollTop : null;
  $('body').className = 'cl-body grid';
  $('body').replaceChildren(head, band, scroll);
  fitBlocks();
  // Не влез весь день — показываем с часа, близкого к «сейчас»
  if (keep !== null) scroll.scrollTop = keep;
  else if (g.now !== undefined && scroll.scrollHeight > scroll.clientHeight + 1) {
    const hour = scroll.scrollHeight / hours;
    scroll.scrollTop = Math.max(0, Math.floor(g.now / 60 - first - scroll.clientHeight / hour / 3) * hour);
  }
}

function columnEl(c, first, hours, pct, now) {
  const col = h('div', {class: 'cl-col' + (c.today ? ' today' : ''), 'data-date': c.date});
  const slotAt = (e) => {
    const rect = col.getBoundingClientRect();
    let m = Math.floor(((e.clientY - rect.top) / rect.height * hours + first) * 60);
    m = Math.max(first * 60, Math.min(m - (m % 30), 23 * 60 + 30));
    return {date: c.date, start: hhmm(m), end: m + 60 < 24 * 60 ? hhmm(m + 60) : null, minutes: m};
  };
  col.addEventListener('click', (e) => {
    if (e.target !== col) return;
    cl.slot = slotAt(e);
    cl.day = c.date;
    drawSlot();
  });
  col.addEventListener('dblclick', (e) => {
    if (e.target !== col) return;
    const s = slotAt(e);
    choose({due_date: s.date, due_time: s.start, end_time: s.end});
  });
  for (const it of c.timed) {
    // Не <button>: у кнопки браузер не даёт честно измерить, влез ли текст
    const el = h('div', {role: 'button', tabindex: '0', class: 'cl-block ' + toneClass(it),
      onkeydown: (e) => { if (e.key === 'Enter') openItem(it); },
      style: `${catStyle(it) || ''};top:calc(${pct(it.start)} + 1px);height:max(22px, calc(${pct(it.end)} - ${pct(it.start)} - 2px));` +
        `left:calc(${it.lane * 100 / it.lanes}% + 3px);width:calc(${100 / it.lanes}% - 6px)`,
      title: it.tip, onclick: (e) => { e.stopPropagation(); openItem(it); }, ondblclick: (e) => e.stopPropagation()},
    h('span', {class: 'cl-btext'}, h('b', {}, it.time), ' ', it.note ? '✎ ' + it.title : it.title),
    it.plate ? h('span', {class: 'cl-bplate'}, it.plate) : null);
    col.append(el);
  }
  if (now !== undefined && c.today && now >= first * 60 && now <= (first + hours) * 60) {
    col.append(h('div', {class: 'cl-now', style: `top:${pct(now)}`}));
  }
  col.dataset.first = first;
  col.dataset.hours = hours;
  return col;
}

// Текст записи — сколько строк влезает (без обрезанных пополам строк);
// номер машины — только если влез целиком
function fitBlocks() {
  for (const block of document.querySelectorAll('.cl-block')) {
    const text = block.querySelector('.cl-btext');
    const plate = block.querySelector('.cl-bplate');
    const room = block.clientHeight - 4;
    const over = () => text.offsetHeight + (plate && plate.isConnected ? plate.offsetHeight : 0) > room;
    let lines = 8;
    text.style.webkitLineClamp = lines;
    if (plate && over()) plate.remove();
    while (lines > 1 && over()) text.style.webkitLineClamp = --lines;
  }
}

// Выделенное время — рамкой; «+ Задача» и «+ Комментарий» поставят запись туда
function drawSlot() {
  for (const old of document.querySelectorAll('.cl-slot')) old.remove();
  if (!cl.slot) return;
  const col = document.querySelector(`.cl-col[data-date="${cl.slot.date}"]`);
  if (!col) return;
  const first = Number(col.dataset.first), hours = Number(col.dataset.hours);
  const pct = (minutes) => ((minutes / 60 - first) / hours * 100).toFixed(3) + '%';
  const end = Math.min(cl.slot.minutes + 60, (first + hours) * 60);
  col.prepend(h('div', {class: 'cl-slot', style: `top:${pct(cl.slot.minutes)};height:calc(${pct(end)} - ${pct(cl.slot.minutes)})`},
    h('span', {}, cl.slot.start + (cl.slot.end ? '–' + cl.slot.end : ''))));
}

function openDay(date) { cl.view = 'day'; cl.day = date; cl.slot = null; load(); }

// --- Что поставить: задача или комментарий --------------------------------------
const DAY_TITLES = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье'];
const MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
function dayTitle(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  const wd = (new Date(y, m - 1, d).getDay() + 6) % 7;
  return `${DAY_TITLES[wd]}, ${d} ${MONTHS[m - 1]}`;
}

function choose(when) {
  const title = dayTitle(when.due_date) + (when.due_time ? ` · ${when.due_time}` : '');
  win(title, [
    h('button', {type: 'button', class: 'opt', onclick: () => newEntry('task', when)},
      h('b', {}, 'Задача'), h('span', {class: 'r muted'}, 'уйдёт в Telegram')),
    h('button', {type: 'button', class: 'opt', onclick: () => newEntry('note', when)},
      h('b', {}, 'Комментарий'), h('span', {class: 'r muted'}, 'просто запись на день'))]);
  // Ничего не выбрано заранее — выбирают сами
  if (document.activeElement) document.activeElement.blur();
}

function newEntry(kind, when) {
  const d = cl.data;
  let defaults = when;
  // В неделе и дне выделили время — запись туда
  if (!defaults && d.view !== 'month' && cl.slot) defaults = {due_date: cl.slot.date, due_time: cl.slot.start, end_time: cl.slot.end};
  defaults = {due_date: cl.day, ...(defaults || {})};
  // Отмечен один раздел — новая задача в него
  const sections = d.filters.filter((f) => f.on && f.color);
  const allOn = d.filters.some((f) => f.key === 'all' && f.on);
  defaults.category = !allOn && sections.length === 1 ? sections[0].key : 'work';
  defaults.direction = d.wash ? (d.direction === 'all' ? null : d.direction) : 'tire';
  defaults.kind = kind;
  taskForm(null, defaults);
}

// --- Окно задачи или комментария -------------------------------------------------
function field(attrs) { return h('input', {class: 'field', autocomplete: 'off', ...attrs}); }

async function taskForm(id, defaults) {
  const form = await act(() => api('GET', id ? `/api/calendar/task/${id}` : '/api/calendar/form'));
  if (!form) return;
  if (form.partner) { openJob(form.id); return; }
  const t = form.task || null;
  defaults = defaults || {};
  const f = {kind: t ? t.kind : defaults.kind || 'task', direction: t ? t.direction : (form.wash ? defaults.direction || null : 'tire'),
    category: t ? t.category : defaults.category || 'work', touched: false, checked: new Set(), personal: true, shown: []};
  const parties = () => (f.direction ? form.parties[f.direction] || [] : []);

  // Задача | Комментарий
  const kindSeg = h('div', {class: 'seg', role: 'group', 'aria-label': 'Что это'});
  const drawKind = () => kindSeg.replaceChildren(...[['task', 'Задача'], ['note', 'Комментарий']].map(([k, title]) =>
    h('button', {type: 'button', 'aria-pressed': String(f.kind === k), onclick: () => setKind(k)}, title)));

  // Где: шиномонтаж или мойка — у новой выбирают сами, у старой не меняется
  let whereRow = null;
  const whereBox = h('div', {class: 'cl-picks'});
  const drawWhere = () => whereBox.replaceChildren(...form.directions.map((d) => h('button', {type: 'button',
    class: 'btn cl-pick' + (f.direction === d.key ? ' on' : ''), 'aria-pressed': String(f.direction === d.key),
    onclick: () => { f.direction = d.key; drawWhere(); drawCats(); drawParties(); drawNotify(); }}, d.title)));
  if (form.wash) {
    if (t) whereRow = [h('label', {}, 'Где'), h('b', {}, form.directions.find((d) => d.key === f.direction).title)];
    else { drawWhere(); whereRow = [h('label', {}, 'Где *'), whereBox]; }
  }

  const date = field({type: 'date', class: 'field cl-date', value: t ? t.due_date : defaults.due_date, 'aria-label': 'Дата'});
  const from = field({class: 'field cl-time', value: (t ? t.due_time : defaults.due_time) || '', placeholder: 'ЧЧ:ММ', 'aria-label': 'Время с'});
  const till = field({class: 'field cl-time', value: (t ? t.end_time : defaults.end_time) || '', placeholder: 'ЧЧ:ММ', 'aria-label': 'Время до'});
  const timeRow = h('div', {class: 'row cl-when-row'}, date, h('span', {class: 'muted'}, 'с'), from, h('span', {class: 'muted'}, 'до'), till,
    h('span', {class: 'cl-small muted'}, 'время можно не ставить'));

  const cats = h('div', {class: 'cl-picks wrap'});
  function drawCats() {
    if (!f.direction) { cats.replaceChildren(h('span', {class: 'muted cl-small'}, 'появится после выбора направления')); return; }
    const rows = form.categories[f.direction] || [];
    if (!rows.some((r) => r.key === f.category)) f.category = 'work';
    cats.replaceChildren(...rows.map((r) => h('button', {type: 'button', class: 'btn cl-pick cat' + (f.category === r.key ? ' on' : ''),
      style: catStyle(r), 'aria-pressed': String(f.category === r.key),
      onclick: () => { f.category = r.key; drawCats(); if (!f.touched) drawNotify(); }},
    h('span', {class: 'cl-dot'}), r.title + (r.hidden ? ' (скрыт)' : ''))));
  }

  // Машина: номер с подсказкой, владелец, «всё по машине»
  const ownerText = h('span', {class: 'cl-owner muted'}, t ? t.owner : '');
  const plate = platePicker(t ? t.plate : defaults.plate || '', async (value) => {
    if (!value.trim()) { ownerText.textContent = ''; return; }
    const res = await act(() => api('GET', `/api/calendar/owner?plate=${encodeURIComponent(value)}`));
    if (res) { plate.input.value = res.plate; ownerText.textContent = res.owner; }
  });
  const carBtn = h('button', {type: 'button', class: 'btn', onclick: () => {
    if (!plate.input.value.trim()) { toast('Впишите номер машины'); return; }
    keepModal();
    carInfo(plate.input.value, true);
  }}, 'Открыть машину');
  const carRow = h('div', {class: 'cl-carrow'}, plate.box, carBtn, ownerText);

  const party = h('select', {class: 'field', 'aria-label': 'Контрагент', onchange: () => drawNotify()});
  function drawParties() {
    const keep = party.value || (t ? t.party : '');
    party.replaceChildren(h('option', {value: ''}, '—'), ...parties().map((p) => h('option', {value: p.uid, selected: p.uid === keep}, p.name)));
    party.disabled = !f.direction;
  }

  const title = field({value: t ? t.title : defaults.title || '', maxlength: '200', 'aria-label': 'Что сделать'});
  const note = h('textarea', {class: 'field cl-area', rows: '2', 'aria-label': 'Подробно'});
  note.value = t ? t.note : '';
  const amount = field({class: 'field cl-amount', value: t ? t.amount : '', inputmode: 'decimal', 'aria-label': 'Сумма'});
  const comment = h('textarea', {class: 'field cl-area', rows: '5', 'aria-label': 'Комментарий'});
  comment.value = t ? t.comment : '';

  // Кому сообщить в Telegram — только у новой задачи: уходит один раз
  const notifyBox = h('div', {class: 'cl-notify'});
  function drawNotify() {
    if (t) return;
    const chosen = parties().find((p) => p.uid === party.value);
    const nick = chosen && chosen.telegram ? chosen.telegram.toLowerCase() : '';
    const people = form.people.filter((p) => !nick || p.username !== nick);
    if (!f.touched) f.checked = new Set((form.notify_defaults || {})[f.category] || []);
    f.shown = people;
    const lines = people.map((p) => h('label', {class: 'cl-checkline'},
      h('input', {type: 'checkbox', checked: f.checked.has(p.chat), onchange: (e) => {
        f.touched = true;
        if (e.target.checked) f.checked.add(p.chat); else f.checked.delete(p.chat);
      }}), h('span', {}, p.title)));
    if (!form.people.length) lines.push(h('span', {class: 'muted cl-small'}, 'Telegram не настроен — «Настройки» → «Telegram»'));
    f.personal = true;
    if (chosen && chosen.telegram) {
      lines.push(h('label', {class: 'cl-checkline'}, h('input', {type: 'checkbox', checked: true,
        onchange: (e) => { f.personal = e.target.checked; }}), h('span', {}, `Контрагенту лично: ${chosen.name}  @${chosen.telegram}`)));
    }
    notifyBox.replaceChildren(...lines);
  }

  const hint = h('p', {class: 'cl-small muted cl-formhint'});
  const rows = {
    where: whereRow,
    time: [h('label', {}, 'Когда'), timeRow],
    cat: [h('label', {}, 'Раздел'), cats],
    car: [h('label', {}, 'Машина'), carRow],
    party: [h('label', {}, 'Контрагент'), party],
    title: [h('label', {}, 'Что сделать'), title],
    note: [h('label', {}, 'Подробно'), note],
    amount: [h('label', {}, 'Сумма, ₽'), amount],
    comment: [h('label', {}, 'Комментарий'), comment],
    notify: t ? null : [h('label', {}, 'Уведомить'), notifyBox],
  };
  const grid = h('div', {class: 'form cl-form'}, Object.values(rows).filter(Boolean));

  function setKind(kind) {
    // Текст переносим из одного вида в другой: передумали — не набирать заново
    if (kind !== f.kind) {
      if (kind === 'note') {
        comment.value = [title.value.trim(), note.value.trim()].filter(Boolean).join('\n');
      } else {
        const text = comment.value.trim();
        const cut = text.indexOf('\n');
        title.value = (cut < 0 ? text : text.slice(0, cut)).slice(0, 200);
        note.value = cut < 0 ? '' : text.slice(cut + 1).trim();
      }
    }
    f.kind = kind;
    const isNote = kind === 'note';
    for (const [key, pair] of Object.entries(rows)) {
      if (!pair) continue;
      const shown = isNote ? ['where', 'time', 'comment'].includes(key) : key !== 'comment';
      for (const el of pair) el.hidden = !shown;
    }
    if (doneBtn) doneBtn.hidden = isNote;
    hint.textContent = isNote
      ? 'Комментарий — просто запись на день: без галочки, не напоминает и не краснеет. Видят все — в цеху и в дашборде.'
      : 'Задача — с галочкой «сделано»: уходит в Telegram, краснеет, если просрочена, и переходит на завтра, пока её не отметят.';
    $('modalTitle').textContent = t ? (isNote ? 'Комментарий' : 'Задача') : (isNote ? 'Новый комментарий' : 'Новая задача');
    drawKind();
  }

  // Перенос и действия — у существующей записи
  let doneBtn = null;
  const extra = [];
  if (t) {
    extra.push(h('div', {class: 'cl-move'}, h('span', {class: 'muted'}, 'Перенести'),
      ...[['+1 час', {hours: 1}], ['Завтра', {days: 1}], ['Через неделю', {days: 7}]].map(([text, how]) =>
        h('button', {type: 'button', class: 'btn', onclick: () => moveTask(t.id, how)}, text)),
      h('span', {class: 'cl-small muted'}, 'или поменяйте дату и «Сохранить»')));
    extra.push(h('p', {class: 'cl-small muted cl-info'}, t.info));
    doneBtn = h('button', {type: 'button', class: 'btn', onclick: async () => {
      const res = await act(() => api('POST', `/api/calendar/task/${t.id}/done`, {done: !t.done}));
      if (res) { closeModal(); toast(res.message); load(); }
    }}, t.done ? 'Вернуть в работу' : '✓ Сделано');
  }
  const save = h('button', {type: 'button', class: 'btn accent', onclick: async () => {
    if (!f.direction) { toast('Выберите, шиномонтаж это или мойка', true); return; }
    const body = {kind: f.kind, direction: f.direction, due_date: date.value, due_time: from.value, end_time: till.value,
      category: f.category, title: title.value, note: note.value, plate: plate.input.value, party: party.value,
      amount: amount.value, comment: comment.value,
      notify: !t && f.shown.length ? [...f.checked].filter((c) => f.shown.some((p) => p.chat === c)) : null,
      personal: f.personal};
    save.disabled = true;
    const res = await act(() => api(t ? 'PATCH' : 'POST', t ? `/api/calendar/task/${t.id}` : '/api/calendar/task', body));
    save.disabled = false;
    if (res) { closeModal(); toast(res.message); load(); }
  }}, 'Сохранить');
  const foot = h('div', {class: 'cl-foot'},
    doneBtn, t ? h('button', {type: 'button', class: 'btn danger', onclick: () => deleteTask(t, f.kind)}, 'Удалить') : null,
    h('span', {class: 'grow'}),
    h('button', {type: 'button', class: 'btn', onclick: closeModal}, 'Отмена'), save);

  cl.saved = null;
  win(t ? 'Задача' : 'Новая задача', [kindSeg, grid, hint, ...extra, foot], 'mid');
  drawCats();
  drawParties();
  drawNotify();
  setKind(f.kind);
  (f.kind === 'note' ? comment : title).focus();
}

async function moveTask(id, how) {
  const res = await act(() => api('POST', `/api/calendar/task/${id}/move`, how));
  if (res) { closeModal(); toast(res.message); load(); }
}

async function deleteTask(t, kind) {
  keepModal();
  const what = kind === 'note' ? 'комментарий' : 'задачу';
  const text = kind === 'note' ? (t.comment || t.title) : t.title;
  $('modal').querySelector('.modal').classList.remove('cl-mid', 'cl-wide');
  if (!await confirmModal(`Удалить ${what}`, `Удалить «${text.split('\n')[0]}»?`, 'Удалить', true)) { backModal(); return; }
  cl.saved = null;
  const res = await act(() => api('POST', `/api/calendar/task/${t.id}/delete`, {}));
  if (res) { toast(res.message); load(); }
}

// Номер машины с подсказкой — как в нарядах: знакомые номера и владельцы
function platePicker(initial, onPick) {
  const input = field({class: 'field cl-plate-in', value: initial, placeholder: 'номер', 'aria-label': 'Номер машины'});
  const list = h('div', {class: 'cl-sugg', role: 'listbox', hidden: true});
  let timer = null, items = [], last = initial;
  const pick = (value) => { list.hidden = true; input.value = value; last = value; onPick(value); };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const q = input.value.trim();
      if (!q) { list.hidden = true; return; }
      const res = await act(() => api('GET', `/api/calendar/plates?q=${encodeURIComponent(q)}`));
      items = res ? res.plates : [];
      list.replaceChildren(...items.map((p) => h('button', {type: 'button', class: 'cl-sugg-it', role: 'option',
        onmousedown: (e) => e.preventDefault(), onclick: () => pick(p),
        onkeydown: (e) => { if (e.key === 'Escape') { e.stopPropagation(); list.hidden = true; input.focus(); } }}, p)));
      list.hidden = !items.length || document.activeElement !== input;
    }, 150);
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); pick(!list.hidden && items.length ? items[0] : input.value); }
    else if (e.key === 'ArrowDown' && !list.hidden && list.firstChild) { e.preventDefault(); list.firstChild.focus(); }
    else if (e.key === 'Escape' && !list.hidden) { e.stopPropagation(); list.hidden = true; }
  });
  input.addEventListener('blur', () => setTimeout(() => {
    if (list.contains(document.activeElement)) return;
    list.hidden = true;
    if (input.value !== last) { last = input.value; onPick(input.value); }
  }, 150));
  return {input, box: h('div', {class: 'cl-platebox'}, input, list)};
}

// --- Всё по машине (ui/car_info.py) ----------------------------------------------
async function carInfo(plate, fromForm) {
  const d = await act(() => api('GET', `/api/calendar/car?plate=${encodeURIComponent(plate)}`));
  if (!d) { if (fromForm) backModal(); return; }
  if (!fromForm) cl.saved = null;
  const lines = (rows, empty) => (rows.length ? rows.map((r) => h('div', {class: 'cl-line' + (r.muted ? ' muted' : '')},
    h('span', {class: 'cl-lleft'}, r.left),
    r.thumb ? h('img', {class: 'cl-thumb', src: r.thumb, alt: 'Снимок машины', title: 'Открыть крупно',
      onclick: () => bigPhoto(r.id, d.plate)}) : null,
    h('span', {class: 'cl-ltext'}, r.text))) : [h('p', {class: 'muted cl-none'}, empty)]);
  const body = [
    h('div', {class: 'cl-carhead'}, h('span', {class: 'cl-bigplate'}, d.plate), d.facts ? h('span', {class: 'muted'}, d.facts) : null),
    d.photo ? h('figure', {class: 'cl-photo'}, h('img', {src: d.photo, alt: 'Последнее фото машины', title: 'Открыть крупно',
      onclick: () => bigPhoto(d.photo_order, d.plate)}), h('figcaption', {class: 'muted cl-small'}, d.photo_when)) : null,
    h('h3', {}, 'Владелец'),
    d.owner ? h('dl', {class: 'kv'}, d.owner.map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)])) : h('p', {class: 'muted cl-none'}, 'не записан'),
    h('h3', {}, 'На хранении'), ...lines(d.storage, 'комплектов нет'),
    h('h3', {}, 'Задачи'), ...lines(d.tasks, 'задач нет'),
    h('h3', {}, 'История нарядов'), ...lines(d.orders, 'нарядов нет'),
    h('div', {class: 'cl-foot'},
      h('button', {type: 'button', class: 'btn accent', onclick: () => newOrder(d.plate)}, 'Создать наряд'),
      d.client_id ? h('button', {type: 'button', class: 'btn', onclick: () => {
        nav(`/clients#token=${encodeURIComponent(TOKEN)}&client=${d.client_id}`);
      }}, 'Карточка клиента') : null,
      h('span', {class: 'grow'}),
      h('button', {type: 'button', class: 'btn cl-close', onclick: () => backModal()}, cl.saved ? 'Назад к задаче' : 'Закрыть'))];
  win(`Машина ${d.plate}`, body, 'mid');
  // Enter не должен сразу открыть наряд — фокус ни на чём
  if (document.activeElement) document.activeElement.blur();
}

async function bigPhoto(orderId, plate) {
  const res = await act(() => api('GET', `/api/calendar/photo/${orderId}`));
  if (!res) return;
  // Назад — к тому же окну машины (окно задачи под ним не трогаем)
  const box = $('modal').querySelector('.modal');
  const prev = {title: $('modalTitle').textContent, nodes: [...$('modalBody').childNodes],
    size: box.classList.contains('cl-wide') ? 'wide' : box.classList.contains('cl-mid') ? 'mid' : null};
  win(`Фото ${plate}`, [h('img', {class: 'cl-big', src: res.src, alt: 'Снимок машины'}),
    h('div', {class: 'cl-foot'}, h('span', {class: 'grow'}),
      h('button', {type: 'button', class: 'btn', onclick: () => win(prev.title, prev.nodes, prev.size)}, 'Назад'))], 'wide');
}

// Как open_plate старого экрана: окно создания наряда с данными машины и клиентом
function newOrder(plate) {
  nav(`/orders#token=${encodeURIComponent(TOKEN)}&mode=${cl.mode}&open=create-${encodeURIComponent(plate)}`);
}

// --- Разделы задач (ui/task_sections_editor.py) ----------------------------------
async function sectionsEditor(selected) {
  const d = await act(() => api('GET', '/api/calendar/sections'));
  if (!d) return;
  let key = selected || null;
  const where = h('select', {class: 'field', 'aria-label': 'Новый раздел — для'}, d.where.map((w) => h('option', {value: w}, w)));
  const body = h('tbody');
  const drawRows = () => body.replaceChildren(...d.rows.map((r) => h('tr', {'aria-selected': String(r.key === key),
    onclick: () => { key = r.key; drawRows(); }, ondblclick: () => { key = r.key; rename(); }},
  h('td', {}, h('span', {class: 'cl-tag cat', style: catStyle(r)}, r.title)), h('td', {}, r.where),
  h('td', {class: r.hidden ? 'muted' : null}, r.state))));
  drawRows();
  const need = () => { if (!key) toast('Выберите раздел в списке'); return key; };
  const run = async (path, extra) => {
    const res = await act(() => api('POST', path, extra));
    if (res) { toast(res.message); sectionsEditor(res.key || key); }
  };
  const rename = () => { if (need()) askTitle('Переименовать', 'Новое название', d.rows.find((r) => r.key === key).title, 'Сохранить',
    (value) => run('/api/calendar/sections/rename', {key, title: value}), () => sectionsEditor(key)); };
  win('Разделы задач', [
    h('p', {class: 'cl-small muted cl-formhint'}, 'Встроенные разделы можно переименовать и скрыть, свои — добавить и перекрасить. ' +
      'Удалить нельзя: у старых задач раздел остаётся, а в новых скрытый не предлагается. «Рабочую» не скрыть.'),
    h('div', {class: 'cl-sectable'}, h('table', {class: 'table'},
      h('thead', {}, h('tr', {}, h('th', {}, 'Раздел'), h('th', {}, 'Где'), h('th', {}, 'В новых задачах'))), body)),
    h('div', {class: 'cl-foot wrap'},
      h('button', {type: 'button', class: 'btn', onclick: () => askTitle('Новый раздел', 'Название, например «От контрагента»', '', 'Добавить',
        (value) => run('/api/calendar/sections', {title: value, where: where.value}), () => sectionsEditor(key),
        d.wash ? [h('label', {class: 'cl-small muted'}, 'Для чего'), where] : null)}, '+ Раздел'),
      h('button', {type: 'button', class: 'btn', onclick: rename}, 'Переименовать'),
      h('button', {type: 'button', class: 'btn', onclick: () => { if (need()) run('/api/calendar/sections/color', {key}); }}, 'Другой цвет'),
      h('button', {type: 'button', class: 'btn', onclick: () => { if (need()) run('/api/calendar/sections/hidden', {key}); }}, 'Скрыть / показать'),
      h('span', {class: 'grow'}),
      h('button', {type: 'button', class: 'btn cl-close', onclick: () => { closeModal(); load(); }}, 'Готово'))], 'wide');
  if (document.activeElement) document.activeElement.blur();
}

function askTitle(title, label, value, okText, onOk, onBack, extra) {
  const input = field({value, maxlength: '30', 'aria-label': label});
  const ok = () => onOk(input.value);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') ok(); });
  win(title, [h('label', {class: 'cl-small muted'}, label), input, extra,
    h('div', {class: 'cl-foot'}, h('span', {class: 'grow'}),
      h('button', {type: 'button', class: 'btn', onclick: onBack}, 'Назад'),
      h('button', {type: 'button', class: 'btn accent', onclick: ok}, okText))]);
  input.focus();
}

// --- Кнопки сверху ----------------------------------------------------------------
async function shift(step) {
  const res = await act(() => api('GET', `/api/calendar/shift?view=${cl.view}&day=${cl.day}&step=${step}`));
  if (res) { cl.day = res.day; cl.slot = null; load(); }
}
$('prev').addEventListener('click', () => shift(-1));
$('next').addEventListener('click', () => shift(1));
$('todayBtn').addEventListener('click', () => { cl.day = cl.data ? cl.data.today : null; cl.slot = null; load(); });
$('views').addEventListener('click', (e) => {
  const view = e.target.dataset && e.target.dataset.view;
  if (view && view !== cl.view) { cl.view = view; load(); }
});
$('taskBtn').addEventListener('click', () => newEntry('task'));
// Быстрые кнопки (02.12.2026): номер — из машин в цеху, размер подставится сам
async function quickMenu() {
  const data = await act(() => api('GET', `/api/quick?mode=${cl.mode}`));
  if (!data) return;
  if (!data.buttons.length) { toast('Быстрых кнопок нет — Настройки → Telegram → «Быстрые кнопки»', true); return; }
  openModal('Быстро', h('div', {class: 'qk-pick'}, data.buttons.map((b) => h('button', {type: 'button', class: 'btn lg wide',
    onclick: () => quickDialog(b, {mode: cl.mode, cars: data.cars}, () => load())}, b.title,
    h('span', {class: 'muted small'}, ` · ${b.section_title}`)))));
}
$('quickBtn').addEventListener('click', quickMenu);
api('GET', '/api/quick').then((q) => { $('quickBtn').hidden = !q.buttons.length; }).catch(() => {});
$('noteBtn').addEventListener('click', () => newEntry('note'));
$('sectionsBtn').addEventListener('click', () => sectionsEditor());

(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  await load();
  drawHeader();
  // Для снимков и ссылок: открыть окно сразу (#open=task|note|choose|sections|task-<id>|car-<номер>)
  const open = PARAMS.get('open');
  if (open === 'task' || open === 'note') newEntry(open);
  else if (open === 'choose') choose({due_date: cl.day});
  else if (open === 'sections') sectionsEditor();
  else if (open && open.startsWith('task-')) taskForm(Number(open.slice(5)));
  else if (open && open.startsWith('car-')) { embedWatch($('modal')); carInfo(open.slice(4)).then(() => { if (EMBED && $('modal').hidden) embedClosed(); }); }
  // Задачи приходят и из дашборда — календарь обновляется сам, пока на него смотрят
  setInterval(() => { if ($('modal').hidden && !document.hidden) load().then(drawSlot); }, 20000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && $('modal').hidden) load().then(drawSlot); });
})();
window.addEventListener('resize', () => {
  clearTimeout(cl.resize);
  cl.resize = setTimeout(() => { drawNav('Календарь', cl.mode); if (cl.data) { draw(); drawSlot(); } }, 150);
});
