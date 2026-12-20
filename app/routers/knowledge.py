"""Внутренние материалы сервиса. Файлы и отметки не попадают в клиентский портал."""
import uuid
from io import BytesIO
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from PIL import Image, ImageStat
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require_roles
from app.database import get_db
from app.models.core import Equipment, User, UserRole
from app.models.knowledge import Guide, GuideLog
from app.models.service_request import ServiceRequest
from app.services.access_policy import ensure_equipment_access, ensure_service_request_access
from app.services.media import normalize_image
from app.services.service_request_workflow import locked_request, TERMINAL, LEGACY

router = APIRouter(prefix="/api/knowledge", tags=["База знаний"])
reader = require_roles(UserRole.admin, UserRole.technician)
editor = require_roles(UserRole.admin)
ROOT = Path("uploads")
LIMIT = 8 * 1024 * 1024


class Point(BaseModel):
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    brand: str = Field(min_length=1, max_length=255)
    model: str = Field(min_length=1, max_length=255)
    variant: str = Field(default="", max_length=255)
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["Инструкция", "Схема", "Шильдик", "Фото узла"]
    part: str = Field(default="", max_length=200)
    symptoms: str = Field(default="", max_length=700)
    source: str = Field(min_length=1, max_length=500)
    warning: str = Field(default="", max_length=1500)
    steps: list[str] = Field(default_factory=list, max_length=60)
    published: bool = False
    marker: Point | None = None


class Progress(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    guide_id: uuid.UUID
    previous: int = 0
    checked: list[int] = Field(max_length=60)
    note: str = Field(default="", max_length=2000)
    verified: bool


def key(value):
    return "".join((value or "").casefold().split())


def applies(data, machine):
    return all(key(data[field]) == key(value) for field, value in (
        ("brand", machine.manufacturer), ("model", machine.model)
    ))


async def context(db, user, request_id, equipment_id):
    req = None
    if request_id:
        req = await db.scalar(select(ServiceRequest).where(
            ServiceRequest.organization_id == user.organization_id, ServiceRequest.id == request_id))
        if not req or (equipment_id and req.equipment_id != equipment_id):
            raise HTTPException(404, "Заявка не найдена")
        await ensure_service_request_access(req, user, db)
        # Назначение даёт доступ только к машине текущего наряда, не ко всему парку.
        machine = await db.scalar(select(Equipment).where(
            Equipment.organization_id == user.organization_id, Equipment.id == req.equipment_id))
        if not machine:
            raise HTTPException(404, "Оборудование не найдено")
        return req, machine
    return None, await ensure_equipment_access(equipment_id, user, db) if equipment_id else None


def current(user, machine):
    scope = Guide.equipment_id.is_(None)
    if machine:
        scope = or_(scope, Guide.equipment_id == machine.id)
    return (select(Guide).where(Guide.organization_id == user.organization_id, scope)
            .distinct(Guide.series).order_by(Guide.series, Guide.revision.desc()))


async def visible(db, user, machine):
    rows = (await db.scalars(current(user, machine))).all()
    return [g for g in rows if (g.data["published"] or user.role != UserRole.technician)
            and (not machine or g.equipment_id or applies(g.data, machine))]


def describe(g):
    return dict(**g.data, id=g.id, series=g.series, revision=g.revision, created=g.created_at,
                media=g.media_type, equipment_id=g.equipment_id)


def log_entry(item, guide, author):
    return dict(id=item.id, guide_id=item.guide_id, title=guide.data["title"],
                revision=guide.revision, checked=item.checked, note=item.note,
                steps=guide.data["steps"], source=guide.data["source"],
                author=author, created=item.created_at)


@router.get("")
async def catalogue(response: Response, request_id: uuid.UUID | None = None,
                    equipment_id: uuid.UUID | None = None, db: AsyncSession = Depends(get_db),
                    user: CurrentUser = Depends(reader)):
    response.headers["Cache-Control"] = "private, no-store"
    req, machine = await context(db, user, request_id, equipment_id)
    rows = await visible(db, user, machine)
    logs = []
    if req:
        result = await db.execute(select(GuideLog, Guide, User.full_name)
            .join(Guide, Guide.id == GuideLog.guide_id).join(User, User.id == GuideLog.actor_id)
            .where(GuideLog.organization_id == user.organization_id, Guide.organization_id == user.organization_id,
                   GuideLog.request_id == req.id, GuideLog.equipment_id == machine.id)
            .order_by(GuideLog.id.desc()))
        logs = [log_entry(*row) for row in result]
    return dict(items=[describe(g) for g in sorted(rows, key=lambda g: g.created_at, reverse=True)],
                history=logs, writable=bool(req and req.status not in TERMINAL | LEGACY),
                machine=machine and dict(id=machine.id, brand=machine.manufacturer, model=machine.model,
                                         serial=machine.serial_number, name=machine.name))


def signature(raw):
    # Сходство направлений перепадов яркости. Это подбор похожего ракурса,
    # а не распознавание детали или доказательство правильности монтажа.
    with Image.open(BytesIO(raw)) as image:
        grey = image.convert("L").resize((17, 17), Image.Resampling.LANCZOS)
        if ImageStat.Stat(grey).stddev[0] < 12:
            return None
        pixels = list(grey.getdata())
        bits = [pixels[i] > pixels[i + delta] for i in range(272) if i % 17 < 16
                for delta in (1, 17)]
        if not 35 < sum(bits) < 477:
            return None
        return hex(int("".join("1" if bit else "0" for bit in bits), 2))


async def content(file, allow_pdf=False):
    raw = await file.read(LIMIT + 1)
    if not raw or len(raw) > LIMIT:
        raise HTTPException(413, "Нужен непустой файл размером до 8 МБ")
    if allow_pdf and raw.startswith(b"%PDF-") and b"%%EOF" in raw[-1024:]:
        return raw, "application/pdf", None
    clean, mime, _ = await run_in_threadpool(normalize_image, raw)
    return clean, mime, await run_in_threadpool(signature, clean)


def path(guide):
    return ROOT / str(guide.organization_id) / "knowledge" / str(guide.media_id)


@router.post("", status_code=201)
async def publish(payload: str = Form(...), previous: uuid.UUID | None = Form(None),
                  equipment_id: uuid.UUID | None = Form(None), file: UploadFile | None = File(None),
                  db: AsyncSession = Depends(get_db), user: CurrentUser = Depends(editor)):
    try:
        data = Material.model_validate_json(payload).model_dump()
    except ValidationError:
        raise HTTPException(422, "Проверьте марку, модель, название, источник и длину полей")
    if any(not s or len(s) > 1200 for s in data["steps"]):
        raise HTTPException(422, "Каждый шаг должен содержать от 1 до 1200 знаков")
    plate = data["kind"] == "Шильдик"
    if plate != bool(equipment_id):
        raise HTTPException(422, "Шильдик добавляют только через паспорт конкретной машины")
    if equipment_id:
        machine = await ensure_equipment_access(equipment_id, user, db)
        if machine.inventory_pending or not applies(data, machine):
            raise HTTPException(409, "Сначала уточните марку и модель в паспорте машины")
    old = None
    if previous:
        old = await db.scalar(select(Guide).where(Guide.organization_id == user.organization_id,
            Guide.id == previous, Guide.equipment_id == equipment_id))
        if not old:
            raise HTTPException(404, "Материал не найден")
    guide = Guide(organization_id=user.organization_id, equipment_id=equipment_id,
                  author_id=user.id, series=old.series if old else uuid.uuid4(),
                  revision=old.revision + 1 if old else 1, data=data)
    raw = None
    if file:
        raw, guide.media_type, guide.signature = await content(file, not plate and data["kind"] != "Фото узла")
        guide.media_id = uuid.uuid4()
    elif old:
        guide.media_type, guide.media_id, guide.signature = old.media_type, old.media_id, old.signature
    if data["kind"] in {"Фото узла", "Шильдик"} and not (guide.media_type or "").startswith("image/"):
        raise HTTPException(422, "Добавьте фотографию")
    if not guide.media_id and (not data["steps"] or data["kind"] == "Схема"):
        raise HTTPException(422, "Приложите файл или заполните шаги инструкции")
    if data["marker"] and (plate or not (guide.media_type or "").startswith("image/") or not data["part"]):
        raise HTTPException(422, "Для метки нужен снимок узла и название детали")
    db.add(guide)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Материал уже изменён. Обновите список и откройте последнюю версию")
    if raw:
        target = path(guide)
        await run_in_threadpool(target.parent.mkdir, parents=True, exist_ok=True)
        await run_in_threadpool(target.write_bytes, raw)
    await db.commit()
    return describe(guide)


@router.get("/{guide_id}/file")
async def download(guide_id: uuid.UUID, request_id: uuid.UUID | None = None,
                   equipment_id: uuid.UUID | None = None, db: AsyncSession = Depends(get_db),
                   user: CurrentUser = Depends(reader)):
    _, machine = await context(db, user, request_id, equipment_id)
    guide = next((g for g in await visible(db, user, machine) if g.id == guide_id), None)
    if not guide or not guide.media_id or not path(guide).is_file():
        raise HTTPException(404, "Файл не найден")
    return FileResponse(path(guide), media_type=guide.media_type,
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
                                 "Content-Disposition": 'attachment; filename="fixit.pdf"' if
                                 guide.media_type == "application/pdf" else "inline"})


@router.post("/compare")
async def compare(file: UploadFile = File(...), request_id: uuid.UUID | None = None,
                  equipment_id: uuid.UUID | None = None, db: AsyncSession = Depends(get_db),
                  user: CurrentUser = Depends(reader)):
    _, machine = await context(db, user, request_id, equipment_id)
    if not machine or not machine.model or not machine.manufacturer:
        raise HTTPException(422, "Откройте машину с указанной маркой и моделью")
    _, _, sample = await content(file)
    matches = []
    if sample:
        for g in await visible(db, user, machine):
            if g.signature and g.data["published"] and g.data["kind"] in {"Фото узла", "Инструкция"}:
                distance = (int(sample, 16) ^ int(g.signature, 16)).bit_count()
                if distance <= 100:
                    matches.append((distance, str(g.id)))
    return [gid for _, gid in sorted(matches)[:5]]


@router.post("/requests/{request_id}")
async def progress(request_id: uuid.UUID, payload: Progress, db: AsyncSession = Depends(get_db),
                   user: CurrentUser = Depends(reader)):
    req = await locked_request(db, request_id, user.organization_id)
    await ensure_service_request_access(req, user, db)
    if req.status in TERMINAL | LEGACY:
        raise HTTPException(409, "Заявка завершена. Доступна только история")
    _, machine = await context(db, user, req.id, req.equipment_id)
    guide = next((g for g in await visible(db, user, machine) if g.id == payload.guide_id), None)
    if not guide or not guide.data["published"] or guide.equipment_id:
        raise HTTPException(409, "Нет актуальной инструкции для этой машины. Обновите список")
    if not payload.verified or not set(payload.checked) <= set(range(len(guide.data["steps"]))):
        raise HTTPException(422, "Сверьте модификацию и шаги инструкции")
    last = await db.scalar(select(GuideLog.id).where(GuideLog.request_id == req.id,
        GuideLog.organization_id == user.organization_id, GuideLog.guide_id == guide.id)
        .order_by(GuideLog.id.desc()).limit(1))
    if (last or 0) != payload.previous:
        raise HTTPException(409, "Разбор изменился. Откройте заявку заново")
    entry = GuideLog(organization_id=user.organization_id, request_id=req.id, equipment_id=machine.id,
                     guide_id=guide.id, actor_id=user.id, note=payload.note, checked=sorted(set(payload.checked)))
    db.add(entry)
    await db.commit()
    return log_entry(entry, guide, user.user.full_name)
