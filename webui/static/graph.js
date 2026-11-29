// График постов с часами (согласован 27–28.11.2026): посты строками, часы
// сверху, машины — карточками на своих отрезках. Один на «График постов» и
// на запись мойки. Стили — timeline.css.
'use strict';

function pct(v) { return (v * 100).toFixed(3) + '%'; }

function iso(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
function addDays(text, days) {
  const d = new Date((text || iso(new Date())) + 'T12:00:00');
  d.setDate(d.getDate() + days);
  return iso(d);
}

// Машины, которые по времени наезжают друг на друга (запись и ждущая в
// очереди, например), — на одном посту друг под другом, не внахлёст
// minWidth — доля дорожки, не уже которой рисуем карточку (чтобы номер читался)
function stackCards(cards, minWidth) {
  const ends = [];
  const sorted = [...cards].sort((a, b) => a.left - b.left);
  for (const card of sorted) {
    card.shown = Math.max(card.width, minWidth || 0);
    let lane = ends.findIndex((end) => card.left >= end - 1e-6);
    if (lane < 0) { lane = ends.length; ends.push(0); }
    ends[lane] = card.left + card.shown;
    card.sub = lane;
  }
  return Math.max(1, ends.length);
}

function graphCard(card, opts) {
  const strip = h('div', {class: 'strip'});
  const total = card.segments.reduce((s, x) => s + (x.minutes || 0), 0) + (card.late || 0);
  for (const seg of card.segments) {
    // Название куска убирается ниже, если не влезает
    strip.append(h('i', {style: `flex:${seg.minutes || 1};background:${seg.color}`, title: `${seg.short} · ${seg.minutes} мин`},
      seg.short ? h('span', {class: 'nm'}, seg.short) : null, String(seg.minutes || '')));
  }
  if (card.late) strip.append(h('i', {class: 'over', style: `flex:${card.late}`, title: `опаздывает на ${card.late} мин`}));
  // Две строки: номер — крупно, ниже кто делает и до скольки
  const cut = card.caption.indexOf(' · ');
  let plate = cut < 0 ? card.caption : card.caption.slice(0, cut);
  let rest = cut < 0 ? '' : card.caption.slice(cut + 3);
  // Запись: «14:00 А100АА77 · седан» → номер, ниже «запись 14:00 · седан»
  const booked = card.kind === 'booking' && /^\d\d:\d\d /.test(plate);
  if (booked) {
    rest = 'запись ' + plate.slice(0, 5) + (rest ? ' · ' + rest : '');
    plate = plate.slice(6);
  }
  return h('button', {type: 'button', class: 'tl-card ' + card.state + (card.late ? ' late' : ''),
    title: card.caption + (total ? ` · ${total} мин` : ''),
    style: `left:${pct(card.left)};width:${pct(card.shown || card.width)}` + (card.subs > 1
      ? `;top:calc(7px + ${card.sub} * var(--sub-h));bottom:auto;height:calc(var(--sub-h) - 6px)` : ''),
    onclick: (e) => { e.stopPropagation(); if (opts.onCard) opts.onCard(card); }},
  h('span', {class: 'cap'}, plate), rest ? h('span', {class: 'cap2'}, rest) : null, strip);
}

// board — элемент .card.tl-board; opts: lane ('all'|'tire'|'wash'), onCard(card),
// onEmpty(post, minutesOfDay) — щелчок по пустому месту дорожки
function drawGraph(board, data, opts) {
  opts = opts || {};
  if (!board.graph) {
    const axis = h('div', {class: 'tl-axis'});
    const rows = h('div', {});
    const line = h('div', {class: 'tl-now', hidden: true});
    const content = h('div', {class: 'tl-content'},
      h('div', {class: 'tl-hours'}, h('div', {class: 'tl-corner'}), axis), rows, line);
    const scroll = h('div', {class: 'tl-scroll'}, content);
    board.replaceChildren(scroll);
    board.graph = {axis, rows, line, content, scroll, day: null};
  }
  const g = board.graph;
  g.axis.replaceChildren(...data.hours.map((hr, i) => h('span', {class: i === 0 ? 'first' : null, style: `left:${pct(hr.left)}`}, hr.label)));
  const lane = opts.lane || 'all';
  // Ширина дорожки в точках — чтобы короткая карточка была не уже номера
  const css = getComputedStyle(board);
  const labPx = parseFloat(css.getPropertyValue('--lab')) || 180;
  const hourPx = parseFloat(css.getPropertyValue('--hw')) || 130;
  const trackPx = Math.max(board.clientWidth - labPx, data.hours.length * hourPx);
  const minWidth = trackPx > 0 ? 92 / trackPx : 0;
  const posts = data.posts.filter((p) => lane === 'all' || p.lane === lane);
  const rows = posts.map((post) => {
    const blocked = Boolean(post.blocked);
    const track = h('div', {class: 'tl-trk' + (blocked ? ' blocked' : '') + (opts.onEmpty && !blocked ? ' pick' : '')});
    if (blocked && !post.cards.length) track.append(h('span', {class: 'why'}, `Закрыт на весь день · ${post.blocked}`));
    else {
      for (const hr of data.hours) track.append(h('i', {class: 'grid', style: `left:${pct(hr.left)}`}));
      const subs = stackCards(post.cards, minWidth);
      for (const card of post.cards) { card.subs = subs; track.append(graphCard(card, opts)); }
      if (subs > 1) track.dataset.subs = subs;
    }
    if (opts.onEmpty && !blocked) track.addEventListener('click', (e) => {
      if (e.target !== track && !e.target.classList.contains('grid')) return;
      const box = track.getBoundingClientRect();
      const share = Math.max(0, Math.min(1, (e.clientX - box.left) / box.width));
      const minutes = Math.round((data.axis_start + share * data.axis_span) / 15) * 15;
      opts.onEmpty(post, Math.min(24 * 60 - 15, minutes));
    });
    const subs = Number(track.dataset.subs || 1);
    return h('div', {class: `tl-row ${post.lane}` + (blocked ? ' blocked' : ''),
      style: subs > 1 ? `height:calc(${subs} * var(--sub-h) + 8px)` : null},
      h('div', {class: 'tl-lab'}, h('b', {}, post.title), h('span', {class: post.tone}, post.status)), track);
  });
  g.rows.replaceChildren(...(rows.length ? rows : [h('p', {class: 'tl-empty'}, 'Постов нет — их число задаётся в настройках')]));
  g.content.style.setProperty('--hours', String(Math.max(1, data.hours.length)));
  g.line.hidden = data.now === null || data.now === undefined;
  if (!g.line.hidden) g.line.style.left = `calc(var(--lab) + (100% - var(--lab)) * ${data.now})`;
  // Первый показ дня: «сейчас» — в левой трети видимой части
  if (g.day !== data.day) {
    g.day = data.day;
    const lab = g.rows.querySelector('.tl-lab');
    const labWidth = lab ? lab.offsetWidth : 0;
    const track = g.content.offsetWidth - labWidth;
    g.scroll.scrollLeft = data.now === null || data.now === undefined ? 0
      : Math.max(0, data.now * track - (g.scroll.clientWidth - labWidth) / 3);
  }
  // Название куска полосы — только если влезает целиком
  for (const nm of g.rows.querySelectorAll('.strip .nm')) {
    const piece = nm.parentElement;
    if (piece.scrollWidth > piece.clientWidth) nm.remove();
  }
  // Вторая строка не влезает — убираем начало (имя), время в конце важнее
  for (const cap of g.rows.querySelectorAll('.cap2')) {
    while (cap.scrollWidth > cap.clientWidth && cap.textContent.includes(' · '))
      cap.textContent = cap.textContent.slice(cap.textContent.indexOf(' · ') + 3);
  }
}
