"""Телефоны, подключённые в проверке, сразу входят: без ПИН в них не работают."""


def sign_in():
    from app.database import SessionLocal
    from app.models import MasterDevice, ShopEmployee
    from app.services.master import hash_pin
    db = SessionLocal()
    for device in db.query(MasterDevice).filter(MasterDevice.employee_local_id.is_(None)).all():
        number = 9000 + device.id
        db.add(ShopEmployee(shop_id=device.shop_id, local_id=number, name=device.name or 'Мастер',
                            pin_hash=hash_pin('4827')))
        device.employee_local_id = number
    db.commit()
    db.close()
