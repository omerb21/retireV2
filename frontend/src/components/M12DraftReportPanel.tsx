import { useEffect, useRef, useState } from "react";
import { loadM12Draft, downloadM12DraftPdf, type M12Draft } from "../api/m12DraftReportApi";
import { readStage6GrossResultsCapability } from "../api/scenarioStage6Api";
import { heLabel } from "../i18n/he";
import { portfolioComponentLabel } from "./portfolioComponentColumns";

interface Props { clientId: number; }
const missing = "לא תועד";
const cell = (value: string | number | null | undefined) =>
  value === null || value === undefined || value === "" ? missing : String(value);
const amount = (value: string | null | undefined) => {
  if (value == null || value === "") return missing;
  const match = /^(-?)([0-9]+)(?:\.([0-9]+))?$/.exec(value);
  if (!match) return missing;
  const fraction = match[3]?.replace(/0+$/, "");
  return `${match[1]}${BigInt(match[2]).toLocaleString("he-IL")}${fraction ? `.${fraction}` : ""} ₪`;
};
const date = (value: string | null | undefined) => {
  if (!value) return missing;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value;
};
const action = (value: string) => value === "pension" ? "קצבה" : value === "capital_asset" ? "הון" : heLabel(value);

export function M12DraftReportPanel({ clientId }: Props) {
  const [grossFor, setGrossFor] = useState<number | null>(null);
  const [month, setMonth] = useState("");
  const monthEnabled = grossFor === clientId;
  const requestedMonth = monthEnabled && month ? month : undefined;
  const [draft, setDraft] = useState<M12Draft | null>(null);
  const [loadedFor, setLoadedFor] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [downloading, setDownloading] = useState(false);
  const generation = useRef(0);
  useEffect(() => {
    ++generation.current;
    setDraft(null);
    setLoadedFor(null);
    setError(null);
    setLoading(false);
    setDownloading(false);
    setGrossFor(null);
    setMonth("");
    const controller = new AbortController();
    void readStage6GrossResultsCapability(clientId, controller.signal).then(enabled => {
      if (enabled && !controller.signal.aborted) setGrossFor(clientId);
    }).catch(() => {});
    return () => { ++generation.current; controller.abort(); };
  }, [clientId]);
  function changeMonth(value: string) {
    ++generation.current;
    setMonth(value); setDraft(null); setError(null); setLoading(false); setDownloading(false);
  }
  async function open() {
    const epoch = ++generation.current;
    setLoading(true); setError(null); setDraft(null); setDownloading(false);
    const controller = new AbortController();
    try {
      const data = await loadM12Draft(clientId, controller.signal, requestedMonth);
      if (epoch !== generation.current) return;
      setDraft(data); setLoadedFor(clientId);
    } catch (reason) {
      if (epoch === generation.current)
        setError(reason instanceof Error ? reason.message : "טעינת הטיוטה נכשלה");
    } finally {
      if (epoch === generation.current) setLoading(false);
    }
  }
  const current = loadedFor === clientId && draft?.gross_month?.month === requestedMonth ? draft : null;
  const financial = current?.unified_financial_results;
  const fixation = current?.fixation_summary;
  const exemption = fixation?.simulation;

  const pensionDomain = financial?.domains?.pension_gross;
  const pensionResult = pensionDomain?.result && typeof pensionDomain.result === "object"
    ? pensionDomain.result as Record<string, unknown> : null;
  const pensionGross = pensionDomain?.state === "NONBINDING_ESTIMATE"
    && typeof pensionResult?.monthly_pension_gross_total_ils === "string"
    && /^[0-9]+(?:[.][0-9]+)?$/.test(pensionResult.monthly_pension_gross_total_ils)
    ? pensionResult.monthly_pension_gross_total_ils : null;
  const receipts = financial?.hypothetical_withdrawal_simulation?.dated_planning_receipts ?? [];
  return <section aria-label="טיוטת תוכנית פרישה" className="m12-draft-control">
    {monthEnabled && <div dir="rtl">
      <label>חודש לתזרים ברוטו (לא חובה){" "}
        <input type="month" min="0001-01" max="9999-12" dir="ltr"
          value={month} onChange={event => changeMonth(event.target.value)} />
      </label>{" "}
      {month && <button type="button" onClick={() => changeMonth("")}>נקה חודש</button>}
    </div>}
    <button type="button" onClick={() => void open()} disabled={loading}>
      {loading ? "טוען טיוטה..." : "הפק טיוטת תכנון פרישה"}
    </button>
    {error && <p role="alert">{error}</p>}
    {current && <>
      <p>תצוגה מקדימה. המסמך הוא טיוטה בלבד ואינו מאשר חישובים.</p>
      <button type="button" disabled={downloading} onClick={() => {
        const epoch = generation.current;
        setDownloading(true);
        setError(null);
        void downloadM12DraftPdf(clientId, requestedMonth, current.preview_fingerprint).then(blob => {
          if (generation.current !== epoch) return;
          const url = URL.createObjectURL(blob);
          const link = document.createElement("a");
          link.href = url;
          link.download = "retirement-draft.pdf";
          link.click();
          window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        }).catch(reason => {
          if (generation.current === epoch) setError(reason instanceof Error ? reason.message : "הפקת PDF נכשלה");
        }).finally(() => {
          if (generation.current === epoch) setDownloading(false);
        });
      }}>
        {downloading ? "מכין PDF..." : "הורד טיוטת תכנון פרישה (PDF)"}
      </button>
      <style>{`
        .m12-draft-page { direction: rtl; text-align: right; font-family: Arial, "Noto Sans Hebrew", sans-serif;
          color: #172a39; max-width: 800px; margin: 20px auto; padding: 30px;
          background: white; line-height: 1.5; }
        .m12-draft-page h1 { border-bottom: 2px solid #1c526f; padding-bottom: 12px; }
        .m12-draft-page h2 { margin-top: 24px; color: #1c526f; }
        .m12-draft-page table { width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 13px; }
        .m12-draft-page th, .m12-draft-page td { padding: 8px; border: 1px solid #d7dfe5; text-align: right; }
        .m12-draft-page th { background: #f0f5f8; }
        .m12-draft-page .m12-warning { border-right: 3px solid #b67a27; padding: 8px 12px; background: #fff7eb; }
        .m12-draft-page .m12-draft-watermark { font-weight: bold; font-size: 19px; color: #8c4a4a; }
        @media print {
          @page { size: A4; margin: 15mm; }
          body * { visibility: hidden !important; }
          .m12-draft-page, .m12-draft-page * { visibility: visible !important; }
          .m12-draft-page { position: absolute; top: 0; right: 0; width: 100%; max-width: none;
            margin: 0; padding: 0; color: #111; }
          .m12-draft-page section, .m12-draft-page table { break-inside: avoid; }
          .m12-draft-page tr { break-inside: avoid; }
          .m12-draft-page .m12-warning { border: 1px solid #b67a27; }
        }
      `}</style>
      <article className="m12-draft-page" dir="rtl" lang="he" aria-label="תצוגה מקדימה של טיוטת תכנון פרישה">
        <p className="m12-draft-watermark">טיוטה - לא מסמך תכנון סופי</p>
        <h1>תכנון פרישה אישי</h1>
        <p>תאריך הפקה: {new Date(current.generated_at).toLocaleDateString("he-IL")}</p>
        {current.gross_month && <section aria-label="הכנסה ברוטו בחודש שנבחר">
          <h2>הכנסה ברוטו בחודש שנבחר</h2>
          <p>חודש: <bdi>{current.gross_month.month.slice(5)}/{current.gross_month.month.slice(0,4)}</bdi></p>
          {current.gross_month.state === "COMPLETE"
            ? <p>בחלופה המועדפת: <strong>{amount(current.gross_month.gross_ils)}</strong> ברוטו. אומדן תכנוני, לפני מס.</p>
            : <p className="m12-warning">{current.gross_month.state === "PARTIAL_MONTH"
               ? "חודש חלקי: אין אומדן ברוטו לחודש זה."
               : "לא ניתן להציג אומדן ברוטו לחודש זה."}</p>}
        </section>}
        <section>
          <h2>פרטי הלקוח</h2>
          <p><strong>שם:</strong> {cell(current.client.name)}</p>
          <p><strong>תאריך לידה:</strong> {date(current.client.birth_date)}</p>
          <p><strong>מועד פרישה מתוכנן:</strong> {date(current.client.planned_retirement_date)}
            {current.client.planned_retirement_age != null ? ` (גיל ${current.client.planned_retirement_age})` : ""}</p>
          <p><strong>מצב תעסוקה:</strong> {heLabel(current.client.employment_status, missing)}</p>
        </section>
        <section><h2>מוצרים פנסיוניים</h2>
          <table><thead><tr><th>מוצר</th><th>גוף מנהל</th><th>סוג</th><th>יתרה מדווחת</th><th>תאריך</th><th>סטטוס</th></tr></thead>
            <tbody>{current.pension_products.length ? current.pension_products.map((p, i) =>
              <tr key={i}><td>{p.name}</td><td>{cell(p.provider)}</td><td>{heLabel(p.type)}</td>
                <td>{p.reported_total == null ? ((p.components?.length ?? 0) > 0 ? "לא נמסרה יתרה כוללת. יתרות הרכיבים מפורטות בטבלה." : "לא נמסרה יתרה כוללת.") : amount(p.reported_total)}</td><td>{date(p.statement_date)}</td><td>{heLabel(p.verification)}</td></tr>) :
              <tr><td colSpan={6}>{missing}</td></tr>}</tbody></table>
          {current.pension_products.some(p => (p.components?.length ?? 0) > 0) &&
            <><h3>יתרות רכיבים מדווחות, ללא סיכום כפול</h3>
              <table><thead><tr><th>מוצר</th><th>רכיב</th><th>יתרה מדווחת</th></tr></thead>
                <tbody>{current.pension_products.flatMap((p,i) => (p.components ?? []).map((c,j) =>
                  <tr key={`${i}:${j}`}><td>{p.name}</td>
                    <td>{portfolioComponentLabel(c.component)}</td><td>{amount(c.balance)}</td></tr>))}</tbody>
              </table>
            </>}
        </section>
        {fixation && (fixation.saved_pensions.length > 0 || fixation.source_state === "UNAVAILABLE") &&
          <section aria-labelledby="m12-saved-pensions"><h2 id="m12-saved-pensions">קצבאות שמורות</h2>
            {fixation.source_state === "UNAVAILABLE" && <p>לא ניתן להציג את הקצבאות השמורות.</p>}
            {fixation.saved_pensions.length > 0 &&
              <table><thead><tr><th>משלם הקצבה</th><th>מקור</th><th>סכום חודשי</th><th>תחילת קצבה</th></tr></thead>
                <tbody>{fixation.saved_pensions.map((row, i)=><tr key={i}>
                  <td>{cell(row.payer_name)}</td><td>{row.origin === "conversion" ? "המרת יתרה" : "הזנה ידנית"}</td>
                  <td>{amount(row.monthly_amount_ils)}</td><td>{date(row.start_date)}</td>
                </tr>)}</tbody>
              </table>}
            {!exemption && <p>לא חושב פטור לקצבה בטיוטה זו.</p>}
          </section>}
        {exemption &&
          <section aria-labelledby="m12-fixation-simulation"><h2 id="m12-fixation-simulation">קיבוע זכויות: תוצאת סימולציה</h2>
            <dl>
              <dt>תקרת פטור חודשית</dt><dd>{amount(exemption.monthly_exemption_ceiling_ils)}</dd>
              <dt>יתרת הון פטור</dt><dd>{amount(exemption.remaining_exempt_capital_ils)}</dd>
              <dt>שיעור הפטור מתקרת הקצבה המזכה</dt><dd>{exemption.exemption_rate_percent}%</dd>
            </dl>
          </section>}
        <section><h2>נכסי הון</h2>
          <table><thead><tr><th>נכס</th><th>סוג</th><th>שווי מדווח</th><th>תאריך</th><th>אימות</th></tr></thead>
            <tbody>{current.capital_assets.length ? current.capital_assets.map((a,i)=>
              <tr key={i}><td>{a.name}</td><td>{heLabel(a.category)}</td><td>{amount(a.value)}</td>
                <td>{date(a.value_date)}</td><td>{heLabel(a.verification)}</td></tr>) :
              <tr><td colSpan={5}>{missing}</td></tr>}</tbody></table>
        </section>
        <section><h2>הכנסות והוצאות שוטפות מדווחות</h2>
          <table><thead><tr><th>סוג</th><th>פריט</th><th>סכום מדווח</th><th>תדירות</th><th>אימות</th></tr></thead>
          <tbody>{[...current.incomes.map(i=>({kind:"הכנסה",name:i.name,amount:i.amount,frequency:i.frequency,verification:i.verification})),
            ...current.expenses.map(e=>({kind:"הוצאה",name:e.name,amount:e.amount,frequency:e.frequency,verification:e.verification}))].map((row,i)=>
              <tr key={i}><td>{row.kind}</td><td>{row.name}</td><td>{amount(row.amount)}</td><td>{heLabel(row.frequency)}</td><td>{heLabel(row.verification)}</td></tr>)}
          {!current.incomes.length && !current.expenses.length && <tr><td colSpan={5}>{missing}</td></tr>}</tbody></table>
          <p>הסכומים הם נתונים מדווחים, אינם תחזית ואינם מסוכמים לתזרים מחושב.</p>
        </section>
        <section><h2>חלופה מועדפת ונימוק</h2>
          {current.preferred ? <>
            <p><strong>חלופה:</strong> {current.preferred.name}</p>
            <p><strong>גרסה בעת הבחירה:</strong> {current.preferred.version_at_selection}</p>
            <p><strong>{current.preferred.outdated ? "נימוק הבחירה הקודמת:" : "נימוק המתכנן:"}</strong> {cell(current.preferred.rationale)}</p>
            {current.preferred.outdated && <p className="m12-warning">הבחירה אינה עדכנית ודורשת בדיקה מחדש.</p>}
          </> : <p className="m12-warning">לא תועדה חלופה מועדפת.</p>}
        </section>
        <section><h2>חלופות והחלטות תכנון</h2>
          {current.scenarios.length ? current.scenarios.map((s,i)=><section key={i}>
            <h3>{s.name}{s.preferred ? (current.preferred?.outdated ? " (נבחרה בגרסה קודמת)" : " (מועדפת)") : ""} - גרסה {s.version}</h3>
            {s.retirement_date && <p>מועד פרישה בחלופה: {date(s.retirement_date)}</p>}
             {s.status !== "draft" && <p className="m12-warning">סטטוס חלופה: {heLabel(s.status)}</p>}
            <table><thead><tr><th>מוצר / מקור</th><th>רכיב</th><th>פעולה</th><th>סכום הצהרה</th><th>מועד</th><th>מצב אימות</th></tr></thead>
              <tbody>{s.decisions.length ? s.decisions.map((d,j)=><tr key={j}>
                <td>{d.source_product_name ?? d.source_product_id ?? missing}</td><td>{portfolioComponentLabel(d.component)}</td><td>{action(d.action)}</td><td>{amount(d.declared_amount)}</td>
                <td>{date(d.effective_date)}</td><td>{heLabel(d.validation_state)} - לא תוצאת חישוב{d.validation_state === "needs_revalidation" ? " - החלטה טעונה בדיקה מחדש" : ""}</td>
              </tr>) : <tr><td colSpan={6}>לא תועדו החלטות בחלופה.</td></tr>}</tbody></table>
            {s.decisions.some(d => d.action === "capitalization_planned") &&
              <p>היוון מתוכנן הוא החלטת תכנון בלבד. לא חושב תקבול מהיוון.</p>}
            {!!s.severance_planning_decisions?.length && <>
              <h4>החלטות פיצויים והמשכיות - ללא חישוב תקבול</h4>
              <table><thead><tr><th>סוג מקור</th><th>מזהה מקור</th><th>החלטה</th>
                <th>סכום מתוכנן</th><th>מועד</th><th>מצב</th></tr></thead>
                <tbody>{s.severance_planning_decisions.map((c,j) => <tr key={j}>
                  <td>{heLabel(c.source_kind)}</td><td>{c.source_id}</td>
                  <td>{heLabel(c.choice)}</td><td>{amount(c.planned_amount_ils)}</td>
                  <td>{date(c.planned_date)}</td>
                  <td>{heLabel(c.state)}{c.state !== "DRAFT_ONLY" ? " - דרוש אימות" : ""}</td>
                </tr>)}</tbody></table>
            </>}
            {!!s.scenario_specific_assumptions?.length && <>
              <h4>הנחות ייחודיות לחלופה</h4>
              <ul>{s.scenario_specific_assumptions.map((a,j) =>
                <li key={j}>{a.title}: {a.value}{a.rationale ? ` (נימוק: ${a.rationale})` : ""}</li>)}</ul>
            </>}
          </section>) : <p>{missing}</p>}
        </section>
        {current.scenarios.length > 0 &&
          <section aria-labelledby="m12-compare-decisions"><h2 id="m12-compare-decisions">השוואת החלטות תכנון בין החלופות</h2>
            <p>הטבלה מציגה מספר החלטות, לא סכומי קצבה או הון.</p>
            <table><thead><tr><th>חלופה</th><th>סה״כ החלטות</th><th>מהן לקצבה</th><th>מהן להון</th><th>מהן להיוון</th></tr></thead>
              <tbody>{current.scenarios.map((s, i) => <tr key={s.scenario_id ?? i}>
                <td>{s.name}{s.preferred ? (current.preferred?.outdated ? " (נבחרה בגרסה קודמת)" : " (מועדפת)") : ""}</td>
                <td>{s.decisions.length}</td>
                <td>{s.decisions.filter(d => d.action === "pension").length}</td>
                <td>{s.decisions.filter(d => d.action === "capital_asset").length}</td>
                <td>{s.decisions.filter(d => d.action === "capitalization_planned").length}</td>
              </tr>)}</tbody>
            </table>
          </section>}
        <section><h2>הנחות כלליות של המתכנן</h2>
          {current.assumptions.length ? <ul>{current.assumptions.map((a,i)=>
            <li key={i}>{a.title}: {a.value}. {a.rationale}</li>)}</ul> : <p>לא תועדו הנחות כלליות. הנחות ייחודיות מוצגות בכל חלופה בנפרד.</p>}
        </section>
        <section><h2>מידע חסר</h2>
          {current.missing_information.length ? <ul>{current.missing_information.map((a,i)=>
            <li key={i}>{a.label} ({heLabel(a.status)})</li>)}</ul> : <p>לא תועד מידע חסר ברשומות הרלוונטיות.</p>}
        </section>
        {financial && <section>
          <h2>אומדנים ותוצאות תכנון לחלופה המועדפת</h2>
          <p>תוצאות זמינות מוצגות עבור גרסת חלופה {financial.scenario_version}.
            זו סימולציה תכנונית בלבד, לא אישור מוסדי או הוראת ביצוע.</p>
          <p>קצבה חודשית ברוטו מהחלטות החלופה: {pensionGross === null ? "לא ניתן להציג תוצאה כשירה" : amount(pensionGross) + " (אומדן בלבד)"}</p>
          {receipts.length > 0 && <table><thead><tr><th>חודש</th><th>תקבול הוני מתוכנן</th></tr></thead>
            <tbody>{receipts.map((r, i) => <tr key={r.decision_id + ":" + i}>
              <td>{r.month}</td><td>{amount(r.planned_receipt_ils)}</td>
            </tr>)}</tbody></table>}
          <p>לא חושבו מס אישי, הכנסה נטו או ערך נוכחי. היעדר תוצאה אינו אפס.</p>
        </section>}
        <section><h2>מגבלות ואזהרות</h2>
          {current.warnings.map((a,i)=><p key={i} className="m12-warning">{a}</p>)}
          {financial
            ? <p>הנספח הפיננסי משויך לחלופה המועדפת ולאותה גרסה. תוצאות שאינן כשירות אינן מוצגות כסכומים.</p>
            : <p>לא קיימת כרגע ראיית חישוב מאוחדת ועדכנית לחלופה המועדפת. מוצגים נתוני המקור וההחלטות בלבד.</p>}
        </section>
        <footer><p>טיוטה למטרות בחינה מקצועית. אין להסתמך עליה כאישור לתוצאות חסומות או בלתי מאומתות.</p></footer>
      </article>
    </>}
  </section>;
}
