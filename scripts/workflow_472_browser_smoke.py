"""True browser workflow smoke on an ephemeral local PostgreSQL instance.

No mocked frontend API and no customer data. Uses a synthetic XML source
compatible with the existing component parser. Captures actual Chromium frames.
Stage 6 remains disabled in local test mode; this is usability/workflow evidence,
not a financial-engine acceptance or a production authentication test.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from urllib.request import urlopen
import time

from playwright.sync_api import sync_playwright, expect

BASE = "http://127.0.0.1:5174"
ARTIFACTS = Path(os.environ.get("WORKFLOW_SCREENSHOTS", "/tmp/workflow-472-screenshots"))
ARTIFACTS.mkdir(parents=True, exist_ok=True)

XML = """<Root>
<YeshutLakoach>
<MISPAR-ZIHUY-LAKOACH>111222333</MISPAR-ZIHUY-LAKOACH>
<SHEM-PRATI>לקוח</SHEM-PRATI><SHEM-MISHPACHA>סינתטי</SHEM-MISHPACHA>
<TAARICH-LEIDA>19600102</TAARICH-LEIDA>
</YeshutLakoach>
<SHEM-YATZRAN>גוף בדיקה סינתטי</SHEM-YATZRAN>
<Account><MISPAR-HESHBON>WORKFLOW-472-ACCOUNT</MISPAR-HESHBON>
<SHEM-TOCHNIT>קופת גמל סינתטית</SHEM-TOCHNIT>
<SUG-MUTZAR>3</SUG-MUTZAR>
<ERECH-PIDION-PITZUIM-MAASIK-NOCHECHI>100.00</ERECH-PIDION-PITZUIM-MAASIK-NOCHECHI>
<TAARICH-NECHONUT-YITROT>20261201</TAARICH-NECHONUT-YITROT>
<BlockItrot><Yitrot>
<PerutYitraLeTkufa>
<REKIV-ITRA-LETKUFA>2</REKIV-ITRA-LETKUFA>
<KOD-TECHULAT-SHICHVA>1</KOD-TECHULAT-SHICHVA>
<SACH-ITRA-LESHICHVA-BESHACH>100.00</SACH-ITRA-LESHICHVA-BESHACH>
</PerutYitraLeTkufa>
<PerutYitraLeTkufa><REKIV-ITRA-LETKUFA>3</REKIV-ITRA-LETKUFA><KOD-TECHULAT-SHICHVA>7</KOD-TECHULAT-SHICHVA><SACH-ITRA-LESHICHVA-BESHACH>65.00</SACH-ITRA-LESHICHVA-BESHACH></PerutYitraLeTkufa>
</Yitrot></BlockItrot>
</Account></Root>""".encode("utf-8")


def wait_http(url: str, seconds: int = 45) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:
                if response.status < 500:
                    return
        except Exception:
            pass
        time.sleep(0.4)
    raise AssertionError("LOCAL_BROWSER_TEST_SERVICE_NOT_READY")


def capture(page, name: str) -> None:
    page.screenshot(path=str(ARTIFACTS / name), full_page=True, animations="disabled")


def main() -> None:
    wait_http(BASE + "/__retire_v2_test_identity")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1500, "height": 1050},
                                locale="he-IL", device_scale_factor=1)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        try:
            page.goto(BASE + "/clients/new", wait_until="networkidle")
            expect(page.get_by_role("heading", name="פתיחת תיק חדש")).to_be_visible()
            capture(page, "01-intake-form.png")

            page.get_by_label("בחר קובצי מסלקה").set_input_files({
                "name": "synthetic-472.xml", "mimeType": "application/xml", "buffer": XML,
            })
            page.get_by_role("button", name="פתח תיק וקלוט את המוצרים").click()
            expect(page.get_by_role("heading", name="התיק הפנסיוני")).to_be_visible(timeout=15000)
            expect(page.get_by_text("קופת גמל סינתטית", exact=False).first).to_be_visible()
            capture(page, "02-imported-pension-case.png")

            url = page.url
            match = re.search(r"/clients/(\d+)/workspace", url)
            assert match, f"CLIENT_WORKSPACE_NAVIGATION_MISSING {url}"
            client_id = int(match.group(1))
            response = page.request.get(BASE + f"/api/clients/{client_id}/pension-products")
            assert response.ok, response.text()
            products = response.json()
            assert len(products) == 1 and products[0]["product_name"] == "קופת גמל סינתטית", products
            assert len(products[0]["components"]) == 11

            page.get_by_role("button", name="3. נתונים משלימים").click()
            expect(page.get_by_role("heading", name="נתונים משלימים")).to_be_visible()
            capture(page, "03-supplement-categories.png")

            page.get_by_role("button", name="4. תכנון תרחישים").click()
            expect(page.get_by_role("heading", name="תכנון תרחישים")).to_be_visible()
            page.get_by_label("שם חלופה חדשה").fill("חלופה א - קצבה")
            page.get_by_role("button", name="צור ושמור חלופה").click()
            expect(page.get_by_role("button", name=re.compile("חלופה א - קצבה"))).to_be_visible()
            page.get_by_label("מועד פרישה בחלופה").fill("02/01/2027")
            page.get_by_role("button", name="שמור מועד פרישה בחלופה").click()
            expect(page.get_by_label("מועד פרישה בחלופה")).to_have_value("02/01/2027")
            capture(page, "04-scenario-source-matrix.png")
            # C-04: actual RTL scroll and pointer action in the 11th column.
            last = page.get_by_role("button", name=re.compile(
                "בחר יתרת תגמולי מעביד אחרי 2008"))
            page.get_by_role("group", name="ניווט אופקי בטבלת התכנון").get_by_role(
                "button", name="גלול שמאלה").click()
            last.scroll_into_view_if_needed()
            expect(last).to_be_in_viewport()
            target = page.get_by_role("button", name=re.compile("בחר יתרת תגמולי עובד עד 2000"))
            expect(target).to_be_visible()
            expect(target).to_be_enabled()
            # An abandoned partial allocation must not change the scenario.
            allocation = page.get_by_role("dialog", name="תכנון הקצאת כספים")
            expect(allocation).not_to_be_visible()
            target.evaluate("element => element.click()")
            expect(target).to_have_attribute("aria-pressed", "true")
            expect(allocation).to_be_visible()
            page.get_by_label("סכום להמרה").fill("1.00")
            page.get_by_label("תאריך ביצוע מתוכנן").fill("01/01/2027")
            page.get_by_role("button", name="בטל בחירה").click()
            expect(target).to_have_attribute("aria-pressed", "false")
            expect(allocation).not_to_be_visible()
            # Save two independently dated partial allocations in one explicit batch.
            page.get_by_role("button", name="בחר רכיבים מרובים").click()
            last.evaluate("element => element.click()")
            target.evaluate("element => element.click()")
            expect(allocation).not_to_be_visible()
            page.get_by_role("button", name="פתח תכנון לרכיבים שנבחרו (2)").click()
            expect(allocation).to_be_visible()
            action = allocation.get_by_label("יעד ההמרה")
            expect(action.locator('option[value="pension"]')).to_have_js_property("disabled", False)
            expect(action.locator('option[value="capital_asset"]')).to_have_js_property("disabled", True)
            page.get_by_label(re.compile("סכום תגמולי מעביד אחרי 2008")).fill("10.00")
            page.get_by_label(re.compile("תאריך תגמולי מעביד אחרי 2008")).fill("05/05/2031")
            page.get_by_label(re.compile("סכום תגמולי עובד עד 2000")).fill("60.00")
            page.get_by_label(re.compile("תאריך תגמולי עובד עד 2000")).fill("15/12/2026")
            submit = page.get_by_role("button", name="שמור 2 המרות בחלופה")
            expect(submit).to_be_enabled()
            submit.focus()
            submit.press("Enter")
            expect(page.get_by_text("קצבה מתוכננת", exact=False).first).to_be_visible()
            capture(page, "04b-furthest-component-rtl.png")
            capture(page, "05-scenario-a-saved-decision.png")

            page.get_by_text("יצירת חלופה חדשה", exact=True).click()
            page.get_by_label("שם חלופה חדשה").fill("חלופה ב - הון")
            page.get_by_role("button", name="צור ושמור חלופה").click()
            expect(page.get_by_role("button", name=re.compile("חלופה ב - הון"))).to_be_visible()
            page.get_by_label("מועד פרישה בחלופה").fill("02/01/2030")
            page.get_by_role("button", name="שמור מועד פרישה בחלופה").click()
            expect(page.get_by_label("מועד פרישה בחלופה")).to_have_value("02/01/2030")
            target = page.get_by_role("button", name=re.compile("בחר יתרת תגמולי עובד עד 2000"))
            expect(target).to_be_enabled()
            target.evaluate("element => element.click()")
            expect(target).to_have_attribute("aria-pressed", "true")
            page.get_by_label("יעד ההמרה").select_option("split")
            page.get_by_label("סכום לנכס הוני (₪)").fill("30.00")
            page.get_by_label("מועד הקצאה לנכס הוני").fill("20/01/2027")
            page.get_by_label("סכום להיוון מתוכנן (₪)").fill("20.00")
            page.get_by_label("מועד היוון מתוכנן").fill("21/01/2027")
            submit = page.get_by_role("button", name="שמור פיצול בחלופה")
            expect(submit).to_be_enabled()
            submit.focus()
            submit.press("Enter")
            expect(page.get_by_text("הקצאה לנכס הוני מתוכננת", exact=False).first).to_be_visible()
            expect(page.locator(".scenario-conversion__saved strong").filter(has_text="היוון מתוכנן").first).to_be_visible()
            # Editing is deliberate and preserves the source decision identity.
            page.locator(".scenario-conversion__saved", has_text="הקצאה לנכס הוני מתוכננת").get_by_role(
                "button", name="ערוך החלטה").click()
            page.get_by_label("סכום מתוכנן (₪)").fill("35.00")
            page.get_by_role("button", name="שמור שינוי").click()
            expect(page.get_by_text(re.compile("35.00 ₪")).first).to_be_visible()
            capture(page, "06-scenario-b-capital-decision.png")
            page.get_by_role("button", name="תכנן פיצויים").first.click()
            expect(page.get_by_label("החלטות פיצויים מתוך טבלת המוצרים")).to_be_visible()
            page.get_by_label("החלטה בחלופה").select_option("PLANNED_WITHDRAWAL")
            page.get_by_label("סכום משיכה מתוכנן").fill("40.00")
            page.get_by_label("מועד משיכה מתוכנן").fill("04/02/2027")
            page.get_by_role("button", name="שמור החלטות פיצויים בחלופה").click()
            expect(page.get_by_text("בחירה שמורה - תכנון בלבד")).to_be_visible()
            capture(page, "06b-inline-severance.png")
            page.get_by_role("button", name="סגור תכנון פיצויים").click()

            page.get_by_text("הנחות ייחודיות לחלופה (לפי הצורך)").click()
            page.get_by_label("נושא", exact=True).fill("הנחת רגישות")
            page.get_by_label("ערך ההנחה", exact=True).fill("2.5%")
            page.get_by_label("נימוק מקצועי", exact=True).fill("בדיקה סינתטית של חלופה ב")
            page.get_by_role("button", name="שמור הנחה לחלופה").click()
            expect(page.get_by_text("הנחת רגישות: 2.5%", exact=False)).to_be_visible()
            capture(page, "06c-scenario-specific-assumptions.png")



            scenarios = page.request.get(BASE + f"/api/clients/{client_id}/scenario-drafts")
            assert scenarios.ok, scenarios.text()
            saved = scenarios.json()
            assert len(saved) == 2, saved
            assert {item["name"]: item["retirement_date"] for item in saved} == {
                "חלופה א - קצבה": "2027-01-02",
                "חלופה ב - הון": "2030-01-02",
            }, saved
            assert sorted((s["name"], len(s["decisions"])) for s in saved) == [
                ("חלופה א - קצבה", 2), ("חלופה ב - הון", 2),
            ], saved
            first = next(s for s in saved if s["name"].startswith("חלופה א"))
            second = next(s for s in saved if s["name"].startswith("חלופה ב"))
            assert all(d["action"] == "pension" for d in first["decisions"])
            assert {d["amount"] for d in first["decisions"]} == {"10.00", "60.00"}
            assert {d["effective_date"] for d in first["decisions"]} == {"2026-12-15", "2031-05-05"}
            assert {d["action"] for d in second["decisions"]} == {"capital_asset", "capitalization_planned"}
            capital = next(d for d in second["decisions"] if d["action"] == "capital_asset")
            capitalization = next(d for d in second["decisions"] if d["action"] == "capitalization_planned")
            assert capitalization["amount"] == "20.00" and capitalization["effective_date"] == "2027-01-21"
            assert capital["amount"] == "35.00"
            assert capital["effective_date"] == "2027-01-20"

            page.reload(wait_until="networkidle")
            expect(page.get_by_role("heading", name="תכנון תרחישים")).to_be_visible()
            expect(page.get_by_role("button", name=re.compile("חלופה א - קצבה"))).to_be_visible()
            expect(page.get_by_role("button", name=re.compile("חלופה ב - הון"))).to_be_visible()

            # Persistence, alternative isolation and immutable original product evidence.
            persisted_response = page.request.get(BASE + f"/api/clients/{client_id}/scenario-drafts")
            assert persisted_response.ok, persisted_response.text()
            persisted = persisted_response.json()
            assert len(persisted) == 2, persisted
            for original in (first, second):
                matching = [item for item in persisted if item["scenario_id"] == original["scenario_id"]]
                assert len(matching) == 1 and matching[0]["decisions"] == original["decisions"], persisted
            original_products_response = page.request.get(BASE + f"/api/clients/{client_id}/pension-products")
            assert original_products_response.ok, original_products_response.text()
            assert original_products_response.json() == products, "SOURCE_DATA_CHANGED_BY_SCENARIO_PLANNING"

            page.get_by_role("button", name="5. תוצאות והשוואה").click()
            expect(page.get_by_role("heading", name="תוצאות והשוואה")).to_be_visible()
            expect(page.get_by_role("heading", name="השוואה מרכזית של חלופות")).to_be_visible()
            capture(page, "07-scenario-comparison.png")
            page.get_by_role("combobox", name="חלופה מועדפת").select_option(first["scenario_id"])
            page.get_by_label("נימוק מקצועי (לא חובה)").fill(
                "חלופת בדיקה סינתטית עם הקצאה לקצבה, ללא מס או נטו."
            )
            page.get_by_role("button", name="שמור בחירה").click()
            expect(page.get_by_text("בחירה שמורה:", exact=False)).to_be_visible()
            capture(page, "08-preferred-scenario.png")
            # The preferred choice must survive a fresh browser load, not just local React state.
            page.reload(wait_until="networkidle")
            page.get_by_role("button", name="5. תוצאות והשוואה").click()
            expect(page.get_by_role("combobox", name="חלופה מועדפת")).to_have_value(first["scenario_id"])
            expect(page.get_by_text("בחירה שמורה:", exact=False)).to_be_visible()


            page.get_by_role("button", name="הפק טיוטת תכנון פרישה").click()
            expect(page.get_by_role("heading", name="תכנון פרישה אישי")).to_be_visible(timeout=15000)
            expect(page.get_by_text("טיוטה - לא מסמך תכנון סופי")).to_be_visible()
            capture(page, "09-m12-draft-preview.png")

            if errors:
                raise AssertionError("BROWSER_RUNTIME_ERRORS: " + "; ".join(errors[:5]))
            print("BROWSER_WORKFLOW_PASS", json.dumps({
                "client_id": client_id,
                "product_count": len(products),
                "component_count": len(products[0]["components"]),
                "scenario_count": len(saved),
                "decisions": [first["decisions"][0]["action"], second["decisions"][0]["action"]],
                "screenshots": sorted(p.name for p in ARTIFACTS.glob("*.png")),
            }, ensure_ascii=False))
        except Exception:
            capture(page, "99-failure-last-screen.png")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    main()
