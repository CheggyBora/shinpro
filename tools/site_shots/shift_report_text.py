"""
Текст сводки «Смена №… закрыта» — тем же кодом, что шлёт программа цеха
(services/shift_report_service.py), на пробной точке «Заезд». Печатает
текст в stdout (UTF-8): его рисует scenes_server.py как сообщение Telegram.
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import demo_program  # noqa: E402

demo_program._prepare('shift_report_text')
from config import init_db, SessionLocal  # noqa: E402

init_db()
db = SessionLocal()
ctx = demo_program.seed_base(db)

from models import WorkOrder, Shift  # noqa: E402
from webui import api  # noqa: E402

orders = db.query(WorkOrder).filter(WorkOrder.status != 'paid').all()
ids = [o.id for o in orders]
db.close()
for n, order_id in enumerate(ids):
    try:
        if n == 1:
            api.pay(order_id, 'mixed', cash=1000)
        else:
            api.pay(order_id, 'cash' if n % 2 == 0 else 'card')
    except Exception as e:                              # покажем, но не упадём
        print('pay', order_id, e, file=sys.stderr)

db = SessionLocal()
from datetime import timedelta  # noqa: E402
from services.cash_service import CashService  # noqa: E402
shift = db.query(Shift).order_by(Shift.id.desc()).first()
cash = CashService(db)
cash.set_start(shift, 5000)
cash.create('out', 'Вода', 1000, note='Кулер, 2 бутыли', check_category=False)
day = demo_program.NOW.replace(hour=9, minute=0)
shift.start_time = day
shift.end_time = day.replace(hour=21, minute=5)
db.commit()
cash.count(shift, cash.expected(shift) - 300, 'сдача клиенту, не пробили')

from services.shift_report_service import ShiftReportService  # noqa: E402
db.refresh(shift)
report = ShiftReportService(db)
text = report.format_summary(report.build_summary(shift))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
print(text, flush=True)
os._exit(0)
