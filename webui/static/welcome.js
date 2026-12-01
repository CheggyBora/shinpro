// Первый запуск программы: код → ПИН → прайс → готово (30.11.2026)
'use strict';

const steps = ['s1', 's2', 's3', 's4'];
let info = null;
let offline = false;
let asked = '';

function showStep(id) { for (const s of steps) $(s).hidden = s !== id; }
function err(id, text) { $(id).textContent = text || ''; }
const digits = () => $('code').value.replace(/\D/g, '').slice(0, 8);

async function start() {
  try { info = await api('GET', '/api/welcome'); } catch (e) { err('e1', e.message); showStep('s1'); return; }
  if (!info.pending) { goOrders(); return; }
  if (!info.connected) showStep('s1');
  else if (info.pin_default) showStep('s2');
  else showStep('s3');
}

function goOrders() { location.href = `/orders#token=${encodeURIComponent(TOKEN)}`; }

// --- 1. Код ---------------------------------------------------------------
$('code').addEventListener('input', async () => {
  const code = digits();
  $('code').value = code.length > 4 ? code.slice(0, 4) + ' ' + code.slice(4) : code;
  err('e1'); $('found').hidden = true; $('go1').disabled = true;
  if (code.length !== 8 || code === asked) return;
  asked = code;
  try {
    const found = await api('POST', '/api/welcome/check', {code});
    if (digits() !== code) return;
    $('found').textContent = `Найдено: ${found.account}` + (found.shop && found.shop !== found.account ? ` — точка ${qn(found.shop)}` : '');
    $('found').hidden = false; $('go1').disabled = false;
  } catch (e) { asked = ''; err('e1', e.message); }
});

$('s1').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('go1').disabled = true; err('e1');
  try {
    await api('POST', '/api/welcome/connect', {code: digits()});
    offline = false;
    showStep('s2'); $('pin').focus();
  } catch (x) { err('e1', x.message); $('go1').disabled = false; }
});

$('offline').addEventListener('click', () => {
  if (!confirm('Работать без сервера? Онлайн-запись, дашборд и кабинеты не подключатся, программа будет как бесплатный «Старт». Подключить можно позже в настройках.')) return;
  offline = true; showStep('s2'); $('pin').focus();
});

// --- 2. ПИН ---------------------------------------------------------------
$('s2').addEventListener('submit', async (e) => {
  e.preventDefault(); err('e2');
  try {
    await api('POST', '/api/welcome/pin', {pin: $('pin').value, again: $('pin2').value});
    showStep('s3');
  } catch (x) { err('e2', x.message); }
});

// --- 3. Прайс -------------------------------------------------------------
for (const button of document.querySelectorAll('[data-price]')) {
  button.addEventListener('click', async () => {
    err('e3');
    try {
      await api('POST', '/api/welcome/price', {choice: button.dataset.price});
      await finish();
    } catch (x) { err('e3', x.message); }
  });
}

// --- 4. Готово ------------------------------------------------------------
function qrCanvas(matrix, px) {
  const n = matrix.length;
  const cell = Math.max(2, Math.floor(px / n));
  const canvas = h('canvas', {width: n * cell, height: n * cell, role: 'img', 'aria-label': 'QR-код записи'});
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, n * cell, n * cell);
  ctx.fillStyle = '#000000';
  matrix.forEach((row, y) => { for (let x = 0; x < row.length; x++) if (row[x] === '1') ctx.fillRect(x * cell, y * cell, cell, cell); });
  return canvas;
}

async function finish() {
  const done = await api('POST', '/api/welcome/finish', {});
  const a = done.answer || {};
  const rows = [];
  if (a.account) rows.push(h('b', {}, 'Организация'), h('span', {}, a.account + (a.shop && a.shop !== a.account ? ` — точка ${qn(a.shop)}` : '')));
  if (a.admin_url) rows.push(h('b', {}, 'Дашборд'), h('span', {}, a.admin_url + (a.owner_phone ? ` — вход по номеру ${a.owner_phone}, код придёт звонком` : '')));
  if (a.lk_url) rows.push(h('b', {}, 'Запись клиентов'), h('span', {}, a.lk_url));
  $('places').replaceChildren(...rows);
  if (done.qr) { $('qrBox').replaceChildren(qrCanvas(done.qr, 180)); $('qr').hidden = false; }
  $('liteNote').hidden = !(offline || !a.account);
  showStep('s4');
}

$('start').addEventListener('click', goOrders);
$('themeBtn').addEventListener('click', toggleTheme);
start();
