"""Directive 521 local browser acceptance for the six supplementary editors.

Runs only against the guarded localhost test app and a disposable PostgreSQL
database.  It uses the real V2 API through the browser and synthetic data only.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import time

from playwright.sync_api import expect, sync_playwright

from workflow_472_browser_smoke import BASE, XML, wait_http


ARTIFACTS = Path(os.environ.get("WORKSPACE_521_SCREENSHOTS", "/tmp/workspace-521-screenshots"))
ARTIFACTS.mkdir(parents=True, exist_ok=True)


def shot(page, name: str) -> None:
    page.screenshot(path=str(ARTIFACTS / name), full_page=True, animations="disabled")


def select_category(page, value: str) -> None:
    page.get_by_label("קטגוריית נתונים משלימים").select_option(value)


def archive_current_fact(page) -> None:
    page.get_by_role("button", name="הסר מהרשומות הפעילות").click()
    page.get_by_role("button", name="אישור הסרה").click()
    expect(page.get_by_role("button", name="הסר מהרשומות הפעילות")).to_have_count(0)


def records(page, client_id: int, route: str) -> list[dict]:
    response = page.request.get(f"{BASE}/api/clients/{client_id}/{route}")
    assert response.ok, f"LIST_FAILED {route} {response.status}"
    data = response.json()
    assert isinstance(data, list), f"UNEXPECTED_LIST {route}"
    return data


def main() -> None:
    wait_http(BASE + "/__retire_v2_test_identity")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1500, "height": 1050}, locale="he-IL")
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        try:
            synthetic_id = f"{int(time.time() * 1000) % 900000000 + 100000000:09d}"
            xml = XML.replace(b"111222333", synthetic_id.encode("ascii"))
            page.goto(BASE + "/clients/new", wait_until="networkidle")
            page.get_by_label("בחר קובצי מסלקה").set_input_files({
                "name": "synthetic-521.xml", "mimeType": "application/xml", "buffer": xml,
            })
            page.get_by_role("button", name="פתח תיק וקלוט את המוצרים").click()
            expect(page.get_by_role("heading", name="התיק הפנסיוני")).to_be_visible(timeout=15000)
            client_id = int(re.search(r"/clients/(\d+)/workspace", page.url).group(1))
            page.get_by_role("button", name="3. נתונים משלימים").click()
            expect(page.get_by_role("heading", name="נתונים משלימים")).to_be_visible()

            # Employment: create, edit, reload, and remove from the central workspace.
            select_category(page, "0")
            page.get_by_role("button", name="הוסף רשומת תעסוקה").click()
            page.get_by_label("שם מעסיק").fill("מעסיק סינתטי 521")
            page.get_by_label("תאריך תחילה", exact=True).fill("01/01/2020")
            page.get_by_role("button", name="שמור רשומת תעסוקה חדשה").click()
            expect(page.get_by_text("מעסיק סינתטי 521", exact=True)).to_be_visible()
            page.get_by_role("button", name="תקן רשומת תעסוקה").click()
            page.get_by_label("הערות").fill("עודכן בדפדפן")
            page.get_by_role("button", name="שמור תיקון תעסוקה").click()
            page.reload(wait_until="networkidle")
            expect(page.get_by_text("מעסיק סינתטי 521", exact=True)).to_be_visible()
            stored = [row for row in records(page, client_id, "employment-records")
                      if row.get("employer_name") == "מעסיק סינתטי 521"]
            assert len(stored) == 1 and stored[0].get("notes") == "עודכן בדפדפן", "EMPLOYMENT_EDIT_NOT_PERSISTED"
            page.get_by_role("button", name="הסר רשומת תעסוקה").click()
            expect(page.get_by_text("מעסיק סינתטי 521", exact=True)).to_have_count(0)
            expect(page.get_by_text("טוען נתונים משלימים...", exact=True)).to_have_count(0)
            page.reload(wait_until="networkidle")
            assert not any(row.get("employer_name") == "מעסיק סינתטי 521"
                           for row in records(page, client_id, "employment-records")), "EMPLOYMENT_REMOVAL_NOT_PERSISTED"

            # Grant is created only through a matching ended employment period.
            select_category(page, "1")
            page.get_by_role("button", name="הוסף מענק דרך תקופת העסקה").click()
            page.get_by_label("שם מעסיק").fill("מעסיק מענק סינתטי")
            page.get_by_label("תאריך תחילה", exact=True).fill("01/01/2018")
            page.get_by_label("מועסק כיום").uncheck()
            page.get_by_label("תאריך סיום", exact=True).fill("31/12/2019")
            page.get_by_label("מצב מענק הפיצויים הפטור").select_option("recorded")
            page.get_by_label("מספר תיק ניכויים").fill("SYN521")
            page.get_by_label("מועד קבלת מענק").fill("01/02/2020")
            page.get_by_label("מענק פיצויים פטור מדווח").fill("100.00")
            page.get_by_role("button", name="שמור רשומת תעסוקה חדשה").click()
            page.reload(wait_until="networkidle")
            select_category(page, "1")
            expect(page.get_by_text("מעסיק מענק סינתטי", exact=True)).to_be_visible()
            page.get_by_role("button", name="תקן מענק").first.click()
            page.get_by_label("סכום מענק פטור מדווח").fill("125.00")
            page.get_by_role("button", name="שמור תיקון מענק").click()
            page.reload(wait_until="networkidle")
            expect(page.get_by_text(re.compile("125.00")).first).to_be_visible()
            page.get_by_role("button", name="הסר מענק").click()
            expect(page.get_by_role("button", name="הסר מענק")).to_have_count(0)
            expect(page.get_by_text("טוען נתונים משלימים...", exact=True)).to_have_count(0)
            page.reload(wait_until="networkidle")
            assert not records(page, client_id, "grants"), "GRANT_REMOVAL_NOT_PERSISTED"

            # Actual capitalization: physical delete is the existing professional contract.
            select_category(page, "2")
            expect(page.get_by_role("heading", name="היוונים בפועל").first).to_be_visible()
            page.get_by_label("סכום").last.fill("200.00")
            page.get_by_label("תאריך היוון").fill("03/03/2021")
            page.get_by_label("תיאור המקור").fill("היוון סינתטי")
            page.get_by_role("button", name="הוספת היוון בפועל").click()
            expect(page.get_by_text("היוון סינתטי", exact=True).first).to_be_visible()
            page.get_by_role("button", name="עריכת היוון בפועל").click()
            page.get_by_label("תיאור המקור").fill("היוון סינתטי מעודכן")
            page.get_by_role("button", name="שמירת היוון בפועל").click()
            page.reload(wait_until="networkidle")
            select_category(page, "2")
            expect(page.get_by_text("היוון סינתטי מעודכן", exact=True).first).to_be_visible()
            page.get_by_role("button", name="מחיקת היוון בפועל").click()
            expect(page.get_by_text("לא נמצאו היוונים בפועל.", exact=False).first).to_be_visible()
            page.reload(wait_until="networkidle")
            select_category(page, "2")
            expect(page.get_by_text("לא נמצאו היוונים בפועל.", exact=False).first).to_be_visible()

            fact_cases = [
                ("3", "קטגוריית נכס", "bank deposit", "תיאור הנכס", "נכס סינתטי", "הוספת נכס הון", "עריכת נכס הון", "שמירת נכס הון"),
                ("4", "קטגוריית הכנסה", "other", "תיאור", "הכנסה סינתטית", "הוספת הכנסה שוטפת", "עריכת הכנסה שוטפת", "שמירת הכנסה שוטפת"),
                ("5", "קטגוריית הוצאה", "other", "תיאור", "הוצאה סינתטית", "הוספת הוצאה שוטפת", "עריכת הוצאה שוטפת", "שמירת הוצאה שוטפת"),
            ]
            for category, select_label, select_value, description_label, description, add, edit, save in fact_cases:
                select_category(page, category)
                page.get_by_label(select_label).select_option(select_value)
                page.get_by_label(description_label).fill(description)
                if category in {"4", "5"}:
                    page.get_by_label("סכום", exact=True).fill("300.00")
                    page.get_by_label("תדירות").select_option("monthly")
                    page.get_by_label("מצב המשכיות").select_option("ongoing")
                    if category == "4": page.get_by_label("בסיס הסכום").select_option("gross")
                    else: page.get_by_label("סוג הוצאה").select_option("mandatory")
                page.get_by_role("button", name=add).click()
                expect(page.get_by_text(description, exact=True)).to_be_visible()
                page.get_by_role("button", name=edit).click()
                page.get_by_label(description_label).fill(description + " מעודכן")
                route = {"3": "capital-assets", "4": "recurring-incomes", "5": "recurring-expenses"}[category]
                # The editor performs an asynchronous GET preflight before PUT.
                # Reloading on the click alone can abort an otherwise valid save.
                with page.expect_response(
                    lambda response: response.request.method == "PUT"
                    and re.search(rf"/api/clients/{client_id}/{route}/[0-9]+$", response.url) is not None
                ) as update:
                    page.get_by_role("button", name=save).click()
                assert update.value.ok, f"EDIT_FAILED {route} {update.value.status}"
                expect(page.get_by_text(description + " מעודכן", exact=True)).to_be_visible()
                page.reload(wait_until="networkidle")
                select_category(page, category)
                expect(page.get_by_text(description + " מעודכן", exact=True)).to_be_visible()
                archive_current_fact(page)
                page.reload(wait_until="networkidle")
                select_category(page, category)
                assert not records(page, client_id, route + "?lifecycle_status=current"), f"ARCHIVE_NOT_PERSISTED {route}"

            shot(page, "10-six-supplementary-categories-crud.png")
            assert not errors, errors
            print("WORKSPACE_521_BROWSER_PASS", {"client_id": client_id, "categories": 6})
        except Exception:
            shot(page, "98-directive-521-failure.png")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
