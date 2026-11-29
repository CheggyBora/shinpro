"""
Фото колёс при сдаче на хранение (app/services/storage_photos.py).

Телефон мастера — вкладка «Хранение» в кабинете (/m/storage…), пропуск
тот же, что у фото из цеха. Программа цеха — список снимков комплекта и
сами файлы по ключу обмена (/sync/storage-photos…).
"""
from fastapi import (APIRouter, Depends, File, Form, HTTPException, Request,
                     Response, UploadFile, status)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.photos import _device
from app.database import get_db
from app.models import OrderPhoto, Shop
from app.security import require_sync_key
from app.services import master, photos, shop_settings
from app.services import storage_photos as service
from app.services.storage_photos import StoragePhotoError

router = APIRouter(prefix='/m/storage', tags=['Кабинет мастера: хранение'])
sync_router = APIRouter(prefix='/sync/storage-photos', tags=['Обмен с цехом'])


def _shop(db, device):
    return db.query(Shop).filter(Shop.id == device.shop_id).first()


def _bad(e):
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get('', summary='Комплекты на хранении — снять колёса')
def sets(request: Request, response: Response, view: str = 'nophoto', q: str = '',
         db: Session = Depends(get_db)):
    device = _device(request, db, response)
    try:
        return service.sets(db, _shop(db, device), view, q)
    except StoragePhotoError as e:
        raise _bad(e)


@router.get('/{set_id}', summary='Лист хранения: колёса и снимки')
def card(set_id: int, request: Request, db: Session = Depends(get_db)):
    device = _device(request, db)
    try:
        return service.card(db, _shop(db, device), set_id)
    except StoragePhotoError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post('/{set_id}/photo', summary='Снимок колеса')
async def upload(set_id: int, request: Request,
                 photo: UploadFile = File(...),
                 wheel: str = Form(''),
                 mark: str = Form(''),
                 comment: str = Form(''),
                 db: Session = Depends(get_db)):
    device = _device(request, db)
    shop = _shop(db, device)
    data = await photo.read()
    person = master.employee_of(db, device)
    try:
        saved = service.save(db, shop, set_id, data, photo.content_type, wheel=wheel,
                             mark=mark, comment=comment,
                             author=master.author_of(db, device) or 'Телефон цеха',
                             employee_local_id=person.local_id if person else None)
        result = service.card(db, shop, set_id)
    except StoragePhotoError as e:
        raise _bad(e)
    result['saved'] = saved.id
    return result


@router.post('/photo/{photo_id}', summary='Отметка или слова под снимком')
def update(photo_id: int, payload: dict, request: Request, db: Session = Depends(get_db)):
    device = _device(request, db)
    shop = _shop(db, device)
    payload = payload or {}
    try:
        photo = service.update(db, shop, photo_id, payload.get('mark'), payload.get('comment'))
        return service.card(db, shop, photo.stored_set_id)
    except StoragePhotoError as e:
        raise _bad(e)


@router.post('/photo/{photo_id}/delete', summary='Убрать снимок')
def delete(photo_id: int, request: Request, db: Session = Depends(get_db)):
    device = _device(request, db)
    shop = _shop(db, device)
    try:
        set_id = service.delete(db, shop, photo_id)
        return service.card(db, shop, set_id)
    except StoragePhotoError as e:
        raise _bad(e)


@router.get('/photo/{photo_id}', include_in_schema=False)
def photo_file(photo_id: int, request: Request, db: Session = Depends(get_db)):
    device = _device(request, db)
    try:
        path, media = service.photo_path(db, _shop(db, device), photo_id)
    except StoragePhotoError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(e))
    return FileResponse(path, media_type=media,
                        headers={'Cache-Control': 'private, max-age=86400'})


# ----------------------------------------------------------------------
# Программа цеха
# ----------------------------------------------------------------------

@sync_router.get('', summary='Фото колёс комплекта')
def for_set(local_id: int, db: Session = Depends(get_db),
            shop: Shop = Depends(require_sync_key)):
    return {'enabled': shop_settings.storage_photo_on(db, shop),
            'photos': service.for_shop_set(db, shop, local_id)}


@sync_router.get('/counts', summary='Сколько снимков у комплектов')
def counts(ids: str = '', db: Session = Depends(get_db),
           shop: Shop = Depends(require_sync_key)):
    local_ids = [int(x) for x in ids.split(',') if x.strip().isdigit()][:500]
    found = service.counts_for_shop(db, shop, local_ids)
    return {'counts': {str(k): v for k, v in found.items()}}


@sync_router.get('/{photo_id}/file', include_in_schema=False)
def sync_file(photo_id: int, db: Session = Depends(get_db),
              shop: Shop = Depends(require_sync_key)):
    import os
    photo = db.query(OrderPhoto).filter(OrderPhoto.id == photo_id,
                                        OrderPhoto.shop_id == shop.id,
                                        OrderPhoto.kind == 'storage').first()
    if photo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Фото не найдено')
    path = photos.full_path(photo)
    if not os.path.exists(path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Файл не найден')
    return FileResponse(path, media_type=photos.media_type(photo))
