"""
Открытая половина ключа, которым сервер подписывает тариф точки
(server/app/services/plan_sign.py). Записывает tools/plan_key.py — берёт
с сервера по адресу /sync/plan-key перед сборкой программы.

Пусто — программа не верит ни одному тарифу и работает как «Лайт».
Сборка с пустым ключом не проходит (tire_shop.spec).
"""
PUBLIC_KEY = 'qpwSAPDWIMmYGlkMr28mZ/AX/AjXypkIL7G642t08uk='
