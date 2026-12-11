"""
Клиент по телефону — по основному или второму (владелец 11.12.2026).

В цеху человек записан на один номер, кабинет заводит на другой. Второй
номер вписывают в карточке в цеху, и по любому из двух открывается одна
и та же карточка: машины, история, хранение, скидка.
"""
from app.models import Client, ShopClient


def find(db, phone, account_id):
    """
    Клиент аккаунта с этим номером. Совпал основной — он. Но если под
    основным только пустой кабинет (в цеху его не знают), а у карточки из
    цеха этот номер вторым — карточка из цеха: там всё, что есть у человека.
    """
    if not phone:
        return None
    main = db.query(Client).filter(Client.phone == phone,
                                   Client.account_id == account_id).first()
    second = db.query(Client).filter(Client.phone2 == phone,
                                     Client.account_id == account_id).first()
    if second is None or (main is not None and main.id == second.id):
        return main
    if main is None:
        return second
    known = db.query(ShopClient).filter(ShopClient.client_id == main.id).first()
    return main if known is not None else second
