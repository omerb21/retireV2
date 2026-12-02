import { useEffect, useMemo, useState } from "react";
import { readCalculationAdmission, type CalculationAdmissionEvidence, type ScenarioDraft } from "../api/scenarioDraftsApi";
import { readScenarioMonthlyCashflow, readScenarioPensionAggregate, readWorkflowFinancialEvidence, type WorkflowFinancialEvidence, type ScenarioMonthlyCashflow, type ScenarioPensionAggregate } from "../api/scenarioStage6Api";

type Props = { clientId: number; scenarios: ScenarioDraft[]; retirementAge: number | null };
type Evidence = {
  version: number;
  admission: CalculationAdmissionEvidence | null;
  pension: ScenarioPensionAggregate | null;
  cashflow: ScenarioMonthlyCashflow | null;
  unified: WorkflowFinancialEvidence | null;
};
const UNAVAILABLE = "טרם ניתן לחישוב";
const HASH = /^[0-9a-f]{64}$/;
const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
const MONEY = /^(0|[1-9][0-9]*)(\.[0-9]{1,2})?$/;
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
      const [admission, pension, cashflow, unified] = await Promise.all([
        readCalculationAdmission(clientId, s.scenario_id, controller.signal).catch(() => null),
        readScenarioPensionAggregate(clientId, s.scenario_id).catch(() => null),
        MONTH.test(month) ? readScenarioMonthlyCashflow(clientId, s.scenario_id, month, month).catch(() => null) : Promise.resolve(null),
        readWorkflowFinancialEvidence(clientId, s.scenario_id, s.version, MONTH.test(month) ? month : null).catch(() => null),
      ]);
      return [s.scenario_id, {
        version: s.version,
        unified: unified?.identity?.client_id === clientId && unified.identity.scenario_id === s.scenario_id
          && unified.identity.scenario_version === s.version && unified.identity.scenario_status === "draft"
          && unified.execution_allowed === false && HASH.test(unified.result_fingerprint)
          && HASH.test(unified.manifest_fingerprint)
          && unified.hypothetical_withdrawal_simulation?.manifest_fingerprint === unified.manifest_fingerprint
          && unified.hypothetical_withdrawal_simulation?.scenario_id === s.scenario_id
          && unified.hypothetical_withdrawal_simulation.scenario_version === s.version
          && unified.hypothetical_withdrawal_simulation.execution_allowed === false
          ? unified : null,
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
      const aggregate = e.unified?.domain_results.pension_gross;
      if (aggregate?.state === "NONBINDING_ESTIMATE" && aggregate.result?.aggregation_state === "COMPLETE"
          && aggregate.result.monthly_pension_gross_total_ils !== null
          && HASH.test(aggregate.result_fingerprint ?? "")) {
        return money(aggregate.result.monthly_pension_gross_total_ils) + " (אומדן)";
      }
      if (e.unified) return UNAVAILABLE;
      if (e.pension?.aggregation_state === "COMPLETE"
          && e.pension.monthly_pension_gross_total_ils !== null) {
        return money(e.pension.monthly_pension_gross_total_ils) + " (אומדן)";
      }
      const a = e.admission;
      return a?.assessment_state === "gross_estimate_ready" && a.financial_result
        ? money(a.financial_result.monthly_pension_gross_ils) + " (אומדן)" : UNAVAILABLE;
    } },
    { label: "הכנסות חודשיות נוספות", value: (e: Evidence | undefined, s: ScenarioDraft) => {
      const unifiedCashflow = e?.unified?.domain_results.monthly_cashflow;
      const source = unifiedCashflow?.state === "NONBINDING_GROSS" && HASH.test(unifiedCashflow.result_fingerprint ?? "")
        ? unifiedCashflow.result : e?.unified ? null : e?.cashflow;
      const row = source?.monthly_rows.find(r => r.month === month);
      return s.status === "draft" && e?.version === s.version && source?.cashflow_state === "COMPLETE"
        && row?.cashflow_state === "COMPLETE" ? money(row.known_income_subtotal_ils) : UNAVAILABLE;
    } },
    { label: "סך הכנסה חודשית ברוטו", value: (e: Evidence | undefined, s: ScenarioDraft) => {
      const unifiedCashflow = e?.unified?.domain_results.monthly_cashflow;
      const source = unifiedCashflow?.state === "NONBINDING_GROSS" && HASH.test(unifiedCashflow.result_fingerprint ?? "")
        ? unifiedCashflow.result : e?.unified ? null : e?.cashflow;
      const row = source?.monthly_rows.find(r => r.month === month);
      return s.status === "draft" && e?.version === s.version && source?.cashflow_state === "COMPLETE"
        && row?.cashflow_state === "COMPLETE" ? money(row.gross_income_total_ils) : UNAVAILABLE;
    } },
    { label: "מס חודשי", value: () => "מנוע מס אישי טרם אומת" },
    { label: "הכנסה חודשית נטו", value: () => "מנוע נטו טרם אומת" },
    { label: "משיכות הוניות", value: (e: Evidence | undefined, s: ScenarioDraft) => {
      if (s.status !== "draft" || e?.version !== s.version || !e.unified || !MONTH.test(month)) return UNAVAILABLE;
      const rows = e.unified.hypothetical_withdrawal_simulation.dated_planning_receipts.filter(r => r.month === month);
      if (!rows.length || rows.some(r => r.receipt_kind !== "PLANNED_NOT_PAID_OR_AUTHORIZED"
        || !MONEY.test(r.planned_receipt_ils))) return UNAVAILABLE;
      const cents = rows.reduce((sum, r) => sum + BigInt((r.planned_receipt_ils.split(".")[0] || "0")) * 100n
        + BigInt((r.planned_receipt_ils.split(".")[1] || "").padEnd(2,"0").slice(0,2)), 0n);
      return (cents / 100n).toString() + "." + (cents % 100n).toString().padStart(2,"0") + " ₪ (תכנון בלבד, לא שולם)";
    } },
    { label: "יתרת נכסי הון לאחר הפרישה", value: (e: Evidence | undefined, s: ScenarioDraft) => {
      if (s.status !== "draft" || e?.version !== s.version || !e.unified) return UNAVAILABLE;
      const cell = e.unified.domain_results.capital;
      const assets = cell.result?.projection.projected_sources;
      if (cell.state !== "NONBINDING_PROJECTION" || !HASH.test(cell.result_fingerprint ?? "")
        || cell.result?.projection_kind !== "NONBINDING_INDEPENDENT_CAPITAL_ASSETS"
        || !assets?.length || new Set(assets.map(a => a.price_basis)).size !== 1
        || assets.some(a => !MONEY.test(a.projected_amount))) return UNAVAILABLE;
      const cents = assets.reduce((sum, a) => {
        const [whole, fract = ""] = a.projected_amount.split(".");
        return sum + BigInt(whole) * 100n + BigInt(fract.padEnd(2,"0").slice(0,2));
      }, 0n);
      return (cents/100n).toString() + "." + (cents%100n).toString().padStart(2,"0")
        + " ₪ (נכסים עצמאיים בלבד, לא יתרת הון כוללת)";
    } },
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
