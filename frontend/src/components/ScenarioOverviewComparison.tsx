import { useEffect, useMemo, useState } from "react";
import { readCalculationAdmission, type CalculationAdmissionEvidence, type ScenarioDraft } from "../api/scenarioDraftsApi";

type Props = { clientId: number; scenarios: ScenarioDraft[]; retirementAge: number | null };

type Evidence = { version: number; result: CalculationAdmissionEvidence | null };
const UNAVAILABLE = "טרם ניתן לחישוב";

const measures: ReadonlyArray<{ label: string; value: (e: Evidence | undefined, s: ScenarioDraft, age: number | null) => string }> = [
  { label: "גיל פרישה", value: (_e, _s, age) => age === null ? "לא נקבע" : String(age) + " (לפי תיק לקוח)" },
  { label: "קצבה חודשית ברוטו", value: (e, s) => s.status === "draft" && e?.version === s.version && e.result?.assessment_state === "gross_estimate_ready"
    && e.result.financial_result !== null
    ? e.result.financial_result.monthly_pension_gross_ils + " ₪ (אומדן)" : UNAVAILABLE },
  { label: "הכנסות חודשיות נוספות", value: () => UNAVAILABLE },
  { label: "סך הכנסה חודשית ברוטו", value: () => UNAVAILABLE },
  { label: "מס חודשי", value: () => "מנוע מס אישי טרם אומת" },
  { label: "הכנסה חודשית נטו", value: () => "מנוע נטו טרם אומת" },
  { label: "משיכות הוניות", value: () => UNAVAILABLE },
  { label: "יתרת נכסי הון לאחר הפרישה", value: () => UNAVAILABLE },
  { label: "NPV", value: () => "נדרש תזרים נטו מאומת ומנגנון היוון" },
];

/**
 * Read-only comparison. Never manufacture missing results, equate planned
 * capital conversion with a paid withdrawal, or sum incompatible price bases.
 */
export function ScenarioOverviewComparison({ clientId, scenarios, retirementAge }: Props) {
  const available = useMemo(() => scenarios.filter(s => s.client_id === clientId && s.status !== "archived"), [scenarios, clientId]);
  const revision = available.map(s => s.scenario_id + ":" + s.version).join("|");
  const [evidence, setEvidence] = useState<Record<string, Evidence>>({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    setEvidence({});
    setLoading(true);
    void Promise.all(available.map(async s => {
      try {
        const value = await readCalculationAdmission(clientId, s.scenario_id, controller.signal);
        return [s.scenario_id, {version: s.version, result: value.scenario_version === s.version ? value : null}] as const;
      } catch {
        return [s.scenario_id, {version: s.version, result: null}] as const;
      }
    })).then(entries => {
      if (active) setEvidence(Object.fromEntries(entries));
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [clientId, revision]); // eslint-disable-line react-hooks/exhaustive-deps

  return <section aria-label="השוואה מרכזית של חלופות">
    <h3>השוואה מרכזית של חלופות</h3>
    <p>מוצגות תוצאות כשירות בלבד. נתון חסר אינו אפס. תחזית קצבה ברוטו אינה שקולה לתזרים נטו.</p>
    {loading && <p role="status">בודק תוצאות שמורות ותקפות...</p>}
    <div style={{ overflowX: "auto" }}>
      <table>
        <thead><tr><th scope="col">מדד</th>{available.map(s => <th key={s.scenario_id} scope="col">{s.name}</th>)}</tr></thead>
        <tbody>{measures.map(m => <tr key={m.label}>
          <th scope="row">{m.label}</th>
          {available.map(s => <td key={s.scenario_id}>{loading ? "טוען..." : m.value(evidence[s.scenario_id], s, retirementAge)}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
    {!available.length && <p>לא נמצאו חלופות זמינות להשוואה.</p>}
  </section>;
}
