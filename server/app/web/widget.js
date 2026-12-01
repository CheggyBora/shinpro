/*
 * Кнопка «Записаться онлайн» для сайта шиномонтажа (30.11.2026).
 *
 * Вставляется на любой сайт одной строкой (её даёт дашборд → «Запуск»):
 *   <script src="https://koleso.ДОМЕН/z/widget.js" data-shop="koleso" async></script>
 *
 * Внизу справа появляется кнопка; нажали — поверх сайта открывается окно
 * с записью. На телефоне окно на весь экран. Сайт ничего не знает о
 * клиенте: запись идёт прямо на наш сервер, в программу цеха.
 * Атрибуты: data-text — надпись на кнопке, data-color — её цвет,
 * data-position="left" — слева. Своя кнопка на сайте: любой элемент с
 * классом «zapis-online» тоже открывает окно.
 */
(function () {
  var me = document.currentScript;
  if (!me || window.__zapisOnline) return;
  window.__zapisOnline = true;
  var base = me.src.replace(/\/z\/widget\.js.*$/, '');
  var shop = me.getAttribute('data-shop') || '';
  var text = me.getAttribute('data-text') || 'Записаться онлайн';
  var color = me.getAttribute('data-color') || '#2563eb';
  var left = me.getAttribute('data-position') === 'left';
  var url = base + '/z' + (shop ? '/' + encodeURIComponent(shop) : '') + '?embed=1';

  var overlay = null;

  function close() {
    if (overlay) { overlay.remove(); overlay = null; document.documentElement.style.overflow = ''; }
  }

  function open(e) {
    if (e) e.preventDefault();
    if (overlay) return;
    overlay = document.createElement('div');
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-label', text);
    overlay.style.cssText = 'position:fixed;inset:0;z-index:2147483646;background:rgba(15,23,42,.55);' +
      'display:flex;align-items:center;justify-content:center';
    var box = document.createElement('div');
    var phone = window.innerWidth < 640;
    box.style.cssText = 'position:relative;background:#fff;overflow:hidden;box-shadow:0 20px 60px rgba(0,0,0,.35);' +
      (phone ? 'width:100%;height:100%;border-radius:0' : 'width:440px;max-width:94vw;height:720px;max-height:92vh;border-radius:16px');
    var frame = document.createElement('iframe');
    frame.src = url;
    frame.title = text;
    frame.setAttribute('allow', 'clipboard-write');
    frame.style.cssText = 'border:0;width:100%;height:100%;display:block';
    var x = document.createElement('button');
    x.type = 'button';
    x.setAttribute('aria-label', 'Закрыть');
    x.textContent = '×';
    x.style.cssText = 'position:absolute;top:8px;right:8px;width:36px;height:36px;border-radius:18px;border:0;' +
      'background:rgba(255,255,255,.92);color:#0f172a;font:24px/36px sans-serif;cursor:pointer;z-index:1;box-shadow:0 1px 4px rgba(0,0,0,.25)';
    x.onclick = close;
    // Окно не открылось (старый браузер, запрет сайта) — откроем страницу записи
    var fallback = document.createElement('a');
    fallback.href = url.replace('?embed=1', '');
    fallback.target = '_blank';
    fallback.rel = 'noopener';
    fallback.textContent = 'Не открывается? Запись в новой вкладке';
    fallback.style.cssText = 'position:absolute;bottom:6px;left:0;right:0;text-align:center;font:12px sans-serif;' +
      'color:#64748b;pointer-events:auto';
    box.append(frame, x, fallback);
    overlay.append(box);
    overlay.addEventListener('click', function (ev) { if (ev.target === overlay) close(); });
    document.addEventListener('keydown', function esc(ev) {
      if (ev.key === 'Escape') { close(); document.removeEventListener('keydown', esc); }
    });
    document.documentElement.style.overflow = 'hidden';
    document.body.append(overlay);
  }

  function ready() {
    var button = document.createElement('button');
    button.type = 'button';
    button.textContent = text;
    button.style.cssText = 'position:fixed;bottom:20px;' + (left ? 'left' : 'right') + ':20px;z-index:2147483645;' +
      'background:' + color + ';color:#fff;border:0;border-radius:28px;padding:15px 22px;' +
      'font:600 16px/1.2 system-ui,-apple-system,Segoe UI,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.25);cursor:pointer';
    button.onclick = open;
    document.body.append(button);
    document.addEventListener('click', function (ev) {
      var el = ev.target && ev.target.closest && ev.target.closest('.zapis-online');
      if (el) open(ev);
    });
  }

  if (document.body) ready(); else document.addEventListener('DOMContentLoaded', ready);
})();
