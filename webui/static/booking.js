// Раздел «Запись» в новом виде. Раскладка — как в старом экране: лента дня
// (время сверху вниз, колонка на пост), посты под запись, живая очередь.
// Мойка — графиком постов с часами (как согласовали 27.11.2026).
'use strict';

const WHEELS = [['assembled', 'В сборе'], ['tires', 'Только шины'], ['unknown', 'Не выяснили']];
const WASH_CLASSES = [['sedan', 'Седан'], ['crossover', 'Кроссовер'], ['jeep', 'Джип'], ['minivan', 'Минивэн']];
const bk = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire', page: PARAMS.get('page') || localGet('bk.page') || 'day',
  day: PARAMS.get('day') || null, data: null, chosenPosts: null, scope: 1, applied: null, queue: null, selected: null};

// --- Шапка и вкладки -----------------------------------------------------------
function drawHeader() {
  drawMode(bk.enabled, bk.mode, (d) => { bk.mode = d; drawHeader(); loadDay(); });
  drawNav('Запись', bk.mode);
}

function showPage(page) {
  if (page === 'queue' && bk.data && !bk.data.queue) page = 'day';
  bk.page = page;
  localSet('bk.page', page);
  for (const b of $('pages').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.page === page));
  $('dayPage').hidden = page !== 'day';
  $('queuePage').hidden = page !== 'queue';
  if (page === 'queue') loadQueue();
}
$('pages').addEventListener('click', (e) => { if (e.target.dataset.page) showPage(e.target.dataset.page); });

// --- Лента дня -----------------------------------------------------------------
async function loadDay(day) {
  if (day !== undefined) bk.day = day;
  const data = await act(() => api('GET', `/api/booking/day?direction=${bk.mode}` + (bk.day ? `&day=${bk.day}` : '')));
  if (!data) return;
  const dayChanged = !bk.data || bk.data.day !== data.day || bk.data.direction !== data.direction;
  bk.data = data;
  bk.day = data.day;
  if (dayChanged || bk.chosenPosts === null) bk.chosenPosts = data.posts;
  drawDay(dayChanged);
}

function drawDay(scroll) {
  const d = bk.data;
  $('day').value = d.day;
  $('dayTitle').textContent = d.title;
  // Вкладка очереди — только у шиномонтажа и когда есть посты
  $('pages').hidden = !d.queue;
  if (!d.queue && bk.page === 'queue') showPage('day');
  const offline = d.remote && !d.online;
  $('offline').hidden = !offline;
  $('offline').textContent = offline ? `Нет связи с сервером. ${d.fetched ? 'Показано на ' + d.fetched : 'Данных за этот день ещё не получали'}. Записать и отменить сейчас нельзя` : '';
  $('bookBtn').disabled = offline;
  $('applyBtn').disabled = offline;
  drawPosts();
  const wash = d.direction === 'wash';
  $('tireGrid').hidden = wash;
  $('washGraph').hidden = !wash;
  if (wash) drawGraph($('washGraph'), d.graph, {lane: 'wash', onCard: washCard,
    onEmpty: (post, minutes) => bookingForm({date: d.day, time: hhmm(minutes)})});
  else drawGrid(scroll);
}

const hhmm = (m) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
const fmtDay = (iso) => iso.split('-').reverse().join('.');

function drawPosts() {
  const d = bk.data;
  if (d.direction === 'wash') {
    $('postsState').textContent = `Мойка: постов под запись — ${d.wash_posts}.`;
    $('postsRow').hidden = true;
    $('postsHint').textContent = 'Щелчок по свободному месту графика — запись на это время. Какие посты принимают запись — «Настройки» → «Мойка» → «Посты и запись».';
    $('postsHint').className = 'bk-hint';
    return;
  }
  $('postsRow').hidden = false;
  $('postsWord').textContent = d.hourly ? 'Машин в час:' : 'Сделать постов:';
  const counts = [];
  for (let n = d.min_posts; n <= d.max_posts; n++) counts.push(n);
  $('postCount').replaceChildren(...counts.map((n) => h('button', {type: 'button', 'aria-pressed': String(n === bk.chosenPosts),
    onclick: () => { bk.chosenPosts = n; bk.applied = null; drawPosts(); }}, String(n))));
  for (const b of $('scope').querySelectorAll('button')) b.setAttribute('aria-pressed', String(Number(b.dataset.days) === bk.scope));
  $('customBox').hidden = bk.scope !== 0;
  // Без постов (запись «N машин в час») — про машины, а не про посты
  const amount = (n) => (d.hourly ? `${n} ${cars(n)} в час` : `${n} ${plural(n)}`);
  $('postsState').textContent = d.hourly ? `Сейчас на ${fmtDay(d.day)} записываем ${amount(d.posts)}`
    : `Сейчас на ${fmtDay(d.day)} открыто ${amount(d.posts)} для записи`;
  // «Применить» выделена, только когда есть что применять
  $('applyBtn').classList.toggle('accent', bk.chosenPosts !== d.posts || bk.scope !== 1);
  const hint = $('postsHint');
  if (bk.applied) { hint.textContent = bk.applied; hint.className = 'bk-hint ok'; return; }
  const days = scopeDays();
  const target = days === 1 ? `день ${fmtDay(d.day)}` : `${days} дн. — с ${fmtDay(d.day)} по ${fmtDay(addDays(d.day, days - 1))}`;
  hint.textContent = `Нажмите «Применить» — и на ${target} будет ${amount(bk.chosenPosts)}. Пока не нажали, ничего не изменилось.`;
  hint.className = 'bk-hint' + (bk.chosenPosts !== d.posts ? ' warn' : '');
}

function cars(n) {
  if (n % 100 >= 11 && n % 100 <= 14) return 'машин';
  return {1: 'машина', 2: 'машины', 3: 'машины', 4: 'машины'}[n % 10] || 'машин';
}
function plural(n) {
  if (n % 100 >= 11 && n % 100 <= 14) return 'постов';
  return {1: 'пост', 2: 'поста', 3: 'поста', 4: 'поста'}[n % 10] || 'постов';
}
function scopeDays() {
  if (bk.scope) return bk.scope;
  return Math.max(1, Math.min(90, Number($('customDays').value) || 1));
}
$('scope').addEventListener('click', (e) => {
  if (e.target.dataset.days === undefined) return;
  bk.scope = Number(e.target.dataset.days);
  bk.applied = null;
  drawPosts();
  if (!bk.scope) $('customDays').focus();
});
$('customDays').addEventListener('input', () => { bk.applied = null; drawPosts(); });
$('applyBtn').addEventListener('click', async () => {
  const chosen = bk.chosenPosts;
  const data = await act(() => api('POST', '/api/booking/posts', {direction: bk.mode, day: bk.day, days: scopeDays(), posts: chosen}));
  if (!data) return;
  await loadDay();
  bk.chosenPosts = chosen;
  bk.applied = data.message;
  drawPosts();
});

function drawGrid(scroll) {
  const d = bk.data;
  const cols = d.columns.length;
  const head = $('gridHead');
  head.style.gridTemplateColumns = `repeat(${cols}, minmax(0,1fr))`;
  head.replaceChildren(...d.columns.map((t, i) => h('span', {class: i >= d.posts ? 'over' : null}, t)));
  const body = $('gridBody');
  const parts = [];
  for (let hr = 0; hr < 24; hr++) parts.push(h('span', {class: 'hr', style: `top:calc(${hr} * var(--hour))`}, `${String(hr).padStart(2, '0')}:00`));
  for (let c = 1; c < cols; c++) parts.push(h('i', {class: 'col', style: `left:${(c / cols * 100).toFixed(3)}%`}));
  if (d.now !== null) parts.push(h('i', {class: 'now', style: `top:calc(${d.now} / 60 * var(--hour))`}));
  for (const card of d.cards) {
    const col = Math.min(card.column, cols - 1);
    parts.push(h('button', {type: 'button', class: 'bk-card ' + card.status,
      title: [card.plate, card.phone, card.begin, `${card.minutes} мин`, card.info, card.status_title].filter(Boolean).join(' · '),
      style: `top:calc(${card.top} / 60 * var(--hour) + 2px);height:calc(max(${card.minutes} / 60 * var(--hour), 26px) - 4px);` +
             `left:calc(${(col / cols * 100).toFixed(3)}% + 4px);width:calc(${(100 / cols).toFixed(3)}% - 8px)`,
      onclick: (e) => { e.stopPropagation(); details(card.key); }},
    h('b', {class: 'c-plate'}, card.plate), h('span', {class: 'c-phone'}, card.phone || '—'),
    h('span', {class: 'c-info'}, [card.begin, card.info].filter(Boolean).join(' · '))));
  }
  body.replaceChildren(...parts);
  // Шапка ровно над колонками: место под полосу прокрутки
  const sc = $('gridScroll');
  head.style.setProperty('--sbw', `${sc.offsetWidth - sc.clientWidth}px`);
  if (scroll) {
    // Открыли день — с первой записи или за час до «сейчас», ровно с часа
    const hour = body.offsetHeight / 24;
    const first = d.cards.length ? Math.min(...d.cards.map((c) => c.top)) : 8 * 60;
    const at = d.now !== null ? Math.min(first, d.now - 60) : first;
    sc.scrollTop = Math.max(0, Math.floor(at / 60)) * hour;
  }
}
$('gridBody').addEventListener('dblclick', (e) => {
  if (e.target !== $('gridBody')) return;
  const box = $('gridBody').getBoundingClientRect();
  // Шиномонтаж записывает строго по часу (решение владельца 02.12.2026): щёлкнули в 15:20 — запись на 15:00
  const minutes = Math.floor((e.clientY - box.top) / box.height * 24) * 60;
  bookingForm({date: bk.day, time: hhmm(Math.max(0, Math.min(23 * 60, minutes)))});
});

function washCard(card) {
  if (card.order_id) return goOrder(card.order_id);
  if (card.booking_key) return details(card.booking_key);
}

function goOrder(id) { location.href = `/orders#token=${encodeURIComponent(TOKEN)}&order=${id}`; }

$('prevDay').addEventListener('click', () => loadDay(addDays(bk.day, -1)));
$('nextDay').addEventListener('click', () => loadDay(addDays(bk.day, 1)));
$('todayBtn').addEventListener('click', () => loadDay(null));
$('day').addEventListener('change', (e) => { if (e.target.value) loadDay(e.target.value); });
$('bookBtn').addEventListener('click', () => {
  const now = new Date();
  const today = iso(now);
  let time = '09:00';
  if (bk.day === today) {
    const step = bk.mode === 'wash' ? 15 : 60;
    const m = Math.ceil((now.getHours() * 60 + now.getMinutes()) / step) * step;
    time = hhmm(Math.min(m, 24 * 60 - step));
  }
  bookingForm({date: bk.day || today, time});
});

// --- Запись клиента: форма -------------------------------------------------------
function timeOptions(selected, step) {
  const list = [];
  for (let m = 0; m < 24 * 60; m += step || 15) list.push(hhmm(m));
  if (selected && !list.includes(selected)) list.push(selected);
  return list.sort().map((t) => h('option', {value: t, selected: t === selected}, t));
}

function choiceRow(cls, items, value, onPick) {
  const box = h('div', {class: cls});
  const draw = (current) => box.replaceChildren(...items.map(([key, title]) => h('button', {type: 'button',
    class: 'btn' + (key === current ? ' pick' : ''), 'aria-pressed': String(key === current),
    onclick: () => { draw(key); onPick(key); }}, title)));
  draw(value);
  box.set = draw;
  return box;
}

// form: {date, time, plate, name, phone, wheels, wash_class}; key — правка записи
function bookingForm(form, key, direction) {
  direction = direction || bk.mode;
  const wash = direction === 'wash';
  const f = Object.assign({wheels: 'unknown', wash_class: null}, form);
  const date = h('input', {class: 'field', type: 'date', value: f.date, 'aria-label': 'День'});
  const time = h('select', {class: 'field', 'aria-label': 'Время'}, timeOptions(f.time, wash ? 15 : 60));
  const plate = h('input', {class: 'field', value: f.plate || '', maxlength: 15, placeholder: 'А123ВВ77', 'aria-label': 'Номер автомобиля',
    style: 'text-transform:uppercase;font-weight:700'});
  const found = h('span', {class: 'hint'});
  const name = h('input', {class: 'field', value: f.name || '', 'aria-label': 'Имя клиента'});
  const phone = h('input', {class: 'field', value: f.phone || '', inputmode: 'tel', 'aria-label': 'Телефон'});
  const minutes = h('span', {class: 'hint'});
  const showMinutes = async () => {
    const res = await act(() => api('GET', `/api/booking/duration?direction=${direction}&wheels=${f.wheels}`));
    if (res) minutes.textContent = `Заложим ${res.minutes} мин`;
  };
  const wheels = choiceRow('wheels', WHEELS, f.wheels, (k) => { f.wheels = k; showMinutes(); });
  const classes = choiceRow('classes', WASH_CLASSES, f.wash_class, (k) => { f.wash_class = k; });
  const lookup = async () => {
    if (!plate.value.trim()) { found.textContent = ''; return; }
    const res = await act(() => api('GET', `/api/booking/lookup?direction=${direction}&plate=${encodeURIComponent(plate.value)}`));
    if (!res) return;
    plate.value = res.plate;
    found.textContent = res.text;
    found.className = 'hint' + (res.name !== undefined ? ' ok' : '');
    if (res.name && !name.value.trim()) name.value = res.name;
    if (res.phone && !phone.value.trim()) phone.value = res.phone;
    if (res.wheels && !wash) { f.wheels = res.wheels; wheels.set(res.wheels); showMinutes(); }
    if (res.wash_class && wash && !f.wash_class) { f.wash_class = res.wash_class; classes.set(res.wash_class); }
  };
  plate.addEventListener('change', lookup);
  const save = h('button', {type: 'submit', class: 'btn accent lg'}, key ? 'Сохранить' : 'Записать');
  const formEl = h('form', {class: 'form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    save.disabled = true;
    const body = {direction, date: date.value, time: time.value, plate: plate.value, name: name.value,
      phone: phone.value, wheels: f.wheels, wash_class: f.wash_class};
    const res = await act(() => api(key ? 'PATCH' : 'POST', key ? `/api/booking/${key}` : '/api/booking', body));
    save.disabled = false;
    if (!res) { loadDay(); return; }   // время заняли — лента позади уже свежая
    closeModal();
    toast(res.message);
    loadDay(res.day);
  }},
  h('label', {}, 'Когда'), h('div', {class: 'row'}, date, time),
  h('label', {}, 'Номер'), plate, found,
  h('label', {}, 'Имя'), name,
  h('label', {}, 'Телефон'), phone,
  wash ? h('label', {}, 'Класс') : h('label', {}, 'Колёса'), wash ? classes : wheels,
  wash ? null : minutes,
  h('div', {class: 'acts2 full', style: 'margin-top:6px'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'), save));
  openModal(key ? 'Изменить запись' : (wash ? 'Запись на мойку' : 'Запись клиента'), formEl);
  if (!key) plate.focus();
  if (!wash) showMinutes();
  if (f.plate && !key) lookup();
}

// --- Подробности записи ----------------------------------------------------------
async function details(key) {
  const d = await act(() => api('GET', `/api/booking/${key}?direction=${bk.mode}`));
  if (!d) return;
  const kv = h('dl', {class: 'kv'}, d.rows.map(([k, v]) => [h('dt', {}, k), h('dd', {}, v)]));
  const acts = d.scheduled ? h('div', {class: 'acts2', style: 'margin-top:8px'},
    h('button', {type: 'button', class: 'btn lg ok full', onclick: () => arrived(d)}, 'Приехал'),
    h('button', {type: 'button', class: 'btn lg', onclick: () => bookingForm(d.form, d.key, d.direction)}, 'Изменить'),
    h('button', {type: 'button', class: 'btn lg', onclick: () => statusAction(d, 'noshow', 'Не приехал', 'Отметить, что клиент не приехал?')}, 'Не приехал'),
    h('button', {type: 'button', class: 'btn lg danger full', onclick: () => statusAction(d, 'cancel', 'Отмена записи', 'Отменить эту запись?')}, 'Отменить запись')) : null;
  openModal(d.plate, [kv, acts]);
}

async function statusAction(d, action, title, question) {
  if (!await confirmModal(title, question, title === 'Отмена записи' ? 'Отменить' : 'Да, не приехал', action === 'cancel')) return;
  const res = await act(() => api('POST', `/api/booking/${d.key}/${action}`, {direction: d.direction}));
  if (res) { toast(res.message); loadDay(); }
}

async function arrived(d) {
  const res = await act(() => api('POST', `/api/booking/${d.key}/arrived`, {direction: d.direction}));
  if (!res) return;
  closeModal();
  loadDay();
  if (res.order_id) { toast(res.message); setTimeout(() => goOrder(res.order_id), 600); return; }
  if (!res.ask_order) { toast(res.message); return; }
  // Приёмщику дальше нужен наряд, а не список записей
  if (!await confirmModal('Создать наряд', `Отмечено. Создать наряд на ${res.plate}?`, 'Создать наряд')) return;
  if (res.has_diameter) {
    const o = await act(() => api('POST', `/api/booking/${d.key}/order`, {direction: d.direction}));
    if (o) goOrder(o.order_id);
    return;
  }
  pickDiameter(async (diameter) => {
    const o = await act(() => api('POST', '/api/order', {plate: res.plate, direction: 'tire', diameter}));
    if (o) goOrder(o.id);
  });
}

function pickDiameter(onPick) {
  const list = ['R13', 'R14', 'R15', 'R16', 'R17', 'R18', 'R19', 'R20', 'R21', 'R22'];
  openModal('Диаметр колёс', h('div', {style: 'display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px'},
    list.map((r) => h('button', {type: 'button', class: 'btn', onclick: () => { closeModal(); onPick(r); }}, r))));
}

// --- Живая очередь ---------------------------------------------------------------
async function loadQueue() {
  const q = await act(() => api('GET', '/api/queue'));
  if (!q) return;
  bk.queue = q;
  drawQueue();
}

function drawQueue() {
  const q = bk.queue;
  const on = q.enabled;
  $('queueOff').hidden = on;
  for (const id of ['queuePosts', 'qAdd', 'qCall', 'qOpen', 'qMissed', 'qLeave', 'qrPrint', 'qrReissue']) $(id).hidden = !on;
  $('queueRows').closest('.bk-qtable').hidden = !on;
  if (!on) { $('queueState').textContent = ''; return; }
  $('queueState').textContent = q.state;
  $('queuePosts').replaceChildren(...q.posts.map((p) => h('div', {class: 'bk-qpost'},
    h('b', {}, `Пост ${p.post}`), h('span', {class: 'tone-' + p.tone}, p.line),
    p.call ? h('button', {type: 'button', class: 'btn accent', onclick: () => queueCall(p.call.kind, p.call.id, p.call.post)}, 'Позвать') : null)));
  if (bk.selected && !q.rows.some((r) => r.kind + r.id === bk.selected)) bk.selected = null;
  $('queueRows').replaceChildren(...q.rows.map((r) => h('tr', {class: (r.called ? 'called ' : '') + (r.kind === 'b' ? 'booking' : ''),
    'aria-selected': String(bk.selected === r.kind + r.id),
    onclick: () => { bk.selected = r.kind + r.id; drawQueue(); }, ondblclick: () => { bk.selected = r.kind + r.id; queueOpen(); }},
  h('td', {}, r.number), h('td', {}, h('b', {}, r.plate)), h('td', {}, r.phone), h('td', {}, r.r), h('td', {}, r.wheels),
  h('td', {class: 'num'}, r.wait), h('td', {class: 'num'}, r.eta), h('td', {}, r.src), h('td', {}, r.state))));
  $('queueEmpty').hidden = q.rows.length > 0;
}

function selectedRow() {
  const row = bk.queue && bk.queue.rows.find((r) => r.kind + r.id === bk.selected);
  if (!row) toast('Выберите машину в списке', true);
  return row;
}

async function queueCall(kind, id, post) {
  const res = await act(() => api('POST', '/api/queue/call', {kind, id, post}));
  if (res) { toast(res.message, res.warn); loadQueue(); }
}

async function queueOpen() {
  const row = selectedRow();
  if (!row) return;
  const res = await act(() => api('POST', '/api/queue/open', {kind: row.kind, id: row.id}));
  if (res) goOrder(res.order_id);
}

$('qCall').addEventListener('click', () => {
  const row = selectedRow();
  if (!row) return;
  if (!bk.queue.free.length) { toast('Свободных постов нет', true); return; }
  openModal('На какой пост', h('div', {class: 'row'}, bk.queue.free.map((p) => h('button', {type: 'button', class: 'btn accent lg',
    onclick: () => { closeModal(); queueCall(row.kind, row.id, p); }}, `Пост ${p}`))));
});
$('qOpen').addEventListener('click', queueOpen);
$('qMissed').addEventListener('click', async () => {
  const row = selectedRow();
  if (!row || row.kind === 'b') return;
  if (!await confirmModal('Не подъехал', 'Отправить в конец очереди? Второй пропуск — место закроется.', 'В конец очереди')) return;
  const res = await act(() => api('POST', `/api/queue/${row.id}/missed`, {}));
  if (res) { toast(res.message); loadQueue(); }
});
$('qLeave').addEventListener('click', async () => {
  const row = selectedRow();
  if (!row || row.kind === 'b') return;
  if (!await confirmModal('Ушёл', 'Убрать машину из очереди?', 'Убрать', true)) return;
  const res = await act(() => api('POST', `/api/queue/${row.id}/leave`, {}));
  if (res) { toast(res.message); loadQueue(); }
});
$('qAdd').addEventListener('click', async () => {
  const list = await act(() => api('GET', '/api/queue/diameters'));
  if (!list) return;
  const plate = h('input', {class: 'field', maxlength: 15, 'aria-label': 'Номер машины', style: 'text-transform:uppercase;font-weight:700'});
  const phone = h('input', {class: 'field', inputmode: 'tel', 'aria-label': 'Телефон'});
  const diameter = h('select', {class: 'field', 'aria-label': 'Диаметр'}, h('option', {value: ''}, '—'),
    list.diameters.map((r) => h('option', {value: r}, r)));
  let wheels = '';
  const wheelsRow = choiceRow('wheels', [['assembled', 'В сборе'], ['tires', 'Только шины']], '', (k) => { wheels = k; });
  wheelsRow.style.gridTemplateColumns = 'repeat(2,minmax(0,1fr))';
  openModal('Добавить в очередь', h('form', {class: 'form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => api('POST', '/api/queue/add', {plate: plate.value, phone: phone.value, diameter: diameter.value, wheels}));
    if (res) { closeModal(); toast(res.message); loadQueue(); }
  }}, h('label', {}, 'Номер'), plate, h('label', {}, 'Телефон'), phone, h('label', {}, 'Диаметр'), diameter,
  h('label', {}, 'Колёса'), wheelsRow,
  h('div', {class: 'acts2 full', style: 'margin-top:6px'},
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
    h('button', {type: 'submit', class: 'btn accent lg'}, 'В очередь'))));
  plate.focus();
});
$('qrPrint').addEventListener('click', async () => {
  const res = await act(() => api('POST', '/api/queue/qr', {}));
  if (res) toast(res.message);
});
$('qrReissue').addEventListener('click', async () => {
  if (!await confirmModal('Перевыпустить QR', 'Старая табличка перестанет ставить в очередь — её нужно будет заменить новой. ' +
    'Те, кто уже стоит, останутся на своих местах. Перевыпустить и напечатать?', 'Перевыпустить')) return;
  const res = await act(() => api('POST', '/api/queue/qr', {reissue: true}));
  if (res) toast(res.message);
});
$('queueReload').addEventListener('click', loadQueue);

// --- Запуск ----------------------------------------------------------------------
(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  const board = await act(() => api('GET', '/api/board'));
  if (board) {
    bk.enabled = board.enabled.length ? board.enabled : ['tire'];
    if (!bk.enabled.includes(bk.mode)) bk.mode = bk.enabled[0];
  }
  drawHeader();
  await loadDay();
  showPage(bk.page);
  // Записи живут и на сервере: клиент из приложения может занять окно в
  // любую секунду — лента обновляется сама, пока на неё смотрят
  setInterval(() => {
    if (!$('modal').hidden || document.hidden) return;
    if (bk.page === 'queue') loadQueue(); else loadDay();
  }, 20000);
})();
window.addEventListener('resize', () => { clearTimeout(bk.resize); bk.resize = setTimeout(() => { drawNav('Запись', bk.mode); if (bk.data) drawDay(false); }, 150); });
