"""Hebrew RTL print-ready PDF for a read-only M12 draft snapshot."""
from io import BytesIO
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.sax.saxutils import escape
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, CondPageBreak

_FONT = "M12DejaVu"
_FONT_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")

_LABELS = {
    "not_currently_working": "אינו עובד כעת", "salaried_employee": "שכיר", "unknown": "לא ידוע",
    "self_employed": "עצמאי", "salaried_and_self_employed": "שכיר ועצמאי",
    "pension_fund": "קרן פנסיה", "provident_fund": "קופת גמל",
    "insurance_policy": "פוליסת ביטוח", "bank deposit": "פיקדון בנקאי",
    "investment account": "חשבון השקעות", "real estate": "מקרקעין",
    "private asset": "נכס פרטי", "monthly": "חודשי", "quarterly": "רבעוני",
    "annual": "שנתי", "gross": "ברוטו", "net": "נטו",
    "verified": "אומת", "unverified": "טרם אומת", "partially verified": "אומת חלקית",
    "verification not applicable": "אימות אינו חל",
    "collected - not yet reviewed": "נאסף וטרם נבדק", "reviewed": "נבדק", "missing": "חסר",
    "open": "פתוח", "resolved": "נפתר", "needs_revalidation": "נדרשת בדיקה מחדש",
    "draft": "טיוטה", "pension": "קצבה", "capital_asset": "הקצאה לנכס הוני",
    "capitalization_planned": "היוון מתוכנן (ללא חישוב תקבול)",
    "grant": "מענק", "pension_component": "רכיב מוצר פנסיוני",
    "PLANNED_WITHDRAWAL": "משיכת פיצויים מתוכננת",
    "PLANNED_PENSION_CONTINUITY": "רצף קצבה מתוכנן",
    "PLANNED_SEVERANCE_CONTINUITY": "רצף פיצויים מתוכנן",
    "UNDECIDED": "טרם הוחלט", "DRAFT_ONLY": "תכנון בלבד, ללא ביצוע",
    "BLOCKED_SOURCE_STALE": "מקור השתנה, נדרש אימות מחדש",
    "BLOCKED_SCENARIO_VERSION_STALE": "גרסת חלופה השתנתה, נדרש אימות מחדש",
    "BLOCKED_SCENARIO_NOT_ACTIVE": "חלופה לא פעילה",
    "BLOCKED_SOURCE_MISSING_OR_FOREIGN": "המקור אינו זמין או אינו משויך לתיק",
    "BLOCKED_COMPONENT_OVERALLOCATED": "הקצאה חורגת מיתרת הרכיב",
    "BLOCKED_GRANT_COMPONENT_OVERLAP_UNRECONCILED": "חפיפה בלתי מיושבת בין מענק לרכיב פיצויים",
    "פיצויים_מעסיק_נוכחי": "פיצויים מעסיק נוכחי",
    "פיצויים_לאחר_התחשבנות": "פיצויים לאחר התחשבנות",
    "פיצויים_שלא_עברו_התחשבנות": "פיצויים שלא עברו התחשבנות",
    "פיצויים_ממעסיקים_קודמים_רצף_זכויות": "פיצויים קודמים - רצף זכויות",
    "פיצויים_ממעסיקים_קודמים_רצף_קצבה": "פיצויים קודמים - רצף קצבה",
    "תגמולי_עובד_עד_2000": "תגמולי עובד עד 2000",
    "תגמולי_עובד_אחרי_2000": "תגמולי עובד אחרי 2000",
    "תגמולי_עובד_אחרי_2008_לא_משלמת": "תגמולי עובד אחרי 2008 - לא משלמת",
    "תגמולי_מעביד_עד_2000": "תגמולי מעביד עד 2000",
    "תגמולי_מעביד_אחרי_2000": "תגמולי מעביד אחרי 2000",
    "תגמולי_מעביד_אחרי_2008_לא_משלמת": "תגמולי מעביד אחרי 2008 - לא משלמת",
}

def _he(value):
    if value is None or value == "":
        return "לא נמסר"
    return _LABELS.get(str(value), str(value))

def _date(value):
    """Display source dates in DD/MM/YYYY while retaining ISO in storage/API."""
    if value is None or value == "":
        return "לא נמסר"
    from datetime import date as _date_type
    if isinstance(value, _date_type):
        return value.strftime("%d/%m/%Y")
    text = str(value)
    try:
        return _date_type.fromisoformat(text[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return text

def _money(value):
    """Format existing source amounts without converting absence to zero."""
    if value is None or value == "":
        return "לא נמסר"
    try:
        n = Decimal(str(value))
        return f"{n:,.2f} ₪" if n.is_finite() else "נתון לא תקין"
    except (InvalidOperation, ValueError):
        return "נתון לא תקין"

def _p(value, font_size=9, keep_next=False):
    text = "לא נמסר" if value is None or value == "" else str(value)
    return Paragraph(escape(get_display(text)), ParagraphStyle(
        "rtl", fontName=_FONT, fontSize=font_size, leading=font_size*1.65,
        alignment=TA_RIGHT, textColor=colors.HexColor("#273849"), spaceAfter=3,
        keepWithNext=keep_next))

def render_pdf(doc: dict) -> bytes:
    if _FONT not in pdfmetrics.getRegisteredFontNames():
        if not _FONT_PATH.is_file(): raise RuntimeError("M12_FONT_NOT_AVAILABLE")
        pdfmetrics.registerFont(TTFont(_FONT, str(_FONT_PATH)))
    stream = BytesIO()
    layout = SimpleDocTemplate(stream, pagesize=A4, rightMargin=36, leftMargin=36,
                               topMargin=37, bottomMargin=37, title="טיוטת תכנון פרישה")
    story = []
    def section(label):
        story.append(CondPageBreak(95))
        story.append(Spacer(1, 6))
        story.append(_p(label, 12))
    def table(headers, rows):
        if not rows: rows = [["אין נתונים"] + [""]*(len(headers)-1)]
        body = [[_p(value, 8) for value in reversed(headers)]]
        body += [[_p(value, 8) for value in reversed(row)] for row in rows]
        item = Table(body, colWidths=[(A4[0]-72)/len(headers)]*len(headers),
                     hAlign="RIGHT", repeatRows=1, splitByRow=1)
        item.setStyle(TableStyle([
            ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#e5edf4")),
            ("GRID",(0,0),(-1,-1),0.3,colors.HexColor("#bdc7d0")),
            ("VALIGN",(0,0),(-1,-1),"TOP"),
            ("TOPPADDING",(0,0),(-1,-1),5),
            ("BOTTOMPADDING",(0,0),(-1,-1),5)]))
        story.append(item)
    story += [_p("טיוטת תכנון פרישה",19),
              _p("מסמך עבודה בלבד. אין לראות בו תכנון סופי או אישור תקינות חישובים."),
              _p("מועד הפקה: "+_date(doc["generated_at"])+" "+doc["generated_at"][11:16]+" UTC")]
    gross_month = doc.get("gross_month")
    if gross_month:
        section("הכנסה ברוטו בחודש שנבחר")
        year, month = gross_month["month"].split("-")
        if gross_month["state"] == "COMPLETE":
            message = _money(gross_month["gross_ils"]) + " ברוטו. אומדן תכנוני, לפני מס."
        elif gross_month["state"] == "PARTIAL_MONTH":
            message = "חודש חלקי: אין אומדן ברוטו לחודש זה."
        else:
            message = "לא ניתן להציג אומדן ברוטו לחודש זה."
        table(["חודש", "הכנסה ברוטו בחלופה המועדפת"], [[month + "/" + year, message]])
    client=doc["client"]
    retirement = ("תאריך "+_date(client["planned_retirement_date"]) if client["planned_retirement_date"]
                  else "גיל "+str(client["planned_retirement_age"])
                  if client["planned_retirement_age"] is not None else "לא נמסר")
    section("פרטי הלקוח")
    table(["שם","מצב תעסוקה","פרישה מתוכננת"],
          [[client["name"],_he(client.get("employment_status")),retirement]])
    section("מוצרים פנסיוניים - נתוני מקור")
    table(["מוצר","גוף מנהל","סוג","יתרה מדווחת ₪","מועד נתונים","אימות"],
          [[p["name"],p["provider"],_he(p["type"]),(_money(p["reported_total"]) if p.get("reported_total") is not None
              else ("לא נמסרה יתרה כוללת. יתרות הרכיבים מפורטות בטבלה." if p.get("components") else "לא נמסרה יתרה כוללת.")),_date(p["statement_date"]),_he(p["verification"])]
           for p in doc["pension_products"]])
    component_rows = [
        [p["name"], _he(c["component"]), _money(c["balance"])]
        for p in doc["pension_products"] for c in p.get("components", [])
    ]
    if component_rows:
        section("יתרות רכיבים מדווחות - ללא חישוב יתרה מצרפית")
        table(["מוצר", "רכיב", "יתרת רכיב ₪"], component_rows)
    fixation = doc.get("fixation_summary")
    if fixation:
        pensions = fixation["saved_pensions"]
        unavailable = fixation["source_state"] == "UNAVAILABLE"
        simulation = fixation["simulation"]
        if pensions or unavailable:
            section("קצבאות שמורות")
            if unavailable:
                story.append(_p("לא ניתן להציג את הקצבאות השמורות."))
            if pensions:
                table(["משלם הקצבה", "מקור", "סכום חודשי", "תחילת קצבה"], [
                    [row["payer_name"], "המרת יתרה" if row["origin"] == "conversion" else "הזנה ידנית",
                     _money(row["monthly_amount_ils"]), _date(row["start_date"])]
                    for row in pensions
                ])
            if not simulation:
                story.append(_p("לא חושב פטור לקצבה בטיוטה זו."))
        if simulation:
            section("קיבוע זכויות: תוצאת סימולציה")
            table(["תקרת פטור חודשית", "יתרת הון פטור", "שיעור הפטור מתקרת הקצבה המזכה"], [[
                _money(simulation["monthly_exemption_ceiling_ils"]),
                _money(simulation["remaining_exempt_capital_ils"]),
                simulation["exemption_rate_percent"] + "%",
            ]])
    section("נכסי הון")
    table(["נכס","סוג","שווי ידוע ₪","מועד נתונים","אימות"],
          [[a["name"],_he(a["category"]),_money(a["value"]),_date(a["value_date"]),_he(a["verification"])]
           for a in doc["capital_assets"]])
    section("הכנסות והוצאות מדווחות (ללא תחזית)")
    table(["סוג","תיאור","סכום ₪","תדירות","אימות"],
          [[kind,x["name"],_money(x["amount"]),_he(x["frequency"]),_he(x["verification"])]
           for kind,items in (("הכנסה",doc["incomes"]),("הוצאה",doc["expenses"])) for x in items])
    section("חלופה מועדפת")
    preferred=doc["preferred"]
    if preferred:
        story.append(_p(preferred["name"]+(" - נדרשת בדיקה מחדש" if preferred["outdated"] else "")))
        rationale_label = "נימוק הבחירה הקודמת: " if preferred["outdated"] else "נימוק מקצועי: "
        story.append(_p(rationale_label + (preferred["rationale"] or "לא נרשם")))
    else: story.append(_p("לא נבחרה חלופה מועדפת."))
    preference_suffix = " (נבחרה בגרסה קודמת)" if preferred and preferred["outdated"] else " (מועדפת)"
    section("חלופות והחלטות")
    for scenario in doc["scenarios"]:
        story.append(_p(scenario["name"]+(preference_suffix if scenario["preferred"] else "")
                        +(" - מחייבת אימות" if scenario["status"]=="needs_revalidation" else "")))
        story.append(_p("מועד פרישה בחלופה: " + (_date(scenario.get("retirement_date")) if scenario.get("retirement_date") else "טרם נקבע")))
        table(["מוצר / מקור", "רכיב","החלטה","סכום שהוזן ₪","מועד","מצב"],
              [[d.get("source_product_name") or d.get("source_product_id"),_he(d["component"]),_he(d["action"]),
                _money(d["declared_amount"]),_date(d["effective_date"]),
                _he(d["validation_state"]) + (" - דרוש אימות" if d["validation_state"] == "needs_revalidation" else "")] for d in scenario["decisions"]])
        choices = scenario.get("severance_planning_decisions", [])
        if choices:
            story.append(_p("החלטות פיצויים והמשכיות - תכנון בלבד, ללא חישוב תקבול", 10))
            table(["סוג מקור", "מזהה מקור", "החלטה", "סכום מתוכנן ₪", "מועד", "מצב"], [
                [_he(c["source_kind"]), c["source_id"], _he(c["choice"]),
                 _money(c.get("planned_amount_ils")), _date(c.get("planned_date")),
                 _he(c.get("state")) + (" - דרוש אימות" if c.get("state") != "DRAFT_ONLY" else "")]
                for c in choices
            ])
        if any(d["action"] == "capitalization_planned" for d in scenario["decisions"]):
            story.append(_p("היוון מתוכנן הוא החלטת תכנון בלבד. לא חושב תקבול מהיוון.", 9))
        for assumption in scenario.get("scenario_specific_assumptions", []):
            story.append(_p("הנחה ייחודית: " + assumption["title"] + " - " + assumption["value"]
                            + " (נימוק: " + assumption["rationale"] + ")"))
    if not doc["scenarios"]: story.append(_p("אין חלופות פעילות."))
    if doc["scenarios"]:
        section("השוואת החלטות תכנון בין החלופות")
        story.append(_p("הטבלה מציגה מספר החלטות, לא סכומי קצבה או הון."))
        table(["חלופה", "סה״כ החלטות", "מהן לקצבה", "מהן להון", "מהן להיוון"], [
            [scenario["name"] + (preference_suffix if scenario["preferred"] else ""),
             str(len(scenario["decisions"])),
             str(sum(1 for d in scenario["decisions"] if d["action"] == "pension")),
             str(sum(1 for d in scenario["decisions"] if d["action"] == "capital_asset")),
             str(sum(1 for d in scenario["decisions"] if d["action"] == "capitalization_planned"))]
            for scenario in doc["scenarios"]
        ])
    unified = doc.get("unified_financial_results")
    if unified:
        section("תוצאות מאוחדות לחלופה - אומדן וראיות בלבד")
        story.append(_p("גרסת חלופה: " + str(unified["scenario_version"])))
        names = {
            "pension_gross": "תחזית קצבה ברוטו מהחלטות החלופה",
            "capital": "הקרנת הון עצמאי",
            "severance": "פיצויים ומענקים",
            "fixation_tax": "קיבוע זכויות ומס",
            "monthly_cashflow": "תזרים ברוטו חודשי",
            "scenario_comparison": "השוואת חלופות",
        }
        state_labels = {
            "BLOCKED": "חסום", "NOT_REQUESTED": "לא התבקש",
            "NONBINDING_ESTIMATE": "אומדן לא מחייב",
            "NONBINDING_GROSS": "ברוטו לא מחייב",
            "NONBINDING_PROJECTION": "הקרנה לא מחייבת",
            "NONBINDING_TAX_SIMULATION": "סימולציית קיבוע, לא אישור רשמי",
        }
        result_rows = []
        for key, label in names.items():
            cell = unified["domains"][key]
            numeric = "לא הוכרה תוצאה מספרית"
            value = cell.get("result")
            if key == "pension_gross" and isinstance(value, dict):
                amount = value.get("monthly_pension_gross_total_ils")
                if amount is not None:
                    numeric = _money(amount) + " ברוטו לחודש"
            if key == "capital" and isinstance(value, dict):
                projection = value.get("projection")
                if isinstance(projection, dict):
                    numeric = "הוקרנו " + str(len(projection.get("projected_sources", []))) + " נכסים עצמאיים"
            if key == "monthly_cashflow" and gross_month and gross_month["state"] == "COMPLETE":
                numeric = "מוצג בראש הדוח לחודש שנבחר"
            if key == "fixation_tax" and isinstance(value, dict):
                native = value.get("fixation_result")
                if isinstance(native, dict) and native.get("monthly_exempt_pension") is not None:
                    numeric = "פטור קצבה מחושב בסימולציה: " + _money(native["monthly_exempt_pension"])
            result_rows.append([label, state_labels[cell["state"]], numeric])
        result_rows.append(["הכנסה נטו", "חסום", "לא חושב מס מלא"])
        table(["תחום", "מצב", "תוצאה"], result_rows)
        for key, label in names.items():
            reasons = unified["domains"][key].get("blockers", [])
            if reasons:
                story.append(_p(label + " - חסום עד השלמת בדיקות המקור והכשירות. פירוט מקצועי בסביבת העבודה.", 8))
        net_reasons = unified["net_income"].get("blockers", [])
        if net_reasons:
            story.append(_p("הכנסה נטו - לא הופקה בהיעדר חישוב מס אישי מאומת.", 8))
        severance_planning = unified["domains"]["severance"].get("planning")
        if severance_planning:
            section("בחירות פיצויים בתכנון - ללא אישור תשלום או פטור")
            table(["סוג מקור", "בחירה", "סכום מתוכנן", "מצב"], [
                [row["source_kind"], row["choice"], _money(row["planned_amount_ils"]), row["state"]]
                for row in severance_planning.get("choices", [])
            ])
        events = unified.get("planning_cashflow_events", [])
        withdrawal = unified.get("hypothetical_withdrawal_simulation")
        if isinstance(withdrawal, dict):
            capacity_rows = [r for r in withdrawal.get("capital_at_source_reference", [])
                             if r["state"] == "HYPOTHETICAL_AT_SOURCE_REFERENCE"]
            if capacity_rows:
                section("יתרה מתוכננת לאחר הקצאה - לפי מועד נתוני המקור")
                table(["מזהה החלטה", "יתרת מקור", "משיכה מתוכננת", "יתרה לאחר הקצאות"], [
                    [r["decision_id"], _money(r["source_balance_at_reference_ils"]),
                     _money(r["planned_withdrawal_ils"]),
                     _money(r["source_balance_after_all_scenario_allocations_ils"])]
                    for r in capacity_rows
                ])
                story.append(_p("היתרה היא סימולציה במועד נתוני המקור בלבד; אינה אישור משיכה או הקרנה למועד עתידי.", 8))
            receipt_rows = withdrawal.get("dated_planning_receipts", [])
            if receipt_rows:
                section("תקבולים מתוכננים לפי חודש - ללא ביצוע בפועל")
                table(["חודש", "החלטה", "תקבול תכנוני"], [
                    [r["month"], r["decision_id"], _money(r["planned_receipt_ils"])]
                    for r in receipt_rows
                ])
        overlay = unified.get("planning_cashflow_overlay")
        if isinstance(overlay, dict) and overlay.get("state") == "NONBINDING_PLANNING_INFLOW":
            section("תזרים תכנוני ברוטו - ללא מס ונטו")
            table(["חודש", "הכנסות ברוטו", "תקבול הוני מתוכנן", "סך תכנוני"], [
                [row["month"], _money(row["existing_gross_income_ils"]),
                 _money(row["hypothetical_capital_receipts_ils"]),
                 _money(row["total_hypothetical_gross_inflow_ils"])]
                for row in overlay["rows"]
            ])
        if events:
            section("פעולות הון ופיצויים מתוכננות - לא תשלומים בפועל")
            table(["מקור", "מועד מתוכנן", "סכום תכנוני", "מצב"], [
                [row["source_kind"], _date(row["event_date"]),
                 _money(row["hypothetical_amount_ils"]), row["state"]]
                for row in events
            ])
        story.append(_p("זהו נספח תכנוני. אינו מהווה אישור מוסדי, אישור רשות המסים או תוכנית סופית."))
    section("הנחות כלליות של המתכנן (הנחות ייחודיות מוצגות בכל חלופה)")
    for a in doc["assumptions"]: story.append(_p(a["title"]+": "+a["value"]))
    if not doc["assumptions"]: story.append(_p("לא תועדו הנחות כלליות."))
    section("מידע חסר")
    for m in doc["missing_information"]: story.append(_p(m["label"]+" - "+_he(m["status"])))
    if not doc["missing_information"]: story.append(_p("לא נרשם מידע חסר; אין בכך אישור לשלמות התיק."))
    section("אזהרות")
    for warning in doc["warnings"]: story.append(_p("• "+warning))
    if not unified:
        story.append(_p("לא חושבו בדוח קצבאות, מס, פטורים, תזרים או תשואות.",8))
    else:
        story.append(_p("לא חושבו בדוח מס אישי מלא, נטו או פטורים חדשים.",8))
    layout.build(story)
    pdf=stream.getvalue()
    if not pdf.startswith(b"%PDF") or len(pdf)<600: raise RuntimeError("M12_PDF_INVALID")
    return pdf
