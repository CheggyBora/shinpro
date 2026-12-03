// Окно «График постов» (макет согласован 28.11.2026). Рисует graph.js.
'use strict';

const LANES = {all: 'Все', tire: 'Шиномонтаж', wash: 'Мойка'};
const tl = {day: null, lane: localGet('tl.lane') || 'all', data: null};

function drawLanes(lanes) {
  const seg = $('lanes');
  seg.hidden = lanes.length < 2;
  if (!lanes.includes(tl.lane)) tl.lane = 'all';
  seg.replaceChildren(...['all', ...lanes].map((key) => h('button', {type: 'button', 'aria-pressed': String(tl.lane === key),
    onclick: () => { tl.lane = key; localSet('tl.lane', key); draw(); }}, LANES[key])));
}

function draw() {
  drawLanes(tl.data.lanes);
  drawGraph($('board'), tl.data, {lane: tl.lane, onCard: (card) => {
    if (card.order_id) openOrder(card.order_id);
    else toast('Это запись — наряд появится, когда машина приедет');
  }});
  $('nowText').textContent = tl.data.today ? `сейчас ${tl.data.now_text}` : '';
  $('day').value = tl.data.day;
}

async function load(day) {
  const data = await act(() => api('GET', '/api/timeline' + (day ? `?day=${day}` : '')));
  if (!data) return;
  tl.data = data;
  tl.day = data.day;
  draw();
}

// Нажали на машину — наряд открывается в окне «Наряды»
function openOrder(id) {
  if (window.opener && !window.opener.closed) {
    window.opener.postMessage({openOrder: id}, location.origin);
    window.opener.focus();
  } else {
    location.href = `/orders#token=${encodeURIComponent(TOKEN)}&order=${id}`;
  }
}

$('prevDay').addEventListener('click', () => load(addDays(tl.day, -1)));
$('nextDay').addEventListener('click', () => load(addDays(tl.day, 1)));
$('todayBtn').addEventListener('click', () => load(null));
$('day').addEventListener('change', (e) => { if (e.target.value) load(e.target.value); });
// Заболел, ремонт — пост закрывают прямо отсюда (03.12.2026)
$('postsBtn').addEventListener('click', () => postsWindow(() => load(tl.day)));
setupModal();

(function start() {
  if (!TOKEN) { toast('Откройте график из программы', true); return; }
  load(PARAMS.get('day'));
  // Раз в минуту — свежие отрезки (на выбранном дне)
  setInterval(() => load(tl.day), 60000);
})();
window.addEventListener('resize', () => { clearTimeout(tl.resize); tl.resize = setTimeout(() => tl.data && draw(), 150); });
