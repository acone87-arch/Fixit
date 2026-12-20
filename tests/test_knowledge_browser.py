"""Проверка базы знаний в мобильной версии Fixit Pulse на изолированной БД."""
import os

import pytest

from test_onboarding_browser import live
from test_onboarding_postgres import PASSWORD, pg
from test_request_workflow_postgres import flow, new_request, start
from test_knowledge_postgres import photo, set_model

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    os.getenv("FIXIT_RUN_BROWSER") != "1", reason="Нужен Chromium")]


async def test_phone_guide_from_assigned_request(live, flow, tmp_path, monkeypatch):
    from app.routers import knowledge
    from playwright.async_api import async_playwright, expect
    monkeypatch.setattr(knowledge, "ROOT", tmp_path)
    await set_model(flow)
    rid = await new_request(flow)
    await start(flow, rid)
    image = {"name": "sample.png", "mimeType": "image/png", "buffer": photo()["file"][1]}
    home = "http://127.0.0.1:8765/"

    async def login(browser, user):
        page = await browser.new_page(viewport={"width": 360, "height": 780})
        await page.goto(home)
        await page.locator("#login-email").fill(user.email)
        await page.locator("#login-password").fill(PASSWORD)
        await page.locator("#login-form button").click()
        await page.locator("#onboarding-continue").click(timeout=15000)
        return page

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            admin = await login(browser, flow.owner)
            await admin.goto(home + "#knowledge")
            await admin.locator('[data-do="new"]').click()
            for field, value in {"brand": "DEXP", "model": "TEST-1", "part": "Ремень",
                                 "symptoms": "Шум", "steps": "Сверка\nПроверка",
                                 "source": "Тест", "title": "Осмотр узла"}.items():
                await admin.locator(f'.kb [name="{field}"]').fill(value)
            await admin.locator('.kb [name="file"]').set_input_files(image)
            await admin.locator(".kb-map img").click()
            await expect(admin.locator(".kb-pin")).to_be_visible()
            await admin.locator('.kb [name="published"]').check()
            await admin.locator('.kb [type="submit"]').click()
            await expect(admin.locator(".kb-tile")).to_contain_text("Осмотр узла")
            await admin.close()

            page = await login(browser, flow.tech)
            await page.goto(home + "#requests/" + rid)
            await page.locator("#request-diagnostic").fill("Черновик")
            await page.locator("[data-kb-request]").click()
            dialog = page.locator("dialog.kb")
            await expect(dialog.locator('[data-do="new"]')).to_have_count(0)
            await dialog.locator('input[type="search"]').fill("шум ремень")
            await expect(dialog.locator(".kb-tile")).to_have_count(1)
            await dialog.locator("#kb-gallery").set_input_files(image)
            await expect(dialog.locator(".kb-sample")).to_contain_text("Похожие ракурсы")
            await dialog.locator(".kb-tile").click()
            await expect(dialog.locator(".kb-pin")).to_be_visible()
            await dialog.locator("#kb-confirm").check()
            await dialog.locator('[data-do="focus"]').click()
            assert await dialog.evaluate("(e) => e.scrollWidth <= e.clientWidth")
            await dialog.locator("[data-step]").check()
            await dialog.locator('[data-do="next"]').click()
            await expect(dialog.locator(".kb-step")).to_contain_text("Проверка")
            await dialog.locator('[data-do="save"]').click()
            await expect(dialog.locator(".kb-message")).to_contain_text("сохранены")
            await dialog.locator('[data-do="close"]').click()
            await expect(page.locator("#request-diagnostic")).to_have_value("Черновик")
            await page.locator("[data-kb-request]").click()
            await dialog.locator('[data-do="log"]').click()
            await expect(dialog.locator("summary")).to_contain_text("1 из 2")
        finally:
            await browser.close()
