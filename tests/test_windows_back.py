"""
Окна программы: закрыл — вернулся туда, откуда открыл (решение владельца
03.12.2026: «все переходы, закрытия, возвраты в предыдущее меню — чётко»).
Настоящий браузер (невидимый Edge), настоящие нажатия мышью:

  · крестик, Esc и «Отмена» делают одно и то же — шаг назад;
  · «Нет» в вопросе возвращает окно со всем, что в нём вписано;
  · программа отказала после «Да» — окно тоже возвращается;
  · щелчок мимо не закрывает окно, в котором уже что-то вписали;
  · задача, работа партнёра и машина из наряда открываются поверх наряда.
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'site_shots'))
from _setup import check, finish  # noqa: E402

try:
    import cdp
    ready = any(os.path.exists(p) for p in cdp.EDGE)
except ImportError:
    ready = False
if not ready:
    check('Edge не найден — проверка окон пропущена', True)
    finish()

import demo_program  # noqa: E402


def seed(db, ctx):
    from services.calendar_service import CalendarService
    from services.partner_service import PartnerService
    partner = CalendarService(db).save_counterparty(None, name='Сварка Север', direction='tire')
    PartnerService(db).create_job(partner.uid, 'Сварка диска', 3000, 2000, order_id=ctx['order'])
    db.commit()


base, token = demo_program.start('windows', [seed])
b = cdp.Browser(1440, 900, 1)
# Самая верхняя страница: окно другого раздела открыто рамкой поверх этой
DOC = '''(() => { let d = document; for (;;) { const f = [...d.querySelectorAll('.frame-back iframe')].pop();
  if (!f || !f.contentDocument || !f.contentDocument.body) return d; d = f.contentDocument; } })()'''


def page(path, extra=''):
    b.go('about:blank', 0.1)
    b.go(f'{base}/{path}#token={token}{extra}', 1.5)


def title():
    return b.js(f'''(() => {{ const d = {DOC}; const m = d.getElementById('modal'), c = d.getElementById('cardBack');
      if (m && !m.hidden) return d.getElementById('modalTitle').textContent;
      return c && !c.hidden ? 'карточка' : d === document ? '' : 'рамка'; }})()''')


def shows(expected, seconds=6):
    """Дождаться окна с таким началом заголовка ('' — окон нет)."""
    end = time.time() + seconds
    while time.time() < end:
        now = title()
        if now.startswith(expected) if expected else now == '':
            return True
        time.sleep(0.1)
    return False


def click(what, times=1):
    end = time.time() + 5
    while True:
        at = b.js(f'''(() => {{ const d = {DOC}; const t = {json.dumps(what)}; const m = d.getElementById('modal');
          const root = m && !m.hidden ? m : d; let el = null;
          try {{ el = [...root.querySelectorAll(t)].find((x) => x.getClientRects().length); }} catch (e) {{}}
          el = el || [...root.querySelectorAll('button')].find((x) => x.getClientRects().length && x.textContent.trim() === t);
          if (!el) return null;
          el.scrollIntoView({{block: 'center'}}); const r = el.getBoundingClientRect();
          return [r.left + r.width / 2, r.top + r.height / 2]; }})()''')
        if at:
            break
        if time.time() > end:
            raise RuntimeError(f'Нет на экране: {what} (окно «{title()}»)')
        time.sleep(0.1)
    mouse(*at, times=times)


def mouse(x, y, times=1):
    for n in range(1, times + 1):
        for kind in ('mousePressed', 'mouseReleased'):
            b.send('Input.dispatchMouseEvent', {'type': kind, 'x': x, 'y': y, 'button': 'left', 'clickCount': n})
    time.sleep(0.15)


def esc():
    for kind in ('keyDown', 'keyUp'):
        b.send('Input.dispatchKeyEvent', {'type': kind, 'key': 'Escape', 'code': 'Escape', 'windowsVirtualKeyCode': 27})


try:
    print('=== Вложенные окна: шаг назад ===')
    page('staff')
    click('#payoutBtn')
    shows('Выдача зарплаты')
    click('История выплат')
    shows('История выплат')
    click('#modalClose')
    check('крестик в истории — обратно к выдаче зарплаты', shows('Выдача зарплаты'), title())
    esc()
    check('Esc в первом окне — закрыть совсем', shows(''), title())
    click('#rolesBtn')
    shows('Категории сотрудников')
    click('Добавить')
    shows('Новая категория')
    esc()
    check('Esc в новой категории — обратно к категориям', shows('Категории сотрудников'), title())
    click('Удалить')
    shows('Удалить категорию')
    click('Нет')
    check('«Нет» — обратно к категориям', shows('Категории сотрудников'), title())
    click('#modalClose')
    shows('')

    print('=== Посты: закрыть пост ===')
    page('timeline')
    click('#postsBtn')
    shows('Посты')
    click('Закрыть')
    shows('Шиномонтаж: закрыть пост')
    click('#modalClose')
    check('передумали — обратно к списку постов', shows('Посты'), title())
    click('Готово')
    shows('')

    print('=== Вписанное не пропадает ===')
    page('staff')
    click('#people tr')
    click('[data-do=name]')
    shows('Имя сотрудника')
    b.send('Input.insertText', {'text': 'Новое имя'})
    mouse(6, 890)
    time.sleep(0.4)
    check('щелчок мимо — окно с текстом на месте', title() == 'Имя сотрудника', title())
    esc()
    shows('')
    page('calendar')
    click('#taskBtn')
    shows('Новая задача')
    b.send('Input.insertText', {'text': 'Позвонить'})
    b.js("document.querySelector('.cl-plate-in').value = 'А123ВС77'")
    click('Открыть машину')
    check('из задачи — окно машины', shows('Машина'), title())
    click('#modalClose')
    check('закрыли машину — задача с текстом', shows('Новая задача')
          and b.js("[...document.querySelectorAll('#modalBody input')].some((i) => i.value === 'Позвонить')"), title())
    click('Отмена')
    shows('')

    print('=== Из наряда — поверх наряда ===')
    page('orders', f"&order={demo_program.CTX['order']}")
    click('button[title="Карточка работы у партнёра"]')
    check('работа партнёра — окном поверх', shows('Работа П'), title())
    click('Отказ партнёра')
    shows('Отказ')
    click('Нет')
    check('«Нет» — обратно к работе', shows('Работа П'), title())
    click('#modalClose')
    check('закрыли — наряд на месте', shows('') and b.js('location.pathname') == '/orders', b.js('location.pathname'))
    b.js("document.querySelector('.o-menu').hidden = false")
    click('Всё по машине')
    shows('Машина')
    click('Карточка клиента')
    check('клиент — поверх машины', shows('карточка'), title())
    click('#cardClose')
    check('закрыли клиента — снова машина', shows('Машина'), title())
    click('#modalClose')
    check('закрыли машину — наряд', shows(''), title())

    print('=== Программа отказала после «Да» ===')
    page('cash')
    click('#partnersBtn')
    shows('Работы у партнёров')
    b.js('''const was = fetch; fetch = (u, o) => (o && o.method === 'POST'
      ? Promise.resolve(new Response('{"error": "нет связи"}', {status: 400})) : was(u, o))''')
    b.js("confirmModal('Точно?', 'Проверка', 'Да').then((yes) => yes && act(() => api('POST', '/api/x', {})))")
    shows('Точно?')
    click('Да')
    check('окно вернулось', shows('Работы у партнёров'), title())
finally:
    b.close()
finish()
