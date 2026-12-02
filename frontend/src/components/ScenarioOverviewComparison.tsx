import { useEffect, useMemo, useState } from "react";
import { readCalculationAdmission, type CalculationAdmissionEvidence, type ScenarioDraft } from "../api/scenarioDraftsApi";
import { readScenarioMonthlyCashflow, readScenarioPensionAggregate, type ScenarioMonthlyCashflow, type ScenarioPensionAggregate } from "../api/scenarioStage6Api";

type Props = { clientId: number; scenarios: ScenarioDraft[]; retirementAge: number | null };
type Evidence = {
  version: number;
  admission: CalculationAdmissionEvidence | null;
  pension: ScenarioPensionAggregate | null;
  cashflow: ScenarioMonthlyCashflow | null;
};
const UNAVAILABLE = "טרם ניתן לחישוב";
const HASH = /^[0-9a-f]{64}$/;
const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
const MONEY = /^(0|[1-9][0-9]*)(\.[0-9]+)?$/;
const money = (value: unknown) => typeof value === "string" && MONEY.test(value) ? value + " ₪" : UNAVAILABLE;

/**
 * Every value belongs to the same scenario/version. Separate Stage 6 reads
 * cannot be added to an unrelated source snapshot or treated as net income.
 * A retirement date for each alternative does not exist in the draft schema:
 * the common client age is NOT misrepresented as a scenario-specific choice.
 */
export function ScenarioOverviewComparison({ clientId, scenarios }: Props) {
  const available = useMemo(() => scenarios.filter(s => s.client_id === clientId && s.status !== "archived"),
    [scenarios, clientId]);
  const revision = available.map(s => s.scenario_id + ":" + s.version).join("|");
  const [month, setMonth] = useState("");
  const [evidence, setEvidence] = useState<Record<string, Evidence>>({});
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    setEvidence({});
    setLoading(true);
    void Promise.all(available.map(async s => {
      const [admission, pension, cashflow] = await Promise.all([
        readCalculationAdmission(clientId, s.scenario_id, controller.signal).catch(() => null),
        readScenarioPensionAggregate(clientId, s.scenario_id).catch(() => null),
        MONTH.test(month) ? readScenarioMonthlyCashflow(clientId, s.scenario_id, month, month).catch(() => null) : Promise.resolve(null),
      ]);
      return [s.scenario_id, {
        version: s.version,
        admission: admission?.client_id === clientId && admission.scenario_id === s.scenario_id
          && admission.scenario_version === s.version ? admission : null,
        pension: pension?.client_id === clientId && pension.scenario_id === s.scenario_id
          && pension.scenario_version === s.version && pension.execution_allowed === false
          && HASH.test(pension.aggregate_fingerprint) ? pension : null,
        cashflow: cashflow?.client_id === clientId && cashflow.scenario_id === s.scenario_id
          && cashflow.scenario_version === s.version && cashflow.execution_allowed === false
          && cashflow.start_month === month && cashflow.end_month === month
          && HASH.test(cashflow.cashflow_fingerprint) && HASH.test(cashflow.manifest_fingerprint ?? "")
          ? cashflow : null,
      }] as const;
    })).then(entries => { if (active) setEvidence(Object.fromEntries(entries)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [clientId, revision, month]); // eslint-disable-line react-hooks/exhaustive-deps

  const metrics = [
    { label: "גיל פרישה", value: () => "לא נקבע בנפרד לחלופה" },
    { label: "קצבה חודשית ברוטו", value: (e: Evidence | undefined, s: ScenarioDraft) => {
      if (s.status !== "draft" || !e || e.version !== s.version) return UNAVAILABLE;
      if (e.pension?.aggregation_state === "COMPLETE"
          && e.pension.monthly_pension_gross_total_ils !== null) {
        return money(e.pension.monthly_pension_gross_total_ils) + " (אומדן)";
      }
      const a = e.admission;
      return a?.assessment_state === "gross_estimate_ready" && a.financial_result
        ? money(a.financial_result.monthly_pension_gross_ils) + " (אומדן)" : UNAVAILABLE;
    } },
    { label: "הכנסות חודשיות נוספות", value: (e: Evidence | undefined, s: ScenarioDraft) => {
      const row = e?.cashflow?.monthly_rows.find(r => r.month === month);
      return s.status === "draft" && e?.version === s.version && e.cashflow?.cashflow_state === "COMPLETE"
        && row?.cashflow_state === "COMPLETE" ? money(row.known_income_subtotal_ils) : UNAVAILABLE;
    } },
    { label: "סך הכנסה חודשית ברוטו", value: (e: Evidence | undefined, s: ScenarioDraft) => {
      const row = e?.cashflow?.monthly_rows.find(r => r.month === month);
      return s.status === "draft" && e?.version === s.version && e.cashflow?.cashflow_state === "COMPLETE"
        && row?.cashflow_state === "COMPLETE" ? money(row.gross_income_total_ils) : UNAVAILABLE;
    } },
    { label: "מס חודשי", value: () => "מנוע מס אישי טרם אומת" },
    { label: "הכנסה חודשית נטו", value: () => "מנוע נטו טרם אומת" },
    { label: "משיכות הוניות", value: () => "אין אישור משיכה או תוצאה הונית בת-השוואה" },
    { label: "יתרת נכסי הון לאחר הפרישה", value: () => UNAVAILABLE },
    { label: "NPV", value: () => "נדרש תזרים נטו מאומת ומנגנון היוון" },
  ] satisfies Array<{ label: string; value: (e: Evidence | undefined, s: ScenarioDraft) => string }>;
  return <section aria-label="השוואה מרכזית של חלופות">
    <h3>השוואה מרכזית של חלופות</h3>
    <p>ההשוואה נעשית לפי חלופה וגרסה. הנתון החודשי המייצג מוצג רק לחודש שנבחר ושהתקבל במלואו ממנגנון החישוב.</p>
    <label>חודש להשוואת הכנסות ברוטו
      <input type="month" value={month} onChange={event => setMonth(event.target.value)} />
    </label>
    <p>גיל פרישה אישי לחלופה אינו שמור כיום בהחלטות החלופה. לא נשתמש בגיל הכללי של הלקוח כתחליף.</p>
    {loading && <p role="status">בודק תוצאות כשירות לחלופות...</p>}
    <div style={{ overflowX: "auto" }}><table>
      <thead><tr><th scope="col">מדד</th>{available.map(s => <th key={s.scenario_id}>{s.name}</th>)}</tr></thead>
      <tbody>{metrics.map(metric => <tr key={metric.label}><th scope="row">{metric.label}</th>
        {available.map(s => <td key={s.scenario_id}>{loading ? "טוען..." : metric.value(evidence[s.scenario_id], s)}</td>)}
      </tr>)}</tbody>
    </table></div>
    {!available.length && <p>לא נמצאו חלופות זמינות להשוואה.</p>}
    <p>סכומים חסרים אינם אפס. הכנסה ברוטו אינה נטו, ותכנון הוני אינו ביצוע בפועל.</p>
  </section>;
}
