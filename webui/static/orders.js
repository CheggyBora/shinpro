// Экран «Наряды», новый вид: вкладки нарядов сверху, услуги слева, наряд
// справа. Посты — графиком с часами в отдельном окне («График постов»).
// Всё, что было в старом экране (ui/orders_tab.py, ui/order_screen/*),
// есть и здесь: создание с клиентом, наряд по фото, задачи, обложка,
// меню «Ещё», колёса, кто делал, магазин, партнёры, оплата с отзывом.
'use strict';

const TITLES = DIRECTION_TITLES;
const DIAMETERS = ['R13', 'R14', 'R15', 'R16', 'R17', 'R18', 'R19', 'R20', 'R21', 'R22', 'R23', 'R24'];
const state = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire', tabs: [], total: 0,
  orderId: Number(PARAMS.get('order')) || Number(localGet('order')) || null, order: null,
  collapsed: {}, autosave: {key: null, timer: null}};
const enc = encodeURIComponent;
const go = (path, extra) => { location.href = `/${path}#token=${enc(TOKEN)}` + (extra ? '&' + extra : ''); };

// --- Окна ---------------------------------------------
function win(title, body, size) {
  const box = $('modal').querySelector('.modal');
  box.classList.toggle('o-mid', size === 'mid');
  box.classList.toggle('o-wide', size === 'wide');
  box.classList.toggle('o-cards', size === 'cards');
  openModal(title, body);
}
const ask = confirmModal;
// Другой раздел — окном поверх наряда: закрыли — наряд на месте, уже свежий
function over(path, params) {
  framePopup('/' + path, `${params}&mode=${state.mode}`, () => { loadTop(); if (state.orderId) openOrder(state.orderId); });
}

// QR квадратиками на белом — камера читает и в ночной теме
function qrBox(matrix, px) {
  const n = matrix.length;
  const cell = Math.max(2, Math.floor(px / n));
  const canvas = h('canvas', {width: n * cell, height: n * cell, 'aria-label': 'QR-код', role: 'img'});
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, n * cell, n * cell);
  ctx.fillStyle = '#000000';
  matrix.forEach((row, y) => { for (let x = 0; x < row.length; x++) if (row[x] === '1') ctx.fillRect(x * cell, y * cell, cell, cell); });
  return h('div', {class: 'qr-box'}, canvas);
}

// --- Шапка: направление и разделы ---------------------------------------
function drawHeader() {
  drawMode(state.enabled, state.mode, (d) => { state.mode = d; drawHeader(); loadTop(); loadTabs(); });
  drawNav('Наряды', state.mode);
}

// --- Верх: QR, «График постов», лента задач на сегодня ---------------------
async function loadTop() {
  const data = await act(() => api('GET', `/api/orders/top?mode=${state.mode}`));
  if (!data) return;
  // Быстрые кнопки для открытого наряда — раз за обновление ленты
  const hadQuick = (state.quick || []).map((x) => x.id).join();
  const q = await api('GET', `/api/quick?mode=${state.mode}`).catch(() => null);
  if (q) state.quick = q.buttons;
  // Кнопки появились или поменялись в настройках — шапку открытого наряда перерисуем
  if (q && hadQuick !== state.quick.map((x) => x.id).join() && state.order && $('modal').hidden && !typing()) showOrder(state.order);
  $('qrBtn').hidden = !data.qr;
  $('timelineBtn').hidden = !data.board;
  const chips = data.tasks.map((t) => h('button', {type: 'button', class: 'task-chip ' + t.state, style: `--c:${t.color}`,
    title: t.text, onclick: () => (t.partner ? over('cash', `open=card-${t.id}`) : over('calendar', `open=task-${t.id}`))}, t.text));
  state.top = data;
  fitStrip(chips, data.more);
}
// Не влезает — хвост лентой «+N» (в календарь): обрезанных подписей нет
function fitStrip(chips, more) {
  const strip = $('strip');
  const data = state.top;
  if (!data) return;
  const all = chips || state.stripChips || [];
  state.stripChips = all;
  let shown = all.length;
  const draw = () => {
    const rest = (more || 0) + all.length - shown;
    strip.replaceChildren(h('span', {class: 'muted small'}, all.length ? 'Сегодня:' : 'Сегодня задач нет'), ...all.slice(0, shown),
      ...(rest ? [h('button', {type: 'button', class: 'task-more', title: 'Все задачи — в календаре', onclick: () => go('calendar')}, `+${rest}`)] : []));
  };
  draw();
  while (shown > 0 && strip.scrollWidth > strip.clientWidth + 1) { shown -= 1; draw(); }
  state.stripMore = more;
}

// --- Вкладки нарядов -------------------------------------------------------
// keep — наряд, открытый явно (с графика): остаётся, даже если оплачен
async function loadTabs(keep) {
  const data = await act(() => api('GET', '/api/orders'));
  if (!data) return;
  // Как в старом экране: вкладки своего направления
  state.total = data.orders.filter((o) => !o.sale).length;
  state.tabs = data.orders.filter((o) => !o.directions.length || o.directions.includes(state.mode));
  const kept = keep && state.orderId === keep;
  if (!kept && !state.tabs.some((o) => o.id === state.orderId)) state.orderId = state.tabs.length ? state.tabs[0].id : null;
  drawTabs();
  state.order = null;
  // Наряд по ссылке не открылся (удалён, чужой номер) — первый из вкладок
  if (state.orderId && !await openOrder(state.orderId) && state.tabs.length && state.orderId !== state.tabs[0].id) {
    state.orderId = state.tabs[0].id;
    drawTabs();
    await openOrder(state.orderId);
  }
  if (!state.orderId || !state.order) showEmpty();
}

// Вкладки — строкой, все машины сразу — «Все наряды» (решение владельца 03.12.2026)
function drawTabs() {
  $('allBtn').textContent = `Все наряды · ${state.total}`;
  $('allBtn').hidden = !state.total;
  $('tabs').replaceChildren(...(state.tabs.length ? [] : [h('span', {class: 'count'}, 'Открытых нет')]),
    ...state.tabs.map((o) => h('button', {type: 'button', class: 'tab', role: 'tab',
      'aria-selected': String(o.id === state.orderId), onclick: () => openOrder(o.id)},
      o.thumb ? h('img', {src: o.thumb, alt: '', class: 'tab-img'}) : null, o.plate)));
  const on = $('tabs').querySelector('[aria-selected="true"]');
  if (on) on.scrollIntoView({block: 'nearest', inline: 'nearest'});
}

async function allOrders() {
  const data = await act(() => api('GET', '/api/orders/cards'));
  if (!data) return;
  const groups = [['all', 'Все', () => true], ['work', 'В работе', (c) => c.kind !== 'pay'], ['pay', 'К оплате', (c) => c.kind === 'pay']];
  let group = 'all';
  const grid = h('div', {class: 'ord-cards'});
  const seg = h('div', {class: 'seg', role: 'group', 'aria-label': 'Какие наряды'});
  const draw = () => {
    seg.replaceChildren(...groups.map(([k, t, fit]) => h('button', {type: 'button', 'aria-pressed': String(k === group),
      onclick: () => { group = k; draw(); }}, `${t} · ${data.cards.filter(fit).length}`)));
    const rows = data.cards.filter(groups.find((g) => g[0] === group)[2]);
    grid.replaceChildren(...(rows.length ? rows.map((c) => h('button', {type: 'button', class: 'ord-card' + (c.id === state.orderId ? ' on' : ''),
      onclick: () => { closeModal(); openOrder(c.id); }},
      c.photo ? h('img', {src: c.photo, alt: ''}) : h('span', {class: 'no-photo'}, 'нет фото'),
      h('span', {class: 'body'}, h('b', {}, c.plate), h('small', {class: 'is-' + c.kind}, c.text),
        h('small', {class: 'who'}, h('span', {}, c.client || 'Без клиента'), h('b', {}, money(c.total))))))
      : [h('p', {class: 'muted'}, 'Таких нарядов нет')]));
  };
  draw();
  win('Все наряды', [seg, grid], 'cards');
}
$('allBtn').addEventListener('click', allOrders);

function showEmpty() {
  state.order = null;
  clearAutosave();
  if (state.svcKey !== `${state.mode}:`) loadServices();
  $('orderBody').hidden = true;
  $('orderEmpty').hidden = false;
}

// --- Кнопки услуг ------------------------------------------------------------
let svcTimer = null;
async function loadServices() {
  // Цены на кнопках — для открытого наряда (диаметр, класс машины)
  state.svcKey = `${state.mode}:${state.orderId || ''}`;
  const q = $('svcSearch').value;
  const order = state.orderId ? `&order=${state.orderId}` : '';
  const key = state.svcKey;
  const data = await act(() => api('GET', `/api/services?direction=${state.mode}${order}&q=${enc(q)}`));
  if (!data || key !== state.svcKey) return;   // пока ждали — открыли другой наряд
  $('svcGrid').replaceChildren(...(data.services.length ? data.services.map((s) => h('button', {type: 'button',
    class: s.package ? 'svc pkg' : 'svc', title: s.package ? 'Комплекс: ' + s.parts : null,
    onclick: () => (s.package ? addPackage(s) : addService(s))},
    h('b', {}, s.name),
    h('small', {}, [s.package ? 'комплекс' : null, s.price !== null ? money(s.price) : null, s.minutes ? `${s.minutes} мин` : null, s.goods ? 'товар' : null]
      .filter(Boolean).join(' · ') || ' '))) : [h('p', {class: 'muted'}, 'Ничего не нашлось')]));
  // Сколько кнопок в ряду — такая же сетка откроется в настройках
  const cols = getComputedStyle($('svcGrid')).gridTemplateColumns.split(' ').filter((c) => /^[\d.]+px$/.test(c)).length;
  if (cols) { try { localStorage.setItem('svcCols', cols); } catch (e) { /* без неё — по ширине окна */ } }
}
$('svcSearch').addEventListener('input', () => { clearTimeout(svcTimer); svcTimer = setTimeout(loadServices, 200); });

async function addService(s, direction) {
  const o = state.order;
  if (!o) { toast('Сначала откройте или создайте наряд', true); return null; }
  if (o.paid) { toast('Наряд уже оплачен', true); return null; }
  const d = direction || state.mode;
  if (!o.directions.includes(d)) {
    toast(`В наряде нет «${TITLES[d]}» — добавьте кнопкой «+ ${TITLES[d]}»`, true);
    return null;
  }
  // Хранение — это приём комплекта: размер, акт, срок; цена вернётся строкой в наряд
  if (s.storage) { go('storage', `order=${o.id}`); return null; }
  // Ремонт и правка: сначала — на каком колесе («Пропустить» — без колеса)
  let wheels;
  if (s.wheels) {
    const already = o.items.filter((i) => i.service_name === s.name).map((i) => i.wheels).filter(Boolean).join(',');
    wheels = await pickWheels(o, s.name, [], already);
    if (wheels === null) return null;
  }
  return refreshAfter(api('POST', `/api/order/${o.id}/items`, {service_id: s.id, wheels}));
}

// Комплекс (16.12.2026): одна кнопка — несколько строк, в порядке и количестве комплекса
async function addPackage(s, direction) {
  const o = state.order;
  if (!o) { toast('Сначала откройте или создайте наряд', true); return null; }
  if (o.paid) { toast('Наряд уже оплачен', true); return null; }
  const d = direction || state.mode;
  if (!o.directions.includes(d)) {
    toast(`В наряде нет «${TITLES[d]}» — добавьте кнопкой «+ ${TITLES[d]}»`, true);
    return null;
  }
  const data = await act(() => api('POST', `/api/order/${o.id}/package`, {package_id: s.package}));
  if (data && data.id) {
    showOrder(data);
    toast(data.package_message, data.package_skipped.length > 0);
  }
  return data;
}

// --- Схема колёс (как ui/wheel_picker.py) -----------------------------------------
const WHEEL_NAMES = {'ПЛ': 'переднее левое', 'ПП': 'переднее правое', 'ЗЛ': 'заднее левое', 'ЗП': 'заднее правое',
  'ЗЛн': 'заднее левое наружное', 'ЗЛв': 'заднее левое внутреннее', 'ЗПв': 'заднее правое внутреннее',
  'ЗПн': 'заднее правое наружное', 'Зап': 'запаска'};
function wheelLayout(truck) {
  // [код, x, y] в рамке 300×(360|400): перед машины — сверху
  return truck ? {h: 400, body: [100, 30, 100, 340], wheels: [['ПЛ', 62, 70], ['ПП', 204, 70],
    ['ЗЛн', 24, 270], ['ЗЛв', 62, 270], ['ЗПв', 204, 270], ['ЗПн', 242, 270]]}
    : {h: 360, body: [96, 30, 108, 300], wheels: [['ПЛ', 58, 70], ['ПП', 208, 70], ['ЗЛ', 58, 230], ['ЗП', 208, 230]]};
}
function pickWheels(o, name, initial, already) {
  return new Promise((resolve) => {
    let done = false;
    const picked = [...(initial || [])];
    const finish = (value) => { if (!done) { done = true; closeModal(); resolve(value); } };
    const lay = wheelLayout(o.truck);
    const order = [...lay.wheels.map((w) => w[0]), 'Зап'];
    const car = h('div', {class: 'car', style: `height:${lay.h}px`},
      h('span', {class: 'car-end front'}, '▲ ПЕРЕД'), h('span', {class: 'car-end back'}, 'ЗАД'),
      h('div', {class: 'car-body', style: `left:${lay.body[0]}px;top:${lay.body[1]}px;width:${lay.body[2]}px;height:${lay.body[3]}px`}));
    const buttons = {};
    for (const [code, x, y] of lay.wheels) {
      buttons[code] = h('button', {type: 'button', class: 'wheel', style: `left:${x}px;top:${y}px`,
        'aria-label': WHEEL_NAMES[code], title: WHEEL_NAMES[code], onclick: () => toggle(code)}, code);
      car.append(buttons[code]);
    }
    buttons['Зап'] = h('button', {type: 'button', class: 'opt spare', onclick: () => toggle('Зап')}, 'Запаска');
    const summary = h('p', {class: 'muted', style: 'margin:0'});
    const ok = h('button', {type: 'button', class: 'btn lg accent', onclick: () => {
      if (picked.length) finish(order.filter((c) => picked.includes(c)).concat(picked.filter((c) => !order.includes(c))));
    }}, 'Готово');
    function toggle(code) {
      const i = picked.indexOf(code);
      if (i >= 0) picked.splice(i, 1); else picked.push(code);
      redraw();
    }
    function redraw() {
      for (const [code, b] of Object.entries(buttons)) b.classList.toggle('on', picked.includes(code));
      const list = order.filter((c) => picked.includes(c));
      summary.textContent = list.length ? `Отмечено: ${list.length} — ${list.map((c) => WHEEL_NAMES[c] || c).join(', ')}` : 'Колесо не отмечено';
      ok.disabled = !list.length;
    }
    redraw();
    win('Какое колесо', [h('p', {class: 'muted', style: 'margin:0'}, `${name} · нажмите на колёса, на которых делали работу`),
      car, buttons['Зап'], already ? h('p', {class: 'muted small', style: 'margin:0'}, 'Уже в наряде: ' + already) : null, summary,
      h('div', {class: 'acts3'},
        h('button', {type: 'button', class: 'btn lg', onclick: () => finish(null)}, 'Отмена'),
        h('button', {type: 'button', class: 'btn lg', title: 'Не знают, на каком колесе, — услуга всё равно в наряде',
          onclick: () => finish([])}, 'Пропустить'), ok)]);
    onGone(() => { if (!done) { done = true; resolve(null); } });
  });
}
async function editWheels(o, line) {
  const wheels = await pickWheels(o, line.service_name, line.wheels ? line.wheels.split(',') : [], '');
  if (wheels !== null) refreshAfter(api('PATCH', `/api/order/${o.id}/items/${line.id}`, {wheels}));
}

// --- Наряд ---------------------------------------------------------------------
async function openOrder(id) {
  const data = await act(() => api('GET', `/api/order/${id}`));
  if (!data) return false;
  state.orderId = id;
  localSet('order', String(id));
  // Открыли с графика машину другого направления — переключаемся на него
  if (data.directions.length && !data.directions.includes(state.mode)) {
    state.mode = data.directions[0];
    localSet('mode', state.mode);
    drawHeader();
    loadTop();
    await loadTabs(id);
    return true;
  }
  drawTabs();
  showOrder(data);
  return true;
}

function showOrder(o, message) {
  state.order = o;
  state.orderId = o.id;
  $('orderEmpty').hidden = true;
  const body = $('orderBody');
  body.hidden = false;
  const scroll = body.querySelector('.o-scroll');
  const top = scroll ? scroll.scrollTop : 0;
  body.replaceChildren(drawHead(o), drawScroll(o), drawFoot(o));
  const fresh = body.querySelector('.o-scroll');
  if (fresh && scroll) fresh.scrollTop = top;
  if (message) toast(message);
  if (state.svcKey !== `${state.mode}:${o.id}`) loadServices();
  planAutosave(o);
}

function drawHead(o) {
  const head = h('div', {class: 'o-head'});
  const rows = h('div', {class: 'rows'});
  head.append(h('div', {class: 'o-top'},
    // Обложка — снимок машины с телефона: видно, та ли машина на посту
    o.cover ? h('button', {type: 'button', class: 'cover', title: 'Фото машины крупно', onclick: () => coverBig(o)},
      h('img', {src: o.cover, alt: 'Фото машины'})) : null, rows));
  const row = h('div', {class: 'o-row'},
    h('h1', {}, o.plate),
    o.car_title ? h('span', {class: 'car-title'}, o.car_title) : null,
    h('span', {class: 'meta'}, `Наряд №${o.id} · ${o.stamp}`),
    // Гарантийная переделка — видно сразу, почему услуги по 0 ₽
    o.warranty ? h('span', {class: 'pill warn'}, o.warranty) : null,
    h('div', {class: 'right'},
      // Все наряды этой машины (16.12.2026) — история, сверху «← Наряд №»
      o.plate ? h('button', {type: 'button', class: 'btn', title: 'Все наряды этой машины',
        onclick: () => nav(`/clients#token=${encodeURIComponent(TOKEN)}&tab=history&car=${encodeURIComponent(o.plate)}&back_order=${o.id}&mode=${state.mode}`)},
      'Наряды машины') : null,
      o.client ? h('button', {type: 'button', class: 'btn', title: 'Карточка клиента: телефон, машины, история',
        onclick: () => framePopup('/clients', `client=${o.client.id}&mode=${state.mode}`, () => openOrder(o.id))}, 'Клиент')
        : (o.paid ? null : h('button', {type: 'button', class: 'btn', title: 'Прикрепить клиента к наряду',
          onclick: () => clientDialog(o)}, '+ Клиент')),
      moreButton(o)));
  rows.append(row);
  if (o.client) {
    const c = o.client;
    rows.append(h('div', {class: 'o-row client'},
      h('span', {class: c.discount ? 'who ok' : 'who'},
        [c.name, c.phone].filter(Boolean).join(' · ') || 'клиент без имени', c.discount ? `  (${c.discount})` : ''),
      // Группа клиента — только код, что он значит — в Настройках
      h('button', {type: 'button', class: 'chip group', title: 'Группа клиента', onclick: () => groupPopup(o)},
        c.group ? h('b', {}, c.group) : null, '⋯'),
      o.told ? h('span', {class: 'told'}, `сообщили в ${o.told}`) : null));
  }
  // Заказчик, быстрые кнопки и рекомендации — одной строкой: место — позициям
  const tools = h('div', {class: 'o-row tools'}, o.customer ? customerRow(o) : null);
  rows.append(tools);
  for (const t of o.tasks) {
    head.append(h('div', {class: 'o-task', style: `--c:${t.color}`},
      h('button', {type: 'button', class: 'link', title: 'Открыть', onclick: () =>
        (t.partner ? over('cash', `open=card-${t.id}&order=${o.id}`) : over('calendar', `open=task-${t.id}`))}, t.text),
      t.partner ? null : h('button', {type: 'button', class: 'btn sm', onclick: () => taskDone(t)}, 'Сделано')));
  }
  // Пост держит запись (02.12.2026): не успевает до записи или поста нет
  if (o.post_warning) head.append(h('p', {class: 'banner warn'}, o.post_warning));
  // Быстрые кнопки (02.12.2026): «Забрать на покраску» — номер и размер из наряда
  const quick = (state.quick || []).filter(() => !o.paid);
  if (quick.length) {
    tools.append(...quick.map((b) => h('button', {type: 'button', class: 'chip', title: `Задача в «${b.section_title}» и в Telegram`,
        onclick: async () => {
          const data = await act(() => api('GET', `/api/quick?mode=${state.mode}&order=${o.id}`));
          if (!data) return;
          const fresh = data.buttons.find((x) => x.id === b.id) || b;
          quickDialog(fresh, Object.assign({mode: state.mode, cars: data.cars}, data.prefill || {}), () => loadTop());
        }}, b.title)));
  }
  // Рекомендации — одной строкой, подсказка внутри поля; сохраняются сами
  const reco = h('input', {class: 'field reco', value: o.recommendations, maxlength: 2000,
    placeholder: 'Рекомендации для клиента…', 'aria-label': 'Рекомендации для клиента'});
  const saveReco = async () => {
    if (reco.value.trim() === (state.order && state.order.id === o.id ? state.order.recommendations : o.recommendations)) return;
    const res = await act(() => api('POST', `/api/order/${o.id}/recommendations`, {text: reco.value}));
    if (res) { if (state.order && state.order.id === o.id) state.order.recommendations = reco.value.trim(); }
    else reco.value = o.recommendations;   // смена закрыта — как было
  };
  reco.addEventListener('blur', saveReco);
  reco.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); reco.blur(); } });
  tools.append(reco);
  return head;
}

// Заказчик-юрлицо (решение владельца 29.11.2026): его депозит и скидка видны сразу
function customerRow(o) {
  const c = o.customer;
  if (!c.uid) return h('button', {type: 'button', class: 'chip', title: 'Машина юрлица: его скидка и оплата с депозита',
    onclick: () => pickCustomer(o)}, 'Заказчик: — ▾');
  return h('div', {class: 'cust'},
    c.can ? h('button', {type: 'button', class: 'chip strong', onclick: () => pickCustomer(o)}, `Заказчик: ${c.name} ▾`)
      : h('b', {}, `Заказчик: ${c.name}`),
    h('span', {class: c.balance > 0 ? '' : 'bad'}, 'депозит ', h('b', {}, c.balance_text)),
    h('button', {type: 'button', class: 'chip', title: 'Настроить скидку заказчика',
      onclick: () => customerDiscount(o)}, `скидка ${c.discount}%`),
    c.open_orders > 1 ? h('span', {class: 'muted'}, `открытых нарядов: ${c.open_orders}`) : null);
}

// Постоянная скидка заказчика: в наряд встаёт сама. Та же, что в его карточке
function customerDiscount(o) {
  const c = o.customer;
  const value = h('input', {class: 'field', inputmode: 'numeric', value: String(c.discount || ''), placeholder: '0', maxlength: 3, 'aria-label': 'Скидка, %'});
  const pin = h('input', {class: 'field', type: 'password', inputmode: 'numeric', autocomplete: 'off', 'aria-label': 'ПИН настроек'});
  win(`${c.name} — скидка`, h('form', {class: 'paybox', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => api('POST', '/api/settings/party/discount', {uid: c.uid, discount: value.value || 0, pin: pin.value}));
    if (!res) return;
    closeModal(); toast(res.message); openOrder(o.id);
  }}, h('div', {class: 'row'}, h('label', {class: 'col'}, h('span', {class: 'muted'}, 'Скидка, %'), value),
    h('label', {class: 'col'}, h('span', {class: 'muted'}, 'ПИН настроек'), pin)),
  h('span', {class: 'muted small'}, 'Сама встаёт во все наряды этого заказчика, в открытые — сразу.'),
  h('button', {type: 'submit', class: 'btn accent lg'}, 'Сохранить')), 'mid');
  value.focus();
}

async function pickCustomer(o) {
  const data = await act(() => api('GET', `/api/order/${o.id}/customers`));
  if (!data) return;
  const choose = async (uid, name) => {
    const res = await refreshAfter(api('POST', `/api/order/${o.id}/customer`, {uid, name}));
    if (!res) return;
    closeModal();
    toast(uid || name ? 'Заказчик выбран' : 'Заказчик убран');
  };
  // Только заказчики: исполнители здесь не маячат; нет в списке — добавляем по названию
  const find = h('input', {class: 'field', maxlength: 200, placeholder: 'Найти или вписать нового', 'aria-label': 'Найти или вписать нового'});
  const list = h('div', {class: 'cust-list'});
  const draw = () => {
    const text = find.value.trim().replace(/\s+/g, ' ');
    const low = text.toLowerCase();
    const fit = (r) => r.name.toLowerCase().includes(low);
    const item = (r) => h('button', {type: 'button', class: 'cust-item', 'aria-pressed': String(r.uid === data.current), onclick: () => choose(r.uid)},
      h('b', {}, r.name), h('span', {class: 'muted small'},
        [r.direction_title, r.kind, r.discount ? `скидка ${r.discount}%` : null].filter(Boolean).join(' · ')),
      r.balance_text ? h('span', {class: 'dep' + (r.balance > 0 ? '' : ' bad')}, r.balance_text) : null);
    const same = data.rows.some((r) => r.name.toLowerCase() === low);
    list.replaceChildren(...data.rows.filter(fit).map(item),
      ...(text && !same ? [h('button', {type: 'button', class: 'cust-item', onclick: () => choose(null, text)},
        h('b', {}, `+ Добавить «${text}»`), h('span', {class: 'muted small'}, 'Новый заказчик. Телефон, ИНН и скидку — потом в «Контрагентах»'))] : []),
      ...(!text && !data.rows.length ? [h('p', {class: 'muted'}, 'Заказчиков пока нет — впишите название')] : []));
  };
  find.addEventListener('input', draw);
  draw();
  win('Чья машина — заказчик', h('div', {class: 'paybox'}, find, list,
    data.current ? h('button', {type: 'button', class: 'btn lg', onclick: () => choose(null)}, 'Без заказчика') : null), 'mid');
  find.focus();
}

// «+ Своя позиция»: любое название и сумма — строка только этого наряда
function customDialog(o) {
  const name = h('input', {class: 'field', maxlength: 200, placeholder: 'Например: замена датчика давления', 'aria-label': 'Что за позиция'});
  const price = h('input', {class: 'field', inputmode: 'decimal', placeholder: '0', 'aria-label': 'Цена, ₽'});
  const qty = h('input', {class: 'field', inputmode: 'numeric', value: '1', 'aria-label': 'Количество'});
  const dirs = o.directions.length ? o.directions : ['tire'];
  let direction = dirs.includes(state.mode) ? state.mode : dirs[0];
  const seg = dirs.length > 1 ? h('div', {class: 'seg', role: 'group', 'aria-label': 'Куда'}, dirs.map((d) =>
    h('button', {type: 'button', 'aria-pressed': String(d === direction), 'data-d': d, onclick: (e) => {
      direction = d;
      for (const b of e.target.parentElement.children) b.setAttribute('aria-pressed', String(b.dataset.d === d));
    }}, TITLES[d]))) : null;
  win('Своя позиция', h('form', {class: 'paybox', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    if (!name.value.trim()) { toast('Напишите, что за позиция', true); name.focus(); return; }
    const res = await refreshAfter(api('POST', `/api/order/${o.id}/custom`,
      {name: name.value, price: price.value, quantity: qty.value, direction}));
    if (res) { closeModal(); toast('Позиция добавлена'); }
  }},
  h('span', {class: 'muted'}, 'Что за позиция'), name,
  h('div', {class: 'row'}, h('label', {class: 'col'}, h('span', {class: 'muted'}, 'Цена, ₽'), price),
    h('label', {class: 'col'}, h('span', {class: 'muted'}, 'Кол-во'), qty)),
  seg ? [h('span', {class: 'muted'}, 'В какой блок'), seg] : null,
  h('span', {class: 'muted small'}, 'Скидки наряда к ней применяются, зарплата — как за работу. В прайс она не попадает.'),
  h('button', {type: 'submit', class: 'btn accent lg'}, 'Добавить')), 'mid');
  name.focus();
}

function drawScroll(o) {
  const box = h('div', {class: 'o-scroll'});
  const multi = o.directions.length > 1;
  for (const block of o.blocks) box.append(drawBlock(o, block, multi));
  if (!o.paid) {
    const extra = [...o.can_add.map((d) => h('button', {type: 'button', class: 'btn', onclick: () => addDirection(o, d)}, '+ ' + TITLES[d])),
      o.can_shop ? h('button', {type: 'button', class: 'btn', onclick: () => shopPicker(o)}, '+ Товар из магазина') : null,
      o.sale ? null : h('button', {type: 'button', class: 'btn', title: 'Любое название и сумма — только в этот наряд',
        onclick: () => customDialog(o)}, '+ Своя позиция'),
      o.can_partner ? h('button', {type: 'button', class: 'btn', title: 'Сварка, покраска и другое у партнёра — в этот наряд',
        onclick: () => over('cash', `open=job&order=${o.id}`)}, '+ Работа у партнёра') : null].filter(Boolean);
    if (extra.length) box.append(h('div', {class: 'extra'}, extra));
  }
  return box;
}

function isCollapsed(o, b, multi) {
  const key = `${o.id}:${b.direction}`;
  if (key in state.collapsed) return state.collapsed[key];
  // Пока не нажимали: «чужое» направление свёрнуто, если в наряде оба
  return multi && ['tire', 'wash'].includes(b.direction) && b.direction !== state.mode;
}

function drawBlock(o, b, multi) {
  const lines = o.items.filter((i) => i.block === b.direction);
  const sum = lines.reduce((s, l) => s + l.total, 0);
  const collapsed = isCollapsed(o, b, multi);
  const head = h('div', {class: 'blk-h'}, h('span', {class: 'name'}, b.title.toUpperCase()),
    b.note ? h('span', {class: 'note'}, b.note) : null);
  if (b.post_chip) head.append(h('button', {type: 'button', class: 'chip', onclick: () => pickPost(o, b.direction)},
    b.post ? `Пост ${b.post} ▾` : 'Пост ▾'));
  const names = b.workers.map((w) => w.name).join(', ');
  if (b.workers_edit) head.append(h('button', {type: 'button', class: 'chip', onclick: () => pickWorkers(o, b)},
    `${b.workers_title}: ` + (names || 'выбрать') + ' ▾'));
  // Оплаченный: кому начислено — внизу наряда
  else if (['tire', 'wash'].includes(b.direction) && !o.paid)
    head.append(h('span', {class: 'note' + (names ? '' : ' bad')},
      names ? `${b.workers_title}: ${names}` : `${b.workers_title} не назначены`));
  if (b.admin) head.append(h('button', {type: 'button', class: 'chip', onclick: () => pickAdmin(o, b.direction)}, b.admin));
  // Услуги «чужого» направления — списком: кнопки слева — только выбранного
  if (b.add_list && b.direction !== state.mode) head.append(h('button', {type: 'button', class: 'chip add',
    onclick: () => pickServices(o, b.direction)}, `+ услуга ${b.direction === 'wash' ? 'мойки' : 'шиномонтажа'}`));
  head.append(h('span', {class: 'sum'}, `${lines.length} ${plural(lines.length)} · ${money(sum)}`),
    h('button', {type: 'button', class: 'icon fold', 'aria-expanded': String(!collapsed),
      'aria-label': collapsed ? 'Развернуть' : 'Свернуть', title: collapsed ? 'Развернуть' : 'Свернуть',
      onclick: () => { state.collapsed[`${o.id}:${b.direction}`] = !collapsed; showOrder(state.order); }}, collapsed ? '▾' : '▴'));
  const block = h('div', {class: 'blk ' + b.direction}, head);
  if (collapsed) return block;
  if (b.timing) block.append(drawTimer(o, b));
  block.append(drawLines(o, b, lines));
  return block;
}

function plural(n) {
  if (n % 10 === 1 && n % 100 !== 11) return 'услуга';
  if (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) return 'услуги';
  return 'услуг';
}

function drawTimer(o, b) {
  const t = b.timing;
  const acts = h('div', {class: 'acts'});
  let main, sub, cls = 'timer';
  if (t.state === 'preparing') {
    cls += ' wait';
    main = t.end && t.minutes ? `Готова ≈ ${t.end}` : 'Время не считается';
    sub = t.ahead ? `пост занят (${t.ahead}) · начнут ≈ ${t.begin}` : (t.minutes ? `займёт ${t.minutes_text}` : 'минут у услуг нет');
    sub += t.missing.length ? ' · выберите: ' + t.missing.join(', ') : ' · «Сохранить» — пойдёт отсчёт';
  } else if (t.state === 'work' || t.state === 'late') {
    if (t.late) cls += ' late';
    main = t.late ? `Опаздывает ${t.late} мин` : `Ещё ${t.left}`;
    sub = `начато ${t.begin} → до ${t.end}`;
    if (!o.paid) acts.append(h('button', {type: 'button', class: 'btn ok', onclick: () => done(o, b.direction)}, 'Готово'));
  } else {
    cls += ' done';
    main = t.done ? `Готово в ${t.done}` : 'Готово';
    sub = [t.spent, t.state === 'done' ? 'ждёт оплаты' : 'оплачено'].filter(Boolean).join(' · ');
    if (t.state === 'done' && !o.paid) acts.append(h('button', {type: 'button', class: 'btn', onclick: () => reopen(o, b.direction)}, 'Вернуть в работу'));
  }
  if (t.move_to) acts.append(h('button', {type: 'button', class: 'btn', onclick: () => moveTo(o, b.direction, t.move_to)},
    t.move_to === 'wash' ? 'На мойку →' : 'На шиномонтаж →'));
  const timer = h('div', {class: cls}, h('div', {class: 'txt'}, h('span', {class: 'main'}, main), h('span', {class: 'sub'}, sub)));
  if (t.progress !== undefined && t.progress !== null && !t.late)
    timer.append(h('div', {class: 'bar-t'}, h('i', {style: `width:${Math.round(t.progress * 100)}%`})));
  if (acts.children.length) timer.append(acts);
  return timer;
}

function drawLines(o, b, lines) {
  if (!lines.length) return h('div', {class: 'add-row muted'},
    b.direction === state.mode || !b.add_list ? 'Услуг пока нет — нажмите услугу слева' : 'Услуг пока нет — «+ услуга» в шапке блока');
  const timed = b.columns.min && lines.some((l) => l.minutes !== null);
  const who = b.columns.who;
  const open = !o.paid;
  return h('table', {class: 'lines'},
    h('thead', {}, h('tr', {}, h('th', {}, 'Услуга'), h('th', {}, 'Кол-во'), h('th', {class: 'num'}, 'Цена'),
      timed ? h('th', {class: 'num'}, 'Мин') : null, h('th', {class: 'num'}, 'Скидка'), h('th', {class: 'num'}, 'Итого'),
      who ? h('th', {}, who) : null, h('th', {}, ''))),
    h('tbody', {}, lines.map((line) => h('tr', {},
      h('td', {class: 'nm'}, line.partner && line.job_id
        ? h('button', {type: 'button', class: 'link', title: 'Карточка работы у партнёра',
          onclick: () => over('cash', `open=card-${line.job_id}&order=${o.id}`)}, line.name)
        : (open && line.wheels_ask ? h('button', {type: 'button', class: 'link', title: 'Переотметить колёса',
          onclick: () => editWheels(o, line)}, line.name) : [line.name, line.custom ? h('span', {class: 'tag'}, 'своя позиция') : null])),
      h('td', {}, !open || line.partner ? line.quantity : h('span', {class: 'qty'},
        h('button', {type: 'button', 'aria-label': 'Меньше', onclick: () => setQty(o, line, line.quantity - 1)}, '−'),
        h('span', {}, line.quantity),
        h('button', {type: 'button', 'aria-label': 'Больше', onclick: () => setQty(o, line, line.quantity + 1)}, '+'))),
      h('td', {class: 'num'}, line.editable_price && open && !line.partner ?
        h('button', {type: 'button', class: 'cell-btn', title: 'Цена в наряде', onclick: () => setPrice(o, line)}, money(line.price)) : money(line.price)),
      timed ? h('td', {class: 'num'}, line.minutes === null ? '' : (!open ? line.minutes :
        h('button', {type: 'button', class: 'cell-btn', title: 'Минуты для этой машины', onclick: () => setMinutes(o, line)}, line.minutes))) : null,
      h('td', {class: 'num'}, open && !line.partner && line.max_discount > 0
        ? h('button', {type: 'button', class: 'cell-btn', title: line.discount_manual ? 'Скидка задана вручную — общая её не меняет' : 'Скидка на эту услугу',
          onclick: () => setLineDiscount(o, line)}, (line.discount ? `${line.discount}%` : '—') + (line.discount_manual ? ' *' : ''))
        : (line.discount ? `${line.discount}%` : '—')),
      h('td', {class: 'sum'}, money(line.total)),
      who ? h('td', {class: 'who-cell'}, open && line.who_edit
        ? h('button', {type: 'button', class: 'cell-btn wide', title: line.who, onclick: () => pickLineWho(o, line)}, line.who || 'выбрать ▾')
        : h('span', {title: line.who}, line.who)) : null,
      h('td', {}, !open || line.partner ? '' :
        h('button', {type: 'button', class: 'del', 'aria-label': 'Убрать ' + line.name, onclick: () => delItem(o, line)}, '×'))))));
}

function drawFoot(o) {
  const foot = h('div', {class: 'o-foot'});
  if (o.paid) {
    foot.append(h('div', {class: 'paid'}, `Оплачен · ${money(o.total)}` + (o.refunded ? ` · возвращено ${money(o.refunded)}` : '')),
      o.paid_masters ? h('span', {class: 'muted'}, o.paid_masters) : '',
      // Накосячили (04.12.2026): вернуть деньги или переделать по гарантии
      h('div', {class: 'back'},
        o.total > o.refunded ? h('button', {type: 'button', class: 'btn', 
          onclick: () => framePopup('/clients', `refund=${o.id}&mode=${state.mode}`, () => openOrder(o.id))}, 'Возврат') : null,
        h('button', {type: 'button', class: 'btn', title: 'Новый наряд с теми же услугами по 0 ₽', onclick: () => warrantyFor(o)}, 'Гарантия')));
    return foot;
  }
  const select = (id, values, value, onchange, label) => h('select', {class: 'field', id, 'aria-label': label, onchange},
    [...new Set([...values, value])].sort((a, b) => a - b).map((p) => h('option', {value: p, selected: p === value}, `${p}%`)));
  const discs = h('div', {class: 'discs'},
    // Скидка на диски — только у шиномонтажа: правка литого диска
    o.show_rim ? [h('label', {for: 'rim'}, 'Диски'), select('rim', o.rim_discounts, o.rim_discount, (e) => setRim(o, e.target.value), 'Скидка на диски')] : null,
    h('label', {for: 'discount'}, 'Скидка'), select('discount', o.discounts, o.general_discount, (e) => setDiscount(o, e.target.value), 'Общая скидка'));
  const notes = h('div', {class: 'notes'},
    o.time_text ? h('span', {class: 'time'}, o.time_text) : null,
    o.unsaved ? h('span', {class: 'unsaved'}, '⚠ ' + o.unsaved) : null,
    o.salary_note ? h('span', {class: 'muted'}, o.salary_note) : null);
  foot.append(notes.children.length ? notes : '', discs,
    h('div', {class: 'sums'}, h('span', {class: 'total'}, money(o.total)),
      o.full > o.total ? h('span', {class: 'muted small'}, `без скидки ${money(o.full)}`) : null),
    h('div', {class: 'acts'},
      h('button', {type: 'button', class: 'btn lg', onclick: () => save(o)}, 'Сохранить'),
      h('button', {type: 'button', class: 'btn lg main', onclick: () => payDialog(o)}, 'Пробить')));
  return foot;
}

// --- Автосохранение (как schedule_autosave в ui/order_screen/timing.py) ------------
function clearAutosave() {
  clearTimeout(state.autosave.timer);
  state.autosave = {key: null, timer: null};
}
function planAutosave(o) {
  // Срабатывает, когда правки прекратились: тот же состав — таймер не сбрасываем
  const key = o.autosave_minutes && o.unsaved ? `${o.id}:${o.unsaved}` : null;
  if (key === state.autosave.key) return;
  clearAutosave();
  if (!key) return;
  state.autosave.key = key;
  state.autosave.timer = setTimeout(async () => {
    state.autosave = {key: null, timer: null};
    const data = await act(() => api('POST', `/api/order/${o.id}/autosave`, {}));
    if (data && state.orderId === o.id && $('modal').hidden && !typing()) showOrder(data);
  }, o.autosave_minutes * 60000);
}
const typing = () => document.activeElement && $('orderBody').contains(document.activeElement)
  && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);

// --- Действия -------------------------------------------------------------------
async function refreshAfter(promise) {
  const data = await act(() => promise);
  if (data && data.id) showOrder(data, data.message);
  return data;
}
const setQty = (o, line, q) => q >= 1 && refreshAfter(api('PATCH', `/api/order/${o.id}/items/${line.id}`, {quantity: q}));
const delItem = (o, line) => refreshAfter(api('DELETE', `/api/order/${o.id}/items/${line.id}`));
const setDiscount = (o, p) => refreshAfter(api('POST', `/api/order/${o.id}/discount`, {percent: Number(p)}));
const setRim = (o, p) => refreshAfter(api('POST', `/api/order/${o.id}/rim`, {percent: Number(p)}));
const save = (o) => refreshAfter(api('POST', `/api/order/${o.id}/save`, {}));
const done = (o, d) => refreshAfter(api('POST', `/api/order/${o.id}/done`, {direction: d}));
const reopen = (o, d) => refreshAfter(api('POST', `/api/order/${o.id}/reopen`, {direction: d}));
async function taskDone(t) {
  const res = await act(() => api('POST', `/api/orders/tasks/${t.id}/done`, {}));
  if (res) { toast(res.message); loadTop(); if (state.orderId) openOrder(state.orderId); }
}

function askNumber(title, label, value, onOk) {
  const input = h('input', {class: 'field', value: value, inputmode: 'decimal', 'aria-label': label});
  win(title, h('form', {class: 'paybox', onsubmit: (e) => { e.preventDefault(); closeModal(); onOk(input.value); }},
    h('span', {class: 'muted'}, label), input, h('button', {type: 'submit', class: 'btn accent lg'}, 'Готово')));
  input.select();
}
const setMinutes = (o, line) => askNumber(line.name, 'Минуты для этой машины (прайс не меняется)', line.minutes,
  (v) => refreshAfter(api('PATCH', `/api/order/${o.id}/items/${line.id}`, {minutes: v})));
const setPrice = (o, line) => askNumber(line.name, 'Цена в наряде, ₽', line.price,
  (v) => refreshAfter(api('PATCH', `/api/order/${o.id}/items/${line.id}`, {price: v})));
const setLineDiscount = (o, line) => askNumber(line.name, `Скидка на эту услугу, % (от ${line.min_discount} до ${line.max_discount}, 0 — без скидки). Общая скидка её больше не поменяет`,
  line.discount, (v) => refreshAfter(api('PATCH', `/api/order/${o.id}/items/${line.id}`, {discount: v})));

async function pickPost(o, direction) {
  const data = await act(() => api('GET', `/api/order/${o.id}/posts?direction=${direction}`));
  if (!data) return;
  if (!data.posts.length) { toast('Все посты сегодня закрыты', true); return; }
  win('Куда ставим — и когда будет готова', data.posts.map((p) => h('button', {type: 'button',
    class: 'opt' + (p.current ? ' on' : ''),
    onclick: async () => { closeModal(); await refreshAfter(api('POST', `/api/order/${o.id}/post`, {direction, post: p.post})); }},
    h('span', {class: 'dot ' + p.tone}), h('span', {}, `${p.title} · ${p.status}`),
    p.ready ? h('span', {class: 'r'}, `≈ ${p.ready}`) : null)));
}

// Отметить людей галочками; на смене — первыми
// direction — сначала только те, кто на нём работает; остальные — по кнопке
async function pickPeople(title, hint, chosen, onSave, direction) {
  const data = await act(() => api('GET', '/api/staff' + (direction ? `?direction=${direction}` : '')));
  if (!data) return;
  let hidden = 0;
  const rows = data.people.map((p) => {
    const box = h('input', {type: 'checkbox', id: 'w' + p.id, checked: chosen.has(p.id)});
    box.dataset.id = p.id;
    const away = !p.here && !chosen.has(p.id);
    hidden += away ? 1 : 0;
    return h('label', {class: 'opt', for: 'w' + p.id, hidden: away}, box, h('span', {}, p.name),
      p.on_shift ? null : h('span', {class: 'r muted small'}, 'не на смене'));
  });
  const more = hidden ? h('button', {type: 'button', class: 'btn', onclick: () => {
    rows.forEach((r) => { r.hidden = false; });
    more.remove();
  }}, 'Показать всех сотрудников') : null;
  win(title, [hint ? h('p', {class: 'muted', style: 'margin:0'}, hint) : null,
    data.people.length ? rows : h('p', {class: 'muted'}, 'Сотрудников нет'), more,
    h('button', {type: 'button', class: 'btn accent lg', onclick: async () => {
      const ids = rows.map((r) => r.querySelector('input')).filter((i) => i.checked).map((i) => Number(i.dataset.id));
      closeModal();
      await onSave(ids);
    }}, 'Сохранить')]);
}
const pickWorkers = (o, block, then) => pickPeople(block.workers_title + ' — кто делает',
  block.direction === 'wash' ? 'Кто моет эту машину (мойку делят поровну)' : 'Кто работает на этом наряде',
  new Set(block.workers.map((w) => w.id)),
  async (ids) => {
    const data = await refreshAfter(api('POST', `/api/order/${o.id}/workers`, {direction: block.direction, ids}));
    if (then && data && data.id && ids.length) then(data);
  }, block.direction);

async function pickLineWho(o, line) {
  if (line.who_edit === 'many') {
    return pickPeople('Кто делал', `«${line.service_name}» — ничего не отметить: как в наряде`, new Set(line.who_ids),
      (ids) => refreshAfter(api('POST', `/api/order/${o.id}/items/${line.id}/who`, {ids})), line.direction);
  }
  const data = await act(() => api('GET', '/api/staff'));
  if (!data) return;
  win(`Кто продал «${line.service_name}»`, data.people.map((p) => h('button', {type: 'button',
    class: 'opt' + (line.who_ids.includes(p.id) ? ' on' : ''),
    onclick: () => { closeModal(); refreshAfter(api('POST', `/api/order/${o.id}/items/${line.id}/who`, {ids: [p.id]})); }},
    h('span', {}, p.name), p.on_shift ? null : h('span', {class: 'r muted small'}, 'не на смене'))));
}

async function pickAdmin(o, direction) {
  const data = await act(() => api('GET', '/api/orders/admins'));
  if (!data) return;
  if (!data.people.length) { toast('Администраторов на смене нет', true); return; }
  win(`Администратор — ${(direction === 'shop' ? 'магазин' : TITLES[direction]).toLowerCase()}`, data.people.map((p) =>
    h('button', {type: 'button', class: 'opt', onclick: () => { closeModal();
      refreshAfter(api('POST', `/api/order/${o.id}/admin`, {direction, employee_id: p.id})); }}, p.name)));
}

function askExtra(direction, onOk, o) {
  // Общие классы (03.12.2026): класс уже выбран при создании наряда — не спрашиваем
  if (direction === 'wash' && o && o.known_class) { onOk({wash_class: o.known_class}); return; }
  if (direction === 'wash') win('Класс машины', ((state.top && state.top.wash_classes) || []).map(([k, t]) =>
    h('button', {type: 'button', class: 'opt', onclick: () => { closeModal(); onOk({wash_class: k}); }}, t)));
  else win('Диаметр колёс', h('div', {class: 'grid4'},
    DIAMETERS.map((d) => h('button', {type: 'button', class: 'btn', onclick: () => { closeModal(); onOk({diameter: d}); }}, d))));
}
// «+ Мойка»: класс спросим, если не знаем; потом — список услуг
const addDirection = (o, d) => askExtra(d, async (extra) => {
  const data = await refreshAfter(api('POST', `/api/order/${o.id}/direction`, Object.assign({direction: d}, extra)));
  if (data && data.id) pickServices(data, d);
}, o);

// Перевести: сразу выбираем пост, куда машина едет (03.12.2026)
async function moveTo(o, source, target) {
  const title = target === 'wash' ? 'мойку' : 'шиномонтаж';
  const block = o.blocks.find((b) => b.direction === source);
  const begun = block && block.timing && block.timing.state !== 'preparing';
  const about = `${TITLES[source]}: ${begun ? '«Готово», ' : ''}пост освободится. Клиенту уйдёт «Перевели на ${title}».`;
  const data = await act(() => api('GET', `/api/order/${o.id}/posts?direction=${target}`));
  if (!data) return;
  if (!data.posts.length) {
    if (!await ask('Перевести машину', `Перевести машину на ${title}? ${about}`, 'Перевести')) return;
    return moveNow(o, source, target, {});
  }
  win(`Перевести на ${title}`, [h('p', {class: 'muted', style: 'margin:0'}, about), ...data.posts.map((p) => h('button', {type: 'button', class: 'opt',
    onclick: () => { closeModal(); moveNow(o, source, target, {post: p.post}); }},
    h('span', {class: 'dot ' + p.tone}), h('span', {}, `${p.title} · ${p.status}`)))]);
}
function moveNow(o, source, target, where) {
  const run = async (extra) => {
    const data = await refreshAfter(api('POST', `/api/order/${o.id}/move`, Object.assign({source, target}, where, extra || {})));
    if (data && data.id) {
      // Сделанное сворачиваем, куда едет машина — разворачиваем
      state.collapsed[`${o.id}:${source}`] = true;
      state.collapsed[`${o.id}:${target}`] = false;
      state.mode = target; localSet('mode', target); drawHeader(); loadTop(); loadTabs();
    }
  };
  if (o.directions.includes(target)) return run();
  askExtra(target, run, o);
}

// Список услуг направления: отметить нужные и добавить (как pick_services)
async function pickServices(o, direction) {
  const chosen = new Map();
  const search = h('input', {class: 'field', placeholder: 'Найти услугу…', 'aria-label': 'Найти услугу'});
  const list = h('div', {class: 'pick-list'});
  let timer = null;
  const fill = async () => {
    const data = await act(() => api('GET', `/api/order/${o.id}/services?direction=${direction}&q=${enc(search.value)}`));
    if (!data) return;
    let lastGroup = null;
    list.replaceChildren(...(data.services.length ? data.services.flatMap((s) => {
      // Группы услуг: «Мойка», «Детейлинг» — заголовком перед первой услугой группы
      const head = s.group && s.group !== lastGroup ? h('p', {class: 'muted small', style: 'margin:8px 0 2px;font-weight:600'}, s.group) : null;
      lastGroup = s.group;
      const key = s.package ? 'p' + s.package : 's' + s.id;
      const box = h('input', {type: 'checkbox', id: key, checked: chosen.has(key),
        onchange: (e) => { if (e.target.checked) chosen.set(key, s); else chosen.delete(key); }});
      // Плавающая цена — её вписывают в наряде
      const price = s.editable ? (s.price ? `${money(s.price)} (можно изменить)` : 'цена в наряде') : (s.price !== null ? money(s.price) : '');
      return [head, h('label', {class: 'opt', for: key, title: s.package ? s.parts : null}, box,
        h('span', {}, s.package ? `Комплекс: ${s.name}` : s.name), h('span', {class: 'r'}, price))].filter(Boolean);
    }) : [h('p', {class: 'muted'}, 'Ничего не нашлось')]));
  };
  search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(fill, 200); });
  win(`Услуги: ${((navData && direction === 'wash' && (navData.directions.find((d) => d.key === 'wash') || {}).title) || TITLES[direction]).toLowerCase()}`, [search, list,
    h('div', {class: 'acts2'}, h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Отмена'),
      h('button', {type: 'button', class: 'btn lg accent', onclick: async () => {
        closeModal();
        for (const s of chosen.values()) await (s.package ? addPackage(s, direction) : addService(s, direction));
      }}, 'Добавить'))], 'mid');
  fill();
}

// «+ Товар из магазина» (как ShopPicker в ui/shop_tab.py)
async function shopPicker(o) {
  let picked = null;
  const search = h('input', {class: 'field', placeholder: 'Найти товар…', 'aria-label': 'Найти товар'});
  const list = h('div', {class: 'pick-list'});
  const qty = h('input', {class: 'field qty-in', type: 'number', min: 1, max: 999, value: 1, 'aria-label': 'Сколько'});
  const seller = h('select', {class: 'field', 'aria-label': 'Кто продал'});
  const sellerRow = h('div', {class: 'row', hidden: true}, h('span', {class: 'muted'}, 'Продал'), seller);
  let timer = null;
  const fill = async () => {
    const data = await act(() => api('GET', `/api/shop?q=${enc(search.value)}`));
    if (!data) return;
    if (!data.on) { list.replaceChildren(h('p', {class: 'muted'}, 'Магазин выключен — включите его в Настройках')); return; }
    if (!seller.options.length && data.seller.show) {
      seller.replaceChildren(h('option', {value: ''}, '— выберите —'),
        ...data.seller.people.map((p) => h('option', {value: p.id, selected: p.id === data.seller.default}, p.name)));
      sellerRow.hidden = false;
    }
    list.replaceChildren(...(data.cards.length ? data.cards.map((c) => h('button', {type: 'button',
      class: 'opt' + (picked === c.id ? ' on' : ''), disabled: c.disabled,
      onclick: (e) => { picked = c.id; for (const b of list.children) b.classList.remove('on'); e.currentTarget.classList.add('on'); }},
      h('span', {class: 'grow'}, h('b', {}, c.name), c.meta ? h('small', {class: 'muted'}, ' · ' + c.meta) : null),
      h('small', {class: 'muted'}, c.stock), h('span', {class: 'r'}, c.price_text))) : [h('p', {class: 'muted'}, 'Ничего не нашлось')]));
  };
  search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(fill, 200); });
  const add = h('button', {type: 'button', class: 'btn lg accent', onclick: async () => {
    if (!picked) { toast('Выберите товар в списке', true); return; }
    add.disabled = true;
    const data = await act(() => api('POST', `/api/order/${o.id}/shop`, {card_id: picked, quantity: qty.value, seller_id: seller.value || null}));
    add.disabled = false;
    if (!data) return;
    closeModal();
    showOrder(data, data.message);
  }}, 'Добавить в наряд');
  win('Товар из магазина', [search, list, h('div', {class: 'row'}, h('span', {class: 'muted'}, 'Сколько'), qty), sellerRow, add], 'mid');
  fill();
}

// --- Меню «Ещё ▾» -----------------------------------------------------------------
function moreButton(o) {
  const menu = h('div', {class: 'o-menu', role: 'menu', hidden: true});
  const item = (text, fn, cls) => h('button', {type: 'button', role: 'menuitem', class: cls || '',
    onclick: () => { menu.hidden = true; fn(); }}, text);
  const items = [];
  if (o.client) items.push(item('Сообщить, что готово', () => tellReady(o)), item('Фото от мастеров', () => photosDialog(o)));
  if (o.client && !o.paid) items.push(item('Сменить клиента', () => clientDialog(o)));
  items.push(item(o.car_title ? 'Марка и модель: ' + o.car_title : 'Марка и модель…', () => carDialog(o)));
  items.push(item('Всё по машине', () => framePopup('/calendar', `open=car-${enc(o.plate)}&mode=${state.mode}`, () => openOrder(o.id))));
  if (o.directions.includes('tire')) {
    items.push(h('hr'), item('Принять на хранение', () => go('storage', `order=${o.id}`)));
    // Выдавать и заказывать — только то, что лежит
    if (o.stored.length) {
      items.push(item('Выдать с хранения ' + o.stored.map((s) => s.title.split(' · ')[0]).join(', '), () => go('storage', `release=${o.id}`)),
        item('Заказать со склада' + (o.stored.length === 1 ? ' ' + o.stored[0].title.split(' · ')[0] : '…'), () => orderFromWarehouse(o)));
    }
  }
  if (o.can_delete) items.push(h('hr'), item('Удалить наряд', () => deleteOrder(o), 'danger'));
  menu.append(...items);
  const button = h('button', {type: 'button', class: 'btn', 'aria-haspopup': 'menu',
    onclick: (e) => { e.stopPropagation(); menu.hidden = !menu.hidden; }}, 'Ещё ▾');
  return h('div', {class: 'more'}, button, menu);
}
document.addEventListener('click', () => { for (const m of document.querySelectorAll('.o-menu')) m.hidden = true; });

// Марки и модели с умным поиском (02.12.2026): латиницей и по-русски —
// «той» → Toyota, «мерс» → Mercedes-Benz, «камри» → Camry, «Х5» → X5.
// Русское — только чтобы найти: вписывается как в справочнике
function brandOptions(input, brands, ru) {
  const items = brands.map((b) => ({value: b, hint: ru[b] || ''}));
  suggest(input, items);
  return null;
}

// Модели выбранной марки — подсказкой в поле «Модель» (справочник + вписанные раньше)
function modelHints(brand, model) {
  let items = [], last = null, timer = null;
  const hints = suggest(model, () => items);
  const load = async () => {
    const b = brand.value.trim();
    if (b === last) return;
    last = b;
    if (!b) { items = []; return; }
    const res = await api('GET', `/api/orders/models?brand=${enc(b)}`).catch(() => null);
    if (res && brand.value.trim() === b) {
      items = res.models.map((m) => ({value: m, hint: (res.ru || {})[m] || ''}));
      hints.refresh();
    }
  };
  brand.addEventListener('change', load);
  brand.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(load, 250); });
  model.addEventListener('focus', load);
  load();
  return null;
}

// Марка и модель машины из открытого наряда (02.12.2026)
async function carDialog(o) {
  const res = await act(() => api('GET', '/api/orders/brands'));
  const brand = h('input', {class: 'field', value: o.car_brand || '', maxlength: 40, placeholder: 'Например, BMW или «тойота»', 'aria-label': 'Марка'});
  const model = h('input', {class: 'field', value: o.car_model || '', maxlength: 60, placeholder: 'Можно не писать', 'aria-label': 'Модель'});
  const save = h('button', {type: 'submit', class: 'btn lg accent wide full'}, 'Сохранить');
  const form = h('form', {class: 'form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    if (!brand.value.trim() && model.value.trim()) { toast('Впишите марку — модель без марки не сохранить', true); brand.focus(); return; }
    save.disabled = true;
    const data = await refreshAfter(api('POST', `/api/order/${o.id}/car`, {brand: brand.value, model: model.value}));
    save.disabled = false;
    if (data && data.id) closeModal();
  }},
  h('label', {}, 'Марка'), brand, h('label', {}, 'Модель'), model,
  brandOptions(brand, (res && res.brands) || [], (res && res.ru) || {}), modelHints(brand, model),
  h('p', {class: 'muted small full', style: 'margin:0'}, 'Начните печатать — латиницей или по-русски: «той», «камри». Нет в списке — впишите сами, запомним. Стереть марку — убрать обе.'),
  save);
  win(`Марка и модель · ${o.plate}`, form, 'mid');
  brand.focus();
}

// Клиент к уже открытому наряду (02.12.2026): телефон и имя — найдём или
// заведём; «Найти» — по телефону, имени, номеру машины
function clientDialog(o) {
  let picked = null;
  const phone = h('input', {class: 'field', inputmode: 'tel', placeholder: '+7…', 'aria-label': 'Телефон клиента'});
  const name = h('input', {class: 'field', maxlength: 200, 'aria-label': 'Имя клиента'});
  const status = h('span', {class: 'muted small'});
  const show = (c) => {
    picked = c && c.known && c.id ? c.id : null;
    if (c && c.phone && !phone.value.trim()) phone.value = c.phone;
    if (c && c.name && !name.value.trim()) name.value = c.name;
    status.textContent = c ? (c.status || '') : '';
    status.classList.toggle('ok', !!(c && c.known));
  };
  phone.addEventListener('change', async () => {
    picked = null;
    const c = await act(() => api('GET', `/api/orders/client?phone=${enc(phone.value)}&plate=${enc(o.plate)}`));
    if (c) { name.value = c.known ? (c.name || name.value) : name.value; show(c); }
  });
  const query = h('input', {class: 'field', placeholder: 'Телефон, имя или номер машины', 'aria-label': 'Найти клиента'});
  const found = h('div', {class: 'pick-list small-list'});
  const doSearch = async () => {
    const res = await act(() => api('GET', `/api/orders/clients?q=${enc(query.value)}&plate=${enc(o.plate)}`));
    if (!res) return;
    found.replaceChildren(...(res.rows.length ? res.rows.map((r) => h('button', {type: 'button', class: 'opt',
      onclick: () => { phone.value = r.phone === '—' ? '' : r.phone; name.value = r.name === 'без имени' ? '' : r.name;
        picked = r.id; status.textContent = 'Выбран: ' + r.name; status.classList.add('ok'); found.replaceChildren(); }},
      h('span', {class: 'grow'}, h('b', {}, r.name), ' · ' + r.phone), h('span', {class: 'r muted small'}, r.plates)))
      : [h('p', {class: 'muted small', style: 'margin:0'}, res.state)]));
  };
  query.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); doSearch(); } });
  name.addEventListener('input', () => { picked = null; });
  const save = h('button', {type: 'submit', class: 'btn lg accent wide full'}, o.client ? 'Сменить клиента' : 'Прикрепить клиента');
  const form = h('form', {class: 'form create-form', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    if (!picked && !phone.value.trim() && !name.value.trim()) { toast('Впишите телефон или найдите клиента', true); phone.focus(); return; }
    save.disabled = true;
    const data = await refreshAfter(api('POST', `/api/order/${o.id}/client`,
      picked ? {client_id: picked} : {phone: phone.value, name: name.value}));
    save.disabled = false;
    if (data && data.id) { closeModal(); toast('Клиент в наряде'); }
  }},
  h('div', {class: 'full search-box'}, h('div', {class: 'row'}, query, h('button', {type: 'button', class: 'btn', onclick: doSearch}, 'Найти')), found),
  h('label', {}, 'Телефон'), phone, h('label', {}, 'Имя'), name, h('div', {class: 'full'}, status), save);
  win(`${o.client ? 'Сменить клиента' : 'Клиент'} · ${o.plate}`, form, 'mid');
  query.focus();
}

function orderFromWarehouse(o) {
  if (o.stored.length === 1) { over('storage', `call=${o.stored[0].id}`); return; }
  win('Заказать со склада — какой комплект', o.stored.map((s) =>
    h('button', {type: 'button', class: 'opt', onclick: () => { closeModal(); over('storage', `call=${s.id}`); }}, s.title)));
}

async function tellReady(o) {
  const res = await act(() => api('POST', `/api/order/${o.id}/ready`, {}));
  if (!res) return;
  if (res.ok) { showOrder(res, res.message); return; }
  // Не ушло — честно и сразу: перед глазами телефон, позвонят
  win('Не отправлено', [h('p', {style: 'margin:0'}, res.message),
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Понятно')]);
}

async function photosDialog(o) {
  const codeBox = h('div', {class: 'qr-slot'}, h('span', {class: 'muted small'}, 'Код появится здесь'));
  const hint = h('p', {class: 'muted small', style: 'margin:0'}, 'Наведите камеру телефона мастера на код. Подключать телефон нужно один раз.');
  const table = h('tbody');
  const stateLine = h('p', {class: 'muted small', style: 'margin:0'});
  const load = async () => {
    const data = await act(() => api('GET', `/api/order/${o.id}/photos`));
    if (!data) return;
    table.replaceChildren(...data.rows.map((r) => h('tr', {}, h('td', {}, r.when), h('td', {}, r.who), h('td', {}, r.comment), h('td', {}, r.where))));
    stateLine.textContent = data.state;
  };
  const show = async () => {
    const data = await act(() => api('GET', '/api/orders/phone-code'));
    if (!data) return;
    codeBox.replaceChildren(qrBox(data.matrix, 220));
    hint.textContent = `Наведите камеру телефона на код. Код действует ${data.minutes} мин. Подключать телефон нужно один раз — дальше мастер открывает страницу с экрана.`;
  };
  win(`Фото по наряду №${o.id}`, [
    h('p', {class: 'muted', style: 'margin:0'}, 'Мастер снимает на свой телефон и отправляет клиенту сам — компьютер в этом не участвует.'),
    h('div', {class: 'code-row'}, codeBox, h('div', {class: 'code-side'}, hint,
      h('button', {type: 'button', class: 'btn', onclick: show}, 'Показать код'))),
    h('h3', {class: 'sub-h'}, 'Что прислали'),
    h('div', {class: 'tbl-wrap'}, h('table', {class: 'table'}, h('thead', {}, h('tr', {},
      h('th', {}, 'Когда'), h('th', {}, 'Кто снял'), h('th', {}, 'Комментарий'), h('th', {}, 'Клиенту'))), table)),
    stateLine,
    h('div', {class: 'acts2'}, h('button', {type: 'button', class: 'btn lg', onclick: load}, 'Обновить'),
      h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть'))], 'mid');
  load();
}

async function deleteOrder(o) {
  if (!await ask('Удалить наряд', `Удалить наряд №${o.id} (${o.plate})? Наряд будет полностью удалён из базы.`, 'Удалить', true)) return;
  const res = await act(() => api('POST', `/api/order/${o.id}/delete`, {}));
  if (!res) return;
  toast(res.message);
  state.orderId = null;
  loadTabs();
}

// Переделка по гарантии: новый наряд с теми же услугами по 0 ₽ — сразу в нём
async function warrantyFor(o) {
  const path = `/api/history/${o.id}/warranty`;
  if (!await act(() => api('POST', path, {check: true}))) return;
  const reason = h('input', {class: 'field', maxlength: 500, 'aria-label': 'Что и почему'});
  win('Гарантийная переделка', h('form', {class: 'paybox', autocomplete: 'off', onsubmit: async (e) => {
    e.preventDefault();
    const res = await act(() => api('POST', path, {reason: reason.value}));
    if (!res) return;
    closeModal();
    toast(res.message);
    await openOrder(res.order_id);
    loadTabs();
  }}, h('span', {class: 'muted'}, `Будет новый наряд на ${o.plate}: те же услуги по 0 ₽. Что и почему переделываем:`), reason,
  h('button', {type: 'submit', class: 'btn accent lg'}, 'Создать наряд')));
  reason.focus();
}

async function coverBig(o) {
  const res = await act(() => api('GET', `/api/order/${o.id}/cover`));
  if (!res) return;
  win(res.title, h('button', {type: 'button', class: 'cover-big', title: 'Закрыть', onclick: closeModal},
    h('img', {src: res.src, alt: 'Фото машины'})), 'wide');
}

async function groupPopup(o) {
  const data = await act(() => api('GET', `/api/clients/${o.client.id}/groups`));
  if (!data) return;
  const choose = async (id) => {
    const res = await act(() => api('POST', `/api/clients/${o.client.id}/group`, {group_id: id}));
    closeModal();
    if (res) openOrder(o.id);
  };
  // Только коды: что они значат, здесь не пишем — окно видно через стойку
  win('Группа клиента', [
    data.groups.length ? h('div', {class: 'grid4'}, data.groups.map((g) => h('button', {type: 'button',
      class: 'btn' + (g.id === data.current ? ' accent' : ''), onclick: () => choose(g.id)}, g.code)))
      : h('p', {class: 'muted', style: 'margin:0'}, 'Групп нет. Заведите их в Настройках → Группы клиентов'),
    data.current ? h('button', {type: 'button', class: 'btn', onclick: () => choose(null)}, 'Снять группу') : null]);
}

// --- Оплата (как ui/order_screen/payment.py) ----------------------------------------
async function payDialog(o) {
  const check = await act(() => api('GET', `/api/order/${o.id}/pay`));
  if (!check) return;
  if (!check.ok) {
    toast(check.problem, true);
    const block = o.blocks.find((b) => b.direction === check.fix);
    if (block) pickWorkers(o, block, payDialog);
    return;
  }
  const total = check.total;
  const dep = check.deposit;
  // Свои способы оплаты (02.12.2026): кнопка — способ; вид (cash/card)
  // решает кассу. «Раздельно» — 2–3 части любыми способами
  const ways = check.methods && check.methods.length ? check.methods
    : [{id: 'cash', name: 'Наличные', kind: 'cash'}, {id: 'card', name: 'Карта', kind: 'card'}];
  const noncash = ways.filter((w) => w.kind !== 'cash');
  const cashWay = ways.find((w) => w.kind === 'cash');
  const byId = (id) => ways.find((w) => w.id === id);
  const startWay = ways.find((w) => w.default) || ways[0];
  let way = startWay;                       // чем платят (или безналичная часть)
  let key = dep && dep.balance > 0 ? 'deposit' : 'way:' + startWay.id;
  let method = key === 'deposit' ? 'deposit' : (startWay.kind === 'cash' ? 'cash' : 'card');
  let rest = null;
  const r2 = (v) => Math.round(v * 100) / 100;
  const feeOf = (w, amount) => (!w || w.kind === 'cash' || !(amount > 0)) ? 0 : r2(amount * (w.fee_pct || 0) / 100 + (w.fee_rub || 0));
  const fee = h('div', {class: 'note', hidden: true});
  const ref = h('input', {class: 'field', maxlength: 60, placeholder: 'Номер операции / чека терминала', 'aria-label': 'Номер операции'});
  const refBox = h('div', {class: 'split', hidden: true}, ref);
  // «Раздельно» (решение владельца 02.12.2026): 2–3 части любыми способами —
  // ППР 3 000 + карта 2 400, можно ещё наличные. Сумму вписывают у всех,
  // кроме последней: она — остаток. Комиссия и номер операции — у каждой своя
  const parts = [];
  const partsBox = h('div', {class: 'parts'});
  const partsInfo = h('span', {class: 'muted small'});
  const addPart = h('button', {type: 'button', class: 'link', style: 'justify-self:start', onclick: () => {
    addRow(); layoutParts(); const p = parts[parts.length - 2]; if (p) p.amount.focus();
  }}, '+ Ещё часть');
  const split = h('div', {class: 'split', hidden: true}, partsBox, addPart, partsInfo);
  const num = (v) => { const x = parseFloat(String(v).replace(',', '.').replace(/\s/g, '')); return isFinite(x) ? r2(x) : null; };
  const addRow = (w) => {
    const used = parts.map((p) => p.way.id);
    w = w || ways.find((x) => !used.includes(x.id));
    if (!w) return;
    const p = {way: w, value: null};
    p.sel = h('select', {class: 'field', 'aria-label': 'Способ части'}, ways.map((x) => h('option', {value: x.id, selected: x.id === w.id}, x.name)));
    p.amount = h('input', {class: 'field', inputmode: 'decimal', placeholder: 'Сумма', 'aria-label': 'Сумма части'});
    p.ref = h('input', {class: 'field', maxlength: 30, placeholder: 'Номер операции', 'aria-label': 'Номер операции части'});
    p.del = h('button', {type: 'button', class: 'icon', title: 'Убрать часть', 'aria-label': 'Убрать часть', onclick: () => {
      parts.splice(parts.indexOf(p), 1); layoutParts();
    }}, '×');
    p.row = h('div', {class: 'part-row'}, p.sel, h('div', {class: 'row part-sum'}, p.amount, h('span', {class: 'muted'}, '₽')), p.del, p.ref);
    p.sel.addEventListener('change', () => { p.way = byId(p.sel.value); recalcParts(); });
    p.amount.addEventListener('input', recalcParts);
    parts.push(p);
  };
  // Строки поменялись (добавили, убрали) — заново; суммы — только пересчёт, чтобы не терять курсор
  const layoutParts = () => {
    partsBox.replaceChildren(...parts.map((p) => p.row));
    recalcParts();
  };
  const recalcParts = () => {
    const last = parts.length - 1;
    let used = 0, filled = true;
    parts.forEach((p, i) => {
      p.del.hidden = parts.length <= 2;
      p.amount.readOnly = i === last;
      p.amount.classList.toggle('rest', i === last);
      if (i === last) {
        p.value = r2(total - used);
        p.amount.value = p.value > 0 ? String(p.value) : '';
        p.amount.placeholder = 'остаток';
      } else {
        p.value = num(p.amount.value);
        if (p.value > 0) used = r2(used + p.value); else filled = false;
      }
      p.ref.hidden = !(p.way.ask_ref && p.way.kind !== 'cash');
    });
    addPart.hidden = parts.length >= 3 || parts.length >= ways.length;
    const ids = parts.map((p) => p.way.id);
    const twice = ids.find((id, i) => ids.indexOf(id) !== i);
    const f = r2(parts.reduce((sum, p) => sum + feeOf(p.way, p.value > 0 ? p.value : 0), 0));
    const cashSum = r2(parts.filter((p) => p.way.kind === 'cash').reduce((sum, p) => sum + (p.value > 0 ? p.value : 0), 0));
    partsInfo.classList.toggle('bad-text', !!twice || (filled && !(parts[last].value > 0)));
    partsInfo.textContent = twice ? `«${byId(twice).name}» выбран дважды — объедините в одну часть`
      : !filled ? 'Впишите суммы частей — последняя посчитается сама'
      : !(parts[last].value > 0) ? `Части больше суммы наряда ${money(total)} — уменьшите`
      : [cashSum > 0 ? `В кассу смены — ${money(cashSum)} наличными` : 'Без наличных — мимо кассы смены',
        f > 0 ? `комиссия ${money(f)}` : null].filter(Boolean).join(' · ');
  };
  const partsProblem = () => {
    const last = parts.length - 1;
    const ids = parts.map((p) => p.way.id);
    const twice = ids.find((id, i) => ids.indexOf(id) !== i);
    if (twice) return [`«${byId(twice).name}» выбран дважды — объедините в одну часть`, parts[ids.lastIndexOf(twice)].sel];
    const empty = parts.find((p, i) => i < last && !(p.value > 0));
    if (empty) return [`Впишите, сколько «${empty.way.name}»`, empty.amount];
    if (!(parts[last].value > 0)) return [`Части больше суммы наряда ${money(total)} — уменьшите`, parts[0].amount];
    const noRef = parts.find((p) => !p.ref.hidden && !p.ref.value.trim());
    if (noRef) return [`Впишите номер операции «${noRef.way.name}»`, noRef.ref];
    return null;
  };
  // Первая часть — безнал по умолчанию (ППР, карта), вторая — наличные или другой безнал
  const firstWay = noncash.find((w) => w.default) || noncash[0] || ways[0];
  addRow(firstWay);
  addRow(cashWay && cashWay.id !== firstWay.id ? cashWay : null);
  // Безнал одним способом или доплата после депозита — комиссия и номер операции под кнопками
  const nonCashSum = () => {
    if (method === 'card') return total;
    if (method === 'deposit' && dep && rest && rest !== 'cash') return r2(total - Math.min(dep.balance, total));
    return 0;
  };
  const updateFee = () => {
    if (method === 'mixed') { fee.hidden = true; refBox.hidden = true; return; }
    const sum = nonCashSum();
    const f = feeOf(way, sum);
    fee.hidden = !(f > 0);
    if (f > 0) fee.replaceChildren(`Комиссия «${way.name}»: `, h('b', {}, money(f)), ' · к зачислению: ', h('b', {}, money(r2(sum - f))));
    refBox.hidden = !(way && way.ask_ref && sum > 0);
  };
  // С депозита заказчика: списываем, сколько есть; не хватило — остаток
  // наличными или картой (решение владельца 29.11.2026)
  const depBox = h('div', {class: 'split', hidden: method !== 'deposit'});
  if (dep) {
    const take = Math.min(dep.balance, total);
    const left = Math.round((total - take) * 100) / 100;
    if (dep.balance <= 0) depBox.append(h('div', {class: 'note bad'}, `На депозите ${qn(dep.name)} ${dep.balance_text} — пополните его или платите наличными/картой`));
    else {
      depBox.append(h('div', {class: 'note'}, `С депозита ${qn(dep.name)} спишется `, h('b', {}, money(take)),
        ' · останется ', h('b', {}, money(Math.round((dep.balance - take) * 100) / 100))));
      if (left > 0) {
        const restSeg = h('div', {class: 'seg', role: 'group', 'aria-label': 'Чем доплатят'});
        const restList = [['cash', 'Наличными'], ...noncash.map((w) => [w.id, w.name])];
        const restBtns = restList.map(([k, t]) => h('button', {type: 'button', 'aria-pressed': 'false', 'data-k': k,
          onclick: () => {
            rest = k;
            if (k !== 'cash') way = byId(k);
            for (const b of restBtns) b.setAttribute('aria-pressed', String(b.dataset.k === k));
            updateFee();
          }}, t));
        restSeg.append(...restBtns);
        depBox.append(h('div', {class: 'note warn'}, `Не хватает ${money(left)} — чем доплатят?`), restSeg,
          h('span', {class: 'muted small'}, 'Не доплатили — не пробивайте: наряд останется открытым.'));
      }
    }
  }
  const list = [...ways.map((w) => ['way:' + w.id, w.name]),
    ways.length > 1 && noncash.length ? ['mixed', 'Раздельно'] : null, dep ? ['deposit', 'С депозита'] : null].filter(Boolean);
  const seg = h('div', {class: 'seg pay-seg', role: 'group', 'aria-label': 'Чем платят',
    style: `grid-template-columns:repeat(${Math.min(list.length, 3)},minmax(0,1fr))`});
  const methods = list.map(([k, title]) =>
    h('button', {type: 'button', 'aria-pressed': String(k === key), 'data-k': k, onclick: () => {
      key = k;
      if (k.startsWith('way:')) { way = byId(k.slice(4)); method = way.kind === 'cash' ? 'cash' : 'card'; }
      else method = k;
      for (const b of methods) b.setAttribute('aria-pressed', String(b.dataset.k === k));
      split.hidden = k !== 'mixed';
      depBox.hidden = k !== 'deposit';
      if (!split.hidden) { layoutParts(); parts[0].amount.focus(); }
      updateFee();
    }}, title));
  seg.append(...methods);
  updateFee();
  // Отзыв — только с пометкой: клиенту в кабинет или бот через час
  const review = check.review ? h('input', {type: 'checkbox', id: 'review'}) : null;
  const qrSlot = h('div', {class: 'qr-review', hidden: true});
  const showQr = async () => {
    if (!qrSlot.hidden) { qrSlot.hidden = true; return; }
    const res = await act(() => api('GET', '/api/orders/review-qr'));
    if (!res) return;
    qrSlot.replaceChildren(h('b', {}, res.title), h('span', {class: 'muted small'}, 'Наведите камеру телефона на код — оставьте отзыв'),
      qrBox(res.matrix, 240));
    qrSlot.hidden = false;
  };
  const pay = h('button', {type: 'button', class: 'btn lg main wide', onclick: async () => {
    if (method === 'mixed') {
      recalcParts();
      const problem = partsProblem();
      if (problem) { toast(problem[0], true); problem[1].focus(); return; }
    }
    if (method === 'deposit' && dep.balance <= 0) { toast('На депозите пусто — пополните его или выберите наличные/карту', true); return; }
    if (method === 'deposit' && dep.balance < total && !rest) { toast('Выберите, чем доплатят остаток', true); return; }
    if (!refBox.hidden && !ref.value.trim()) { toast(`Впишите номер операции «${way.name}»`, true); ref.focus(); return; }
    pay.disabled = true;
    const split = method === 'mixed' ? parts.map((p) => ({method_id: p.way.id, amount: p.value, ref: p.ref.hidden ? '' : p.ref.value})) : null;
    const data = await act(() => api('POST', `/api/order/${o.id}/pay`, {method, expected_total: total,
      review: review ? review.checked : false, rest: rest && rest !== 'cash' ? 'card' : rest, parts: split,
      method_id: method === 'mixed' ? null : method === 'cash' ? (way && way.kind === 'cash' ? way.id : 'cash') : (way ? way.id : null),
      ref: ref.value}));
    pay.disabled = false;
    if (!data) { if (!$('modal').hidden) return; openOrder(o.id); return; }
    closeModal();
    toast(data.message);
    state.orderId = null;
    loadTabs();
  }}, 'Пробить');
  win(`Оплата · ${check.plate}`, h('div', {class: 'paybox'},
    h('span', {class: 'sum'}, money(total)), seg, split, depBox, fee, refBox,
    review ? h('label', {class: 'check', for: 'review'}, review, 'Предложить оставить отзыв (через час — в кабинет клиента)') : null,
    h('div', {class: 'acts2'},
      h('button', {type: 'button', class: 'btn', onclick: () => act(async () => toast((await api('POST', `/api/order/${o.id}/receipt`, {})).message))}, 'Просмотр чека'),
      check.review_qr === false ? null : h('button', {type: 'button', class: 'btn', title: 'Показать клиенту: отзыв на картах или сайте', onclick: showQr}, 'QR для отзыва')),
    qrSlot, pay));
}

// --- Новый наряд (как create_new_order в ui/orders_tab.py) ---------------------------
async function createDialog(plate, arrivalId) {
  const f = await act(() => api('GET', `/api/orders/form?plate=${enc(plate)}` + (arrivalId ? `&arrival=${arrivalId}` : '')));
  if (!f) { if (arrivalId) api('POST', `/api/orders/arrivals/${arrivalId}/dismiss`, {}).catch(() => {}); return; }
  let created = false;
  const form = h('form', {class: 'form create-form', autocomplete: 'off'});
  // Машина с телефона: снимок — будущая обложка наряда
  if (f.arrival && f.arrival.photo) {
    const img = h('img', {alt: 'Снимок машины с телефона'});
    act(async () => { img.src = (await api('GET', `/api/orders/arrivals/${f.arrival.id}/photo`)).src; });
    form.append(h('button', {type: 'button', class: 'arrival-photo full', title: 'Крупнее / мельче',
      onclick: (e) => e.currentTarget.classList.toggle('big')}, img));
  }
  // На что приехал: шиномонтаж, мойка или оба
  const chosen = new Set(f.chosen.length ? f.chosen : [state.mode]);
  if (f.directions.length > 1) {
    form.append(h('label', {}, 'Направление'), h('div', {class: 'row'}, f.directions.map((d) => {
      const box = h('input', {type: 'checkbox', checked: chosen.has(d.key), onchange: (e) => { if (e.target.checked) chosen.add(d.key); else chosen.delete(d.key); drawWhere(); }});
      return h('label', {class: 'check'}, box, d.title);
    })));
  }
  // С чего начинаем и на каком посту: пост сразу занят этой машиной (03.12.2026)
  let begin = chosen.has(state.mode) ? state.mode : [...chosen][0];
  const picked = Object.fromEntries(Object.entries(f.posts).map(([d, p]) => [d, p.best]));
  const where = h('div', {class: 'where'});
  const drawWhere = () => {
    const ways = f.directions.filter((d) => chosen.has(d.key) && f.posts[d.key]);
    if (!ways.some((d) => d.key === begin)) begin = ways.length ? ways[0].key : [...chosen][0];
    const rows = f.posts[begin] && chosen.has(begin) ? f.posts[begin].rows : [];
    where.replaceChildren(...(ways.length > 1 ? [h('label', {}, 'С чего начинаем'), h('div', {class: 'seg begin', role: 'group', 'aria-label': 'С чего начинаем'},
      ways.map((d) => h('button', {type: 'button', 'aria-pressed': String(d.key === begin), onclick: () => { begin = d.key; drawWhere(); }}, d.title)))] : []),
    ...(rows.length ? [h('label', {}, 'Пост'), h('div', {class: 'row posts-in'}, rows.map((p) => h('button', {type: 'button',
      class: 'post-in' + (p.free ? ' free' : ''), 'aria-pressed': String(p.post === picked[begin]), onclick: () => { picked[begin] = p.post; drawWhere(); }},
      h('b', {}, `Пост ${p.post}`), h('small', {}, p.free ? p.text : 'занят ' + p.text))))] : []));
  };
  drawWhere();
  form.append(where);
  const performers = new Set();
  if (f.people.length) {
    form.append(h('label', {}, 'Исполнители'), h('div', {class: 'row'}, f.people.map((p) =>
      h('label', {class: 'check'}, h('input', {type: 'checkbox', onchange: (e) => { if (e.target.checked) performers.add(p.id); else performers.delete(p.id); }}), p.name))),
    h('span', {class: 'hint'}, 'Кто будет делать шиномонтаж'));
  }
  const select = (options, value, label) => h('select', {class: 'field', 'aria-label': label},
    options.map(([k, t]) => h('option', {value: k, selected: k === value}, t)));
  const washClass = f.wash_classes.length ? select([['', '— выберите —'], ...f.wash_classes], f.wash_class, 'Класс для мойки') : null;
  if (washClass) form.append(h('label', {}, 'Класс для мойки'), washClass);
  const diameter = select([['', '— выберите —'], ...f.diameters.map((d) => [d, d])], f.diameter, 'Диаметр колеса');
  // Общие классы — спрашиваем один раз; раздельные — у мойки свой список выше
  const classLabel = washClass ? 'Класс для шиномонтажа' : 'Класс машины';
  const vehicle = select(f.vehicles, f.vehicle_type, classLabel);
  // «Колёса в сборе» в наряде ни на что не влияет — не спрашиваем (решение
  // владельца 02.12.2026); это знает запись и карточка машины
  form.append(h('label', {}, 'Диаметр'), diameter, h('label', {}, classLabel), vehicle);
  // Марка и модель — по желанию (02.12.2026): добавили — марка обязательна
  const brand = h('input', {class: 'field', value: f.brand || '', maxlength: 40, placeholder: 'Начните печатать: «то» или «той» — Toyota', 'aria-label': 'Марка'});
  const model = h('input', {class: 'field', value: f.model || '', maxlength: 60, placeholder: 'Выберите или впишите, можно по-русски — можно не писать', 'aria-label': 'Модель'});
  let brandOn = !!f.brand;
  // display:contents — поля встают в общую сетку окна, ровно под остальными
  const brandBox = h('div', {hidden: !brandOn, style: 'display:contents'},
    h('label', {}, 'Марка'), brand, h('label', {}, 'Модель'), model,
    brandOptions(brand, f.brands || [], f.brands_ru || {}), modelHints(brand, model));
  const brandLink = h('button', {type: 'button', class: 'link full', hidden: brandOn, style: 'justify-self:start',
    onclick: () => { brandOn = true; brandBox.hidden = false; brandLink.hidden = true; brand.focus(); }}, '+ Марка и модель');
  form.append(brandLink, brandBox);
  // Клиент: телефон — сразу проверяем, знаем ли; «Найти» — по имени, телефону, номеру
  let clientId = f.client.id;
  const phone = h('input', {class: 'field', inputmode: 'tel', value: f.client.phone, 'aria-label': 'Телефон клиента', placeholder: '+7…'});
  const name = h('input', {class: 'field', value: f.client.name, 'aria-label': 'Имя клиента', placeholder: 'Имя'});
  const status = h('span', {class: 'hint client-status'});
  const showClient = (c) => {
    clientId = c.id;
    if (c.id) { phone.value = c.phone; name.value = c.name; }
    status.textContent = c.status;
    status.classList.toggle('ok', c.known);
  };
  showClient(f.client);
  const lookup = async () => {
    const c = await act(() => api('GET', `/api/orders/client?phone=${enc(phone.value)}&plate=${enc(f.plate)}`));
    if (c) showClient(c);
  };
  phone.addEventListener('change', lookup);
  phone.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); lookup(); } });
  const query = h('input', {class: 'field', placeholder: 'Телефон, имя или номер машины', 'aria-label': 'Найти клиента'});
  const found = h('div', {class: 'pick-list small-list'});
  const searchRow = h('div', {class: 'full search-box', hidden: true},
    h('div', {class: 'row'}, query, h('button', {type: 'button', class: 'btn', onclick: () => doSearch()}, 'Найти')), found);
  const doSearch = async () => {
    const res = await act(() => api('GET', `/api/orders/clients?q=${enc(query.value)}&plate=${enc(f.plate)}`));
    if (!res) return;
    found.replaceChildren(...(res.rows.length ? res.rows.map((r) => h('button', {type: 'button', class: 'opt',
      onclick: async () => {
        const c = await act(() => api('GET', `/api/orders/clients/${r.id}?plate=${enc(f.plate)}`));
        if (c) { showClient(c); searchRow.hidden = true; }
      }}, h('span', {class: 'grow'}, h('b', {}, r.name), ' · ' + r.phone), h('span', {class: 'r muted small'}, r.plates)))
      : [h('p', {class: 'muted small', style: 'margin:0'}, res.state)]));
  };
  query.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); doSearch(); } });
  // «Старт» (01.12.2026): наряд без клиента — блока «Клиент» нет
  if (f.clients !== false) form.append(h('div', {class: 'full sep'}, h('b', {}, 'Клиент'),
    h('button', {type: 'button', class: 'btn sm', onclick: () => { searchRow.hidden = !searchRow.hidden; if (!searchRow.hidden) query.focus(); }}, 'Найти клиента')),
  searchRow, h('label', {}, 'Телефон'), phone, h('label', {}, 'Имя'), name, status);
  const submit = h('button', {type: 'submit', class: 'btn lg accent wide full'}, 'Создать наряд');
  form.append(submit);
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    submit.disabled = true;
    const res = await act(() => api('POST', '/api/orders/create', {plate: f.plate, directions: [...chosen],
      ...(f.posts[begin] && chosen.has(begin) ? {start: begin, post: picked[begin]} : {}),
      performers: [...performers], wash_class: washClass ? washClass.value : '', diameter: diameter.value,
      vehicle_type: vehicle.value, client_id: clientId, client_phone: phone.value,
      ...(brandOn ? {car_brand: brand.value, car_model: model.value} : {}),
      client_name: name.value, arrival_id: f.arrival ? f.arrival.id : null}));
    submit.disabled = false;
    if (!res) return;
    created = true;
    closeModal();
    $('plate').value = '';
    if (res.message) toast(res.message, true);
    state.orderId = res.id;
    if (!res.direction || res.direction === state.mode || chosen.has(state.mode)) await loadTabs();
    else { state.mode = res.direction; localSet('mode', state.mode); drawHeader(); loadTop(); await loadTabs(); }
  });
  win(`Новый наряд · ${f.plate}` + (f.arrival ? ' · с телефона' : ''), form, 'mid');
  // Курсор — туда, что спросят первым: у шиномонтажа диаметр, у мойки класс
  (chosen.has('tire') || !washClass ? diameter : washClass).focus();
  // Закрыли окно, не создав, — машина с телефона снимается
  if (f.arrival) onGone(() => { if (!created) api('POST', `/api/orders/arrivals/${f.arrival.id}/dismiss`, {}).catch(() => {}); });
}

$('createForm').addEventListener('submit', (e) => {
  e.preventDefault();
  const plate = $('plate').value.trim();
  hidePlates();
  if (!plate) { toast('Впишите номер машины', true); return; }
  createDialog(plate);
});

// Номер: подсказки из базы — сначала начинающиеся с набранного, потом остальные
let plateTimer = null;
let plateIndex = -1;
function hidePlates() { $('plateList').hidden = true; $('plate').setAttribute('aria-expanded', 'false'); plateIndex = -1; }
function pickPlate(plate) { $('plate').value = plate; hidePlates(); createDialog(plate); }
$('plate').addEventListener('input', () => {
  clearTimeout(plateTimer);
  plateTimer = setTimeout(async () => {
    const text = $('plate').value.trim();
    if (!text) { hidePlates(); return; }
    const data = await act(() => api('GET', `/api/orders/plates?q=${enc(text)}`));
    if (!data || $('plate').value.trim() !== text) return;
    const list = $('plateList');
    list.replaceChildren(...data.plates.slice(0, 30).map((p) => h('button', {type: 'button', role: 'option', tabindex: -1,
      onmousedown: (e) => { e.preventDefault(); pickPlate(p); }}, p)));
    list.hidden = !data.plates.length;
    $('plate').setAttribute('aria-expanded', String(!list.hidden));
    plateIndex = -1;
  }, 150);
});
$('plate').addEventListener('keydown', (e) => {
  const items = [...$('plateList').children];
  if ($('plateList').hidden || !items.length) return;
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault();
    plateIndex = (plateIndex + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
    items.forEach((b, i) => b.classList.toggle('on', i === plateIndex));
    items[plateIndex].scrollIntoView({block: 'nearest'});
  } else if (e.key === 'Enter' && plateIndex >= 0) {
    e.preventDefault();
    pickPlate(items[plateIndex].textContent);
  } else if (e.key === 'Escape') hidePlates();
});
$('plate').addEventListener('blur', () => setTimeout(hidePlates, 150));

$('qrBtn').addEventListener('click', async () => {
  const data = await act(() => api('GET', '/api/orders/phone-code'));
  if (!data) return;
  win('Телефон для съёмки машин', [qrBox(data.matrix, 240),
    h('p', {class: 'muted', style: 'margin:0'}, 'Наведите камеру телефона на код. На странице нажмите «Новая машина» и снимите машину так, '
      + 'чтобы был виден номер: он прочитается сам. После «Создать наряд» на телефоне здесь откроется окно наряда с номером и фото. '
      + `Код действует ${data.minutes} мин; подключать телефон нужно один раз.`),
    h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Закрыть')]);
});

// Машина с телефона: записан на сегодня — наряд по записи, иначе окно создания
let arrivalsBusy = false;
async function checkArrivals() {
  if (arrivalsBusy || !$('modal').hidden || document.hidden) return;
  arrivalsBusy = true;
  const data = await api('GET', '/api/orders/arrivals').catch(() => null);
  arrivalsBusy = false;
  if (!data || !data.arrivals.length || !$('modal').hidden) return;
  const first = data.arrivals[0];
  const res = await act(() => api('POST', `/api/orders/arrivals/${first.id}/open`, {}));
  if (!res) return;
  if (res.order_id) { toast(`Машина с телефона ${res.plate} — по записи, наряд открыт`); state.orderId = res.order_id; loadTabs(res.order_id); return; }
  createDialog(res.plate || first.plate, first.id);
}

$('timelineBtn').addEventListener('click', () => {
  window.open('/timeline#token=' + enc(TOKEN), 'rif-timeline', 'width=1400,height=720');
});
// Из окна графика: «открыть наряд»
window.addEventListener('message', (e) => {
  if (e.origin === location.origin && e.data && e.data.openOrder) openOrder(Number(e.data.openOrder));
});

// --- Запуск ----------------------------------------------------------------------
(async function start() {
  setupModal();
  if (!TOKEN) { toast('Откройте новый вид из программы', true); return; }
  const board = await act(() => api('GET', '/api/board'));
  if (board) {
    state.enabled = board.enabled.length ? board.enabled : ['tire'];
    if (!state.enabled.includes(state.mode)) state.mode = state.enabled[0];
    $('shiftInfo').textContent = board.shift_open ? 'Смена открыта' : 'Смена закрыта';
  }
  drawHeader();
  loadTop();
  await loadTabs(state.orderId);
  // Для снимков и ссылок: открыть окно сразу (#open=create-<номер>|pay|customer|custom|more|photos|wheels|shop|services|qr|cover|workers|who|group|ready|delete)
  const open = PARAMS.get('open');
  const o = state.order;
  if (open && open.startsWith('create-')) createDialog(open.slice(7));
  else if (open === 'qr') $('qrBtn').click();
  else if (o && open === 'pay') payDialog(o);
  else if (o && open === 'customer') pickCustomer(o);
  else if (o && open === 'custom') customDialog(o);
  else if (o && open === 'photos') photosDialog(o);
  else if (o && open === 'shop') shopPicker(o);
  else if (o && open === 'services') pickServices(o, o.directions.find((d) => d !== state.mode) || state.mode);
  else if (o && open === 'wheels') pickWheels(o, 'Ремонт жгутом', ['ПЛ'], 'ЗП');
  else if (o && open === 'cover' && o.cover) coverBig(o);
  else if (o && open === 'workers') pickWorkers(o, o.blocks[0]);
  else if (o && open === 'who') { const l = o.items.find((i) => i.who_edit); if (l) pickLineWho(o, l); }
  else if (o && open === 'group' && o.client) groupPopup(o);
  else if (o && open === 'ready') tellReady(o);
  else if (o && open === 'delete') deleteOrder(o);
  else if (o && open === 'more') { const m = document.querySelector('.o-menu'); if (m) m.hidden = false; }
  setInterval(() => { if ($('modal').hidden && state.orderId && !typing() && !document.hidden) openOrder(state.orderId); }, 30000);
  setInterval(() => { if (!document.hidden) loadTop(); }, 60000);
  setInterval(checkArrivals, 30000);
  setInterval(phoneNews, 3000);
  setTimeout(checkArrivals, 300);
})();
// Наряд завели или поменяли с телефона (03.12.2026) — обновить, но не мешать вводу
let phoneSeq = null;
async function phoneNews() {
  if (document.hidden) return;
  let news;
  try { news = await api('GET', '/api/orders/phone-news'); } catch (e) { return; }
  if (news.car) checkArrivals();
  if (phoneSeq === null) { phoneSeq = news.seq; return; }
  if (news.seq === phoneSeq || !$('modal').hidden || typing()) return;
  phoneSeq = news.seq;
  if (news.text) toast(news.text);
  loadTop();
  await loadTabs(state.orderId);
}
window.addEventListener('resize', () => {
  clearTimeout(state.navTimer);
  state.navTimer = setTimeout(() => { drawNav('Наряды', state.mode); fitStrip(null, state.stripMore); }, 150);
});
