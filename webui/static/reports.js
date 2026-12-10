// Раздел «Отчёты» в новом виде. Раскладка и действия — как в старом экране:
// период «С — По» (дни — это смены), Показать, Сохранить в Excel, Отправить
// в Telegram; подразделы Сводка, По нарядам, По мастерам, Контроль,
// Нормативы времени. Считает программа, здесь только показ.
'use strict';

const TABS = ['summary', 'orders', 'masters', 'control', 'norms'];
const rp = {enabled: ['tire'], mode: PARAMS.get('mode') || localGet('mode') || 'tire',
  tab: TABS.includes(PARAMS.get('tab')) ? PARAMS.get('tab') : (TABS.includes(localGet('rp.tab')) ? localGet('rp.tab') : 'summary'),
  orders: [], loading: 0};

// Деньги: копейки — только когда они есть (в старом экране было «1234.50 ₽»)
function rub(v) {
  let n = Number(v) || 0;
  if (Math.abs(n) < 0.005) n = 0;
  const whole = Math.abs(n - Math.round(n)) < 0.005;
  const text = Math.abs(n).toLocaleString('ru-RU', {minimumFractionDigits: whole ? 0 : 2, maximumFractionDigits: whole ? 0 : 2});
  return (n < 0 ? '−' : '') + text + ' ₽';
}
const dash = (v, text) => (Number(v) ? text : '—');

// --- Шапка ------------------------------------------------------------------------
function drawHeader() {
  drawMode(rp.enabled, rp.mode, (d) => { rp.mode = d; drawHeader(); });
  drawNav('Отчёты', rp.mode);
}

// --- Период ---------------------------------------------------------------------------
function period() { return {from: $('dateFrom').value, to: $('dateTo').value}; }
function query() { const p = period(); return `from=${encodeURIComponent(p.from)}&to=${encodeURIComponent(p.to)}`; }

$('periodForm').addEventListener('submit', (e) => { e.preventDefault(); load(); });

// --- Подразделы -----------------------------------------------------------------------
function showTab(tab) {
  rp.tab = tab;
  localSet('rp.tab', tab);
  for (const b of $('tabs').querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.tab === tab));
  for (const t of TABS) $('page-' + t).hidden = t !== tab;
  // Отчёт считается заново при переключении: период мог поменяться
  load();
}
$('tabs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) showTab(b.dataset.tab); });

async function load() {
  if (!$('dateFrom').value || !$('dateTo').value) return toast('Укажите даты «С» и «По»', true);
  const tab = rp.tab;
  const ticket = ++rp.loading;
  const data = await act(() => api('GET', `/api/reports/${tab}?${query()}`));
  if (!data || ticket !== rp.loading) return;
  ({summary: drawSummary, orders: drawOrders, masters: drawMasters, control: drawControl, norms: drawNorms})[tab](data);
}

const cell = (text, cls) => h('td', {class: cls || null}, text);
const num = (text) => cell(text, 'num');
function fill(rowsId, emptyId, rows) {
  $(rowsId).replaceChildren(...rows);
  $(emptyId).hidden = rows.length > 0;
}

function drawSummary(s) {
  $('stCars').textContent = String(s.cars);
  $('stServices').textContent = String(s.services_count);
  $('stAvg').textContent = rub(s.average_check);
  $('stRevenue').textContent = rub(s.revenue);
  $('stMargin').textContent = rub(s.profit);
  // Возвраты и гарантию — только когда они есть, чтобы не забивать карточку нулями
  // Расходники нарядов — не расход: расход — их закупка ордером (10.12.2026)
  const parts = [`зарплата ${rub(s.salary)}`];
  if (s.partners) parts.push(`партнёрам ${rub(s.partners)}`);
  if (s.fees) parts.push(`комиссия банка ${rub(s.fees)}`);
  for (const e of s.expenses) parts.push(`${e.name.toLowerCase()} ${rub(e.amount)}`);
  for (const e of s.income) parts.push(`+ ${e.name.toLowerCase()} ${rub(e.amount)}`);
  if (s.refunds) parts.push(`возвраты ${rub(s.refunds)}`);
  if (s.warranty) parts.push(`гарантийных: ${s.warranty}`);
  $('stMarginDetail').replaceChildren(...parts.map((p) => h('span', {}, p)));
  // Выручка по способам оплаты (02.12.2026)
  const ways = s.payments || [];
  $('stRevenueDetail').replaceChildren(...(ways.length > 1 || (ways[0] && ways[0].name !== 'Наличные')
    ? ways.map((w) => h('span', {}, `${w.name.toLowerCase()} ${rub(w.amount)}`)) : []));
  fill('servicesRows', 'servicesEmpty', s.services.map((r) => h('tr', {},
    cell(r.name, 'wrap'), num(String(r.count)), num(rub(r.revenue)), num(rub(r.consumables)), num(rub(r.margin)))));
}

function drawOrders(d) {
  rp.orders = d.rows;
  $('ordersTotal').textContent = `Нарядов: ${d.count} · Сумма: ${rub(d.sum)} · Маржа: ${rub(d.margin)}`;
  fill('ordersRows', 'ordersEmpty', d.rows.map((o) => h('tr', {tabindex: '0', title: 'Состав наряда и разбивка зарплаты',
    onclick: () => orderDetails(o), onkeydown: (e) => { if (e.key === 'Enter') orderDetails(o); }},
  cell(o.created), cell(o.paid),
  h('td', {}, h('b', {}, String(o.id)), o.marks.length ? h('span', {class: 'rp-mark'}, o.marks.join(', ')) : null),
  cell(o.plate, 'rp-plate'), cell(o.client || '—', 'wrap rp-client'), num(String(o.services_count)),
  num(rub(o.net)), num(o.discount > 0 ? rub(o.discount) : '—'), num(dash(o.consumables, rub(o.consumables))),
  num(rub(o.salary_total)), num(rub(o.margin)), cell(o.payment, 'wrap rp-pay'))));
}

function drawMasters(d) {
  fill('mastersRows', 'mastersEmpty', d.rows.map((m) => h('tr', {},
    cell(m.name, 'wrap'), num(String(m.orders)), num(rub(m.revenue)), num(rub(m.average_check)), num(rub(m.salary)),
    num(m.warranty ? String(m.warranty) : '—'))));
}

function drawControl(d) {
  const n = d.rows.length;
  $('controlTitle').textContent = 'Контроль за период — ' + (n ? `замечаний: ${n}` : 'замечаний нет');
  fill('controlRows', 'controlEmpty', d.rows.map((r) => {
    const amount = r.what.startsWith('Скидка') ? '−' + rub(Math.abs(r.amount)) : rub(Math.abs(r.amount));
    return h('tr', {}, cell(r.what, 'tone-' + r.tone), cell(r.where), num(amount), cell(r.detail || '—', 'wrap'));
  }));
}

function drawNorms(d) {
  fill('normsRows', 'normsEmpty', d.rows.map((r) => h('tr', {},
    cell(r.service, 'wrap'), num(String(r.planned)), num(String(r.actual)),
    num(r.difference > 0 ? `+${r.difference}` : String(r.difference)), num(String(r.measurements)))));
}

// --- Окно наряда: состав, зарплата мастеров, итоги ----------------------------------
function orderDetails(o) {
  const client = [o.client || 'клиент не указан', o.phone].filter(Boolean).join(' · ');
  const when = `создан ${o.created} · пробит ${o.paid}` + (o.spent ? ` (${o.spent})` : '') + ` · ${o.payment}`;
  const items = h('div', {class: 'rp-mscroll'}, h('table', {class: 'table rp-mtable'},
    h('thead', {}, h('tr', {}, h('th', {}, 'Услуга'), h('th', {class: 'num'}, 'Кол-во'), h('th', {class: 'num'}, 'Цена'),
      h('th', {class: 'num'}, 'Скидка'), h('th', {class: 'num'}, 'Итого'), h('th', {class: 'num'}, 'Расходники'))),
    h('tbody', {}, o.items.map((i) => h('tr', {}, cell(i.name, 'wrap'), num(String(i.quantity)), num(rub(i.price)),
      num(`${i.discount_percent}%`), num(rub(i.total)), num(rub(i.consumables)))))));
  const salaries = o.salaries.length
    ? h('dl', {class: 'kv'}, o.salaries.map((s) => [h('dt', {}, s.name), h('dd', {class: 'num'}, rub(s.amount))]))
    : h('p', {class: 'muted rp-p'}, 'Начислений нет');
  const totals = [['Сумма без скидки', o.full_price], ['Скидка', -o.discount], ['К оплате', o.total, true]];
  if (o.refunded) totals.push(['Возврат', -o.refunded]);
  if (o.partners) totals.push(['Отдали партнёру', -o.partners]);
  totals.push(['Зарплата', -o.salary_total], ['Прибыль с наряда', o.margin, true]);
  const sum = h('div', {class: 'rp-sum'}, totals.map(([t, v, bold]) => h('div', {class: 'rp-sumrow' + (bold ? ' b' : '')},
    h('span', {}, t), h('span', {}, rub(v)))));
  $('modalBox').classList.add('rp-wide');
  openModal(`Наряд №${o.id} · ${o.plate}`, [
    h('p', {class: 'muted rp-p'}, client, h('br'), when),
    o.marks.length ? h('div', {class: 'banner warn'}, 'Отметка: ' + o.marks.join(', ')) : null,
    h('h3', {class: 'rp-h3'}, 'Услуги'), items,
    h('h3', {class: 'rp-h3'}, 'Зарплата мастеров'), salaries, sum,
    h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Закрыть')]);
}
// Простое окно «да / нет» — обычной ширины
const plainModal = () => $('modalBox').classList.remove('rp-wide');

// --- Выгрузка ---------------------------------------------------------------------------
function status(text, tone) {
  const el = $('sendStatus');
  el.textContent = text;
  el.className = 'rp-status' + (tone ? ' tone-' + tone : '');
}

$('excelBtn').addEventListener('click', async () => {
  const data = await act(() => api('POST', '/api/reports/export', {section: rp.tab, ...period()}));
  if (!data) return;
  // Путь длинный — переносится по любому месту, не вылезает за окно
  const folder = data.path.slice(0, data.path.length - data.file.length).replace(/[\\/]$/, '');
  plainModal();
  openModal('Отчёт сохранён', [
    h('p', {class: 'rp-p'}, h('b', {class: 'rp-path'}, data.file)),
    h('p', {class: 'rp-p muted rp-path'}, 'Папка: ' + folder),
    h('p', {class: 'rp-p'}, 'Открыть его сейчас?'),
    h('div', {class: 'acts2'},
      h('button', {type: 'button', class: 'btn lg', onclick: closeModal}, 'Нет'),
      h('button', {type: 'button', class: 'btn lg accent', onclick: async () => {
        closeModal();
        await act(() => api('POST', `/api/reports/export/${data.id}/open`, {}));
      }}, 'Открыть'))]);
});

$('tgBtn').addEventListener('click', async () => {
  const button = $('tgBtn');
  button.disabled = true;
  status('Отправляем…');
  try {
    const data = await act(() => api('POST', '/api/reports/telegram', {section: rp.tab, ...period()}));
    if (!data) { status(''); return; }
    if (!data.configured) {
      status('');
      plainModal();
      openModal('Telegram не настроен', [
        h('p', {class: 'rp-p'}, 'Укажите бота и получателей: «Настройки» → «Telegram». После этого отчёт можно будет отправить отсюда.'),
        h('button', {type: 'button', class: 'btn lg wide', onclick: closeModal}, 'Понятно')]);
      return;
    }
    status(data.message, data.ok ? 'free' : 'late');
  } finally {
    button.disabled = false;
  }
});

// --- Запуск -----------------------------------------------------------------------------
async function start() {
  setupModal();
  const dates = await act(() => api('GET', '/api/reports/period'));
  if (dates) { $('dateFrom').value = PARAMS.get('from') || dates.from; $('dateTo').value = PARAMS.get('to') || dates.to; }
  const board = await act(() => api('GET', '/api/board'));
  if (board) {
    rp.enabled = board.enabled.length ? board.enabled : ['tire'];
    if (!rp.enabled.includes(rp.mode)) rp.mode = rp.enabled[0];
  }
  drawHeader();
  showTab(rp.tab);
}
let resizeTimer = null;
window.addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => drawNav('Отчёты', rp.mode), 150); });
start();
