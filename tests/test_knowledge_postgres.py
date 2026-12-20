"""Проверки доступа, версий, фото и журнала в реальной базе PostgreSQL."""
import json
from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import select

from app.models.core import Equipment, UserRole
from app.models.organization import OrganizationMembership
from app.routers import knowledge
from test_onboarding_postgres import pg, auth
from test_request_workflow_postgres import flow, new_request, start

pytestmark = pytest.mark.asyncio
URL = "/api/knowledge"
GUIDE = dict(brand="DEXP", model="TEST-1", title="Пример", kind="Инструкция",
             part="Ремень", steps=["Первый шаг", "Второй шаг"], source="Тест", published=True)


def photo():
    buf = BytesIO()
    Image.effect_noise((64, 64), 80).save(buf, "PNG")
    return {"file": ("sample.png", buf.getvalue(), "image/png")}


async def test_progress_and_media(flow, tmp_path, monkeypatch):
    f = flow
    monkeypatch.setattr(knowledge, "ROOT", tmp_path)
    owner, tech = auth(f.owner, f.org), auth(f.tech, f.org)
    await set_model(f)
    req = await new_request(f)
    scope = {"request_id": req}
    files = photo()
    draft = {"payload": json.dumps({**GUIDE, "published": False})}
    assert (await f.http.post(URL, headers=tech, data=draft)).status_code == 403
    assert (await f.http.get(URL, headers=f.manager_headers)).status_code == 403
    assert (await f.http.get(URL, headers=tech, params=scope)).status_code == 404
    assert (await f.http.post(URL, headers=owner, data=draft,
            files={"file": ("test.png", b"no", "image/png")})).status_code == 422
    r = await f.http.post(URL, headers=owner, data=draft, files=files)
    assert r.status_code == 201, r.text
    original = r.json()["id"]
    assert not (await f.http.get(URL, headers=tech)).json()["items"]
    assert (await f.http.get(f"{URL}/{original}/file", headers=tech)).status_code == 404
    update = {"previous": original, "payload": json.dumps({**GUIDE, "marker": {"x": 50, "y": 62}})}
    r = await f.http.post(URL, headers=owner, data=update)
    assert r.status_code == 201, r.text
    gid = r.json()["id"]
    assert r.json()["revision"] == 2
    assert r.json()["marker"] == {"x": 50, "y": 62}
    assert (await f.http.post(URL, headers=owner, data=update)).status_code == 409
    await start(f, req)
    assert (await f.http.get(f"{URL}/{gid}/file", params=scope, headers=tech)).status_code == 200
    assert (await f.http.post(URL + "/compare", headers=tech, params=scope, files=files)).json() == [gid]
    other = await new_request(f, 1)
    assert not (await f.http.get(URL, headers=owner, params={"request_id": other})).json()["items"]
    log = URL + "/requests/" + req
    body = dict(guide_id=gid, checked=[0], verified=True, note="Сверено")
    assert (await f.http.post(log, headers=tech, json={**body, "checked": [9]})).status_code == 422
    assert (await f.http.post(log, headers=tech, json={**body, "verified": False})).status_code == 422
    result = await f.http.post(log, headers=tech, json=body)
    assert result.status_code == 200, result.text
    assert (await f.http.post(log, headers=tech, json=body)).status_code == 409
    assert (await f.http.post(URL, headers=owner, data={**draft, "previous": gid})).status_code == 201
    assert (await f.http.post(log, headers=tech, json={**body, "previous": result.json()["id"]})).status_code == 409
    rows = (await f.http.get(URL, params=scope, headers=tech)).json()
    assert not rows["items"] and rows["history"][0]["checked"] == [0]
    assert rows["history"][0]["revision"] == 2
    assert not (await f.http.get(URL, params={"request_id": other}, headers=owner)).json()["history"]


async def test_plate_and_isolation(flow, tmp_path, monkeypatch):
    f = flow
    monkeypatch.setattr(knowledge, "ROOT", tmp_path)
    owner, tech = auth(f.owner, f.org), auth(f.tech, f.org)
    eid = f.equipment[0].id
    await set_model(f)
    data = {"payload": json.dumps({**GUIDE, "kind": "Шильдик", "steps": []})}
    assert (await f.http.post(URL, headers=owner, data=data, files=photo())).status_code == 422
    data["equipment_id"] = str(eid)
    r = await f.http.post(URL, headers=owner, data=data, files=photo())
    assert r.status_code == 201, r.text
    url = f"{URL}/{r.json()['id']}/file"
    assert (await f.http.get(url, headers=tech)).status_code == 404
    assert (await f.http.get(url, headers=tech, params={"equipment_id": eid})).status_code == 403
    req = await new_request(f)
    await start(f, req)
    assert (await f.http.get(url, headers=tech, params={"request_id": req})).status_code == 200
    assert (await f.http.get(url, headers=tech, params={"request_id": req,
        "equipment_id": f.equipment[1].id})).status_code == 404
    async with f.sessions() as db:
        member = await db.scalar(select(OrganizationMembership).where(
            OrganizationMembership.user_id == f.tech.id))
        member.role = UserRole.dispatcher
        await db.commit()
    assert (await f.http.get(URL, headers=tech)).status_code == 403


async def set_model(f):
    async with f.sessions() as db:
        machine = await db.get(Equipment, f.equipment[0].id)
        machine.manufacturer = "Dexp"
        machine.model = "TEST-1"
        await db.commit()
