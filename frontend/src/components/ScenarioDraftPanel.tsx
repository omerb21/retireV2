import { useEffect, useRef, useState, type FormEvent } from "react";
import type { PensionProduct } from "../api/pensionProductsApi";
import { preserveEditedDecisionId } from "./scenarioDraftEdit";
import { ScenarioStage6Panel } from "./ScenarioStage6Panel";
import { HebrewDateInput } from "./HebrewDateInput";
import { formatIsoDate } from "../utils/dateFormat";
import { ScenarioConversionMatrix } from "./ScenarioConversionMatrix";
import { ScenarioSpecificAssumptionsPanel } from "./ScenarioSpecificAssumptionsPanel";
import { previewDraftDecision, type CheckedPermissionComponent } from "../api/scenarioDraftPermissionApi";

import { ScenarioFixationProfessionalReviewPanel } from "./ScenarioFixationProfessionalReviewPanel";
import { ScenarioMonthlyComparisonPanel } from "./ScenarioMonthlyComparisonPanel";
import { ScenarioOverviewComparison } from "./ScenarioOverviewComparison";
import { M11PreferredScenarioPanel } from "./M11PreferredScenarioPanel";
import { readStage6GrossResultsCapability } from "../api/scenarioStage6Api";
import {
  archiveScenarioDraft, createScenarioDraft, duplicateScenarioDraft, listScenarioDrafts, setScenarioRetirementDate,
  renameScenarioDraft, replaceScenarioDraft, readCalculationAdmission,
  type CalculationAdmissionEvidence, type DraftDecisionInput, type ScenarioDraft,
} from "../api/scenarioDraftsApi";

/** Read-only permission evidence. Never a professional admission or approval. */
function SavedDecisionEvidence({ clientId, scenarioId, scenarioVersion, decision }: {
  clientId: number; scenarioId: string; scenarioVersion: number;
  decision: ScenarioDraft["decisions"][number];
}) {
  const [result, setResult] = useState<{ state: "unknown" | "loading" | "checked";
    data?: CheckedPermissionComponent; error?: string; stale?: boolean }>({ state: "unknown" });
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  async function inspect() {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setResult({ state: "loading" });
    try {
      // The saved draft's component fingerprint and the preview's product fingerprint
      // have different schemas. Re-read server reconciliation instead of comparing them.
      const fresh = (await listScenarioDrafts(clientId)).find(item => item.scenario_id === scenarioId);
      if (controller.signal.aborted) return;
      const current = fresh?.decisions.find(item => item.decision_id === decision.decision_id);
      if (!fresh || fresh.version !== scenarioVersion || !current
          || current.validation_state !== "unverified"
          || current.product_version_at_review !== decision.product_version_at_review
          || current.source_fingerprint_at_review !== decision.source_fingerprint_at_review
          || !/^[a-f0-9]{64}$/.test(current.source_fingerprint_at_review ?? "")) {
        setResult({ state: "unknown", error: "גרסת התרחיש או ראיית המקור השתנו; יש לרענן את החלופה." });
        return;
      }
      const data = await previewDraftDecision(clientId, decision, controller.signal);
      if (!controller.signal.aborted) setResult({ state: "checked", data,
        stale: current.ruleset_digest_at_review === null
          || current.ruleset_digest_at_review !== data.ruleset_digest });
    } catch (cause) {
      if (!controller.signal.aborted) setResult({ state: "unknown",
        error: cause instanceof Error ? cause.message : "ראיית ההרשאה אינה זמינה." });
    }
  }
  const changed = result.data && (decision.product_version_at_review === null
    || result.data.preview_product_version !== decision.product_version_at_review);
  const unverified = decision.validation_state === "needs_revalidation" || changed || result.stale;
  const action = decision.action === "pension" ? "קצבה" : decision.action === "capitalization_planned" ? "היוון מתוכנן" : "נכס הוני";
  return <div role="region" aria-label={`ראיות החלטה ${decision.decision_id}`}>
    <p>מקור: <bdi>{decision.source_product_id}</bdi> / <bdi>{decision.source_component_id}</bdi>
      {" | "}גרסת מקור בשמירה: {decision.product_version_at_review ?? "UNKNOWN"}
      {" | "}מצב החלטה: {decision.validation_state}</p>
    <p>בדיקת הרשאות: {result.state === "loading" ? "נטענת" :
      result.state === "unknown" ? "UNKNOWN (לא נבדקה או חסרה ראיה)" :
        unverified ? "UNKNOWN (המקור או גרסת הכללים לא אומתו)" :
          result.data?.permission_status === "allowed" ? "הרשאת רכיב בלבד, ללא אישור כשירות" :
            "חסום או לא ידוע"}</p>
    {result.data && <div>
      <p>גרסת מקור נוכחית: {result.data.preview_product_version}
        {" | "}יתרת מקור: <bdi>{result.data.balance}</bdi>
        {" | "}בדיקת יעד: {action}</p>
      <p>סיווג הרשאה: {unverified ? "UNKNOWN" : result.data.permission_status}
        {" | "}סיבה: <bdi>{result.data.reason_code}</bdi> - {result.data.reason_he}</p>
      <p>טביעת מקור: <bdi>{result.data.source_fingerprint}</bdi>
        {" | "}טביעת כללים: <bdi>{result.data.ruleset_digest}</bdi></p>
      {unverified && <p role="alert">החלטת {action} זו דורשת בדיקה מחדש; אין להסתמך על הרשאה ישנה.</p>}
      {result.data.permission_status !== "allowed" &&
        <p role="alert">החסימה מתייחסת להחלטה זו ({action}), ולא לרכיבים בלתי תלויים.</p>}
    </div>}
    {result.error && <p role="alert">UNKNOWN: {result.error}</p>}
    <button type="button" disabled={result.state === "loading"} onClick={() => void inspect()}>
      בדוק ראיות להרשאת רכיב (ללא אישור מקצועי)
    </button>
    <p>אישור כשירות מקצועית: לא זמין בשלב A.</p>
  </div>;
}

interface Props {
  clientId: number;
  products: PensionProduct[];
  initialSource?: { productId: string; componentCode: string } | null;
  view?: "planning" | "results";
  preferredScenarioId?: string | null;
  onScenarioSelected?: (scenarioId: string) => void;
  onDirtyChange?: (dirty: boolean) => void;
  retirementAge?: number | null;
}
function message(error: unknown): string {
  return error instanceof Error ? error.message : "אירעה שגיאה בשמירת הטיוטה.";
}
function preferredDraftId(
  list: ScenarioDraft[],
  requested: string | null | undefined,
): string | null {
  if (requested && list.some(item => item.scenario_id === requested)) return requested;
  return list.find(item => item.status !== "archived")?.scenario_id
    ?? list[0]?.scenario_id
    ?? null;
}
const exactAmount = (value: string): boolean => /^(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?$/.test(value) && !/^0+(?:\.0{1,2})?$/.test(value);
export function ScenarioDraftPanel({
  clientId, products, initialSource, view = "planning",
  preferredScenarioId = null, onScenarioSelected, onDirtyChange, retirementAge = null,
}: Props) {
  const [drafts, setDrafts] = useState<ScenarioDraft[]>([]);
  const [localSelected, setLocalSelected] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [rename, setRename] = useState("");
  const [retirementDateInput, setRetirementDateInput] = useState("");
  const [editingDecisionId, setEditingDecisionId] = useState<string | null>(null);
  const [source, setSource] = useState("");
  const [amount, setAmount] = useState("");
  const [action, setAction] = useState<DraftDecisionInput["action"]>("pension");
  const [effectiveDate, setEffectiveDate] = useState("");
  const [busy, setBusy] = useState(false);
  const [conversionDirty, setConversionDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [createRefreshFailure, setCreateRefreshFailure] = useState<{
    clientId: number; scenarioId: string; reason: string;
  } | null>(null);
  const currentClientId = useRef(clientId);
  currentClientId.current = clientId;
  const formDirty = name.trim().length > 0 || rename.trim().length > 0 || editingDecisionId !== null;
  const planningDirty = view === "planning" && (formDirty || conversionDirty || busy);
  useEffect(() => {
    onDirtyChange?.(planningDirty);
    return () => onDirtyChange?.(false);
  }, [planningDirty, onDirtyChange]);
  const [loading, setLoading] = useState(true);
  // Store the client identity with the approval. A rerender for a different
  // client must fail closed before the capability-fetch effect can run.
  const [stage6Capability, setStage6Capability] = useState({
    clientId, enabled: false, loading: true,
  });
  const stage6Enabled = stage6Capability.clientId === clientId && stage6Capability.enabled;
  const stage6CapabilityLoading = stage6Capability.clientId !== clientId || stage6Capability.loading;
  const stage6CapabilityEpoch = useRef(0);
  // Client-scoped drafts remain isolated during an A/B transition.
  const visibleDrafts = drafts.filter(item => item.client_id === clientId);
  // When a workspace owner supplies a selected scenario, both planning and
  // results render that same identity. Standalone legacy usage still works.
  const selected = preferredScenarioId && visibleDrafts.some(item => item.scenario_id === preferredScenarioId)
    ? preferredScenarioId : localSelected;
  const active = visibleDrafts.find(item => item.scenario_id === selected) ?? null;
  const [admission, setAdmission] = useState<{
    identity: string; state: "loading" | "blocked" | "unavailable";
    evidence?: CalculationAdmissionEvidence; error?: string;
  } | null>(null);
  const [admissionRefresh, setAdmissionRefresh] = useState(0);
  const admissionEpoch = useRef(0);
  const admissionIdentity = active ? `${clientId}:${active.scenario_id}:${active.version}` : null;
  // The response is useful only for its exact client, scenario and revision.
  // Switching A-B-A invalidates both in-flight and previously displayed evidence.
  useEffect(() => {
    const epoch = ++admissionEpoch.current;
    const controller = new AbortController();
    if (!active || !admissionIdentity) {
      setAdmission(null);
      return () => { admissionEpoch.current++; controller.abort(); };
    }
    const identity = admissionIdentity;
    setAdmission({ identity, state: "loading" });
    void readCalculationAdmission(clientId, active.scenario_id, controller.signal)
      .then(evidence => {
        if (controller.signal.aborted || admissionEpoch.current !== epoch) return;
        if (evidence.scenario_version !== active.version) {
          setAdmission({ identity, state: "unavailable", error: "גרסת החלופה השתנתה. יש לרענן את הנתונים." });
          return;
        }
        setAdmission({ identity, state: "blocked", evidence });
      })
      .catch(cause => {
        if (controller.signal.aborted || admissionEpoch.current !== epoch) return;
        setAdmission({ identity, state: "unavailable", error: message(cause) });
      });
    return () => { admissionEpoch.current++; controller.abort(); };
  }, [clientId, active?.scenario_id, active?.version, admissionRefresh]);
  const visibleAdmission = admission?.identity === admissionIdentity ? admission : null;
  useEffect(() => { setRetirementDateInput(active?.retirement_date ?? ""); }, [clientId, active?.scenario_id, active?.retirement_date]);
  function selectScenario(id: string, savedByCreate = false) {
    if (!savedByCreate && id !== selected && (formDirty || conversionDirty)) {
      setError("יש לשמור או לבטל את קלט התכנון לפני החלפת חלופה.");
      return;
    }
    setLocalSelected(id);
    onScenarioSelected?.(id);
    setEditingDecisionId(null);
    setAmount("");
    setRename("");
  }
  async function reload(prefer?: string) {
    const requestedClientId = clientId;
    const list = await listScenarioDrafts(requestedClientId);
    if (currentClientId.current !== requestedClientId) return;
    if (list.some(item => item.client_id !== requestedClientId)) throw Error("זוהתה חריגה בהקשר הלקוח.");
    setDrafts(list);
    setLocalSelected(current => preferredDraftId(list, prefer ?? current));
    if (prefer && list.some(item => item.scenario_id === prefer)) onScenarioSelected?.(prefer);
  }
  useEffect(() => {
    let mounted = true;
    setLoading(true);
    setBusy(false);
    setConversionDirty(false);
    setName("");
    setError(null);
    setCreateRefreshFailure(null);
    setEditingDecisionId(null);
    setRename("");
    void listScenarioDrafts(clientId).then(list => {
      if (!mounted) return;
      if (list.some(item => item.client_id !== clientId)) throw Error("זוהתה חריגה בהקשר הלקוח.");
      setDrafts(list);
      setLocalSelected(preferredDraftId(list, preferredScenarioId));
    }).catch(cause => { if (mounted) setError(message(cause)); })
      .finally(() => { if (mounted) setLoading(false); });
    return () => { mounted = false; };
  }, [clientId]);
  useEffect(() => {
    const epoch = ++stage6CapabilityEpoch.current;
    const controller = new AbortController();
    setStage6Capability({ clientId, enabled: false, loading: true });
    void readStage6GrossResultsCapability(clientId, controller.signal)
      .then(enabled => {
        if (stage6CapabilityEpoch.current === epoch && !controller.signal.aborted) {
          setStage6Capability({ clientId, enabled, loading: false });
        }
      })
      .catch(() => undefined)
      .finally(() => {
        if (stage6CapabilityEpoch.current === epoch && !controller.signal.aborted) {
          setStage6Capability(current =>
            current.clientId === clientId ? { ...current, loading: false } : current,
          );
        }
      });
    return () => {
      stage6CapabilityEpoch.current += 1;
      controller.abort();
    };
  }, [clientId]);
  useEffect(() => {
    if (!initialSource) return;
    const product = products.find(item => item.product_id === initialSource.productId);
    const component = product?.conversion_components?.find(
      item => item.component_code === initialSource.componentCode,
    );
    if (!component) return;
    setSource(initialSource.productId + "|" + component.component_id);
  }, [initialSource, products]);
  const sources = products.flatMap(product =>
    (product.conversion_components ?? []).map(component => ({
      key: product.product_id + "|" + component.component_id,
      productId: product.product_id, componentId: component.component_id,
      code: component.component_code,
      balance: component.balance,
      label: product.product_name + " — " + component.component_code,
    }))
  );
  async function run(fn: () => Promise<ScenarioDraft>) {
    if (busy) return false;
    setBusy(true);
    setError(null);
    try {
      const saved = await fn();
      if (saved.client_id !== clientId) throw Error("תוצאת שרת בהקשר לקוח שגוי.");
      await reload(saved.scenario_id);
      return true;
    } catch (cause) { setError(message(cause)); return false; }
    finally { setBusy(false); }
  }
  async function saveConversionBatch(batch: DraftDecisionInput[]): Promise<boolean> {
    if (!active || active.status !== "draft") return false;
    // One versioned API request for an entire program or column. It is a
    // planning draft, never a canonical conversion or a factual product write.
    const existing: DraftDecisionInput[] = active.decisions.map(decision => ({
      decision_id: decision.decision_id,
      source_product_id: decision.source_product_id,
      source_component_id: decision.source_component_id,
      component_code: decision.component_code,
      amount: decision.amount,
      action: decision.action,
      effective_date: decision.effective_date,
    }));
    return run(() => replaceScenarioDraft(clientId, active, [...existing, ...batch]));
  }
  async function create(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() || busy) return;
    const requestedClientId = clientId;
    setBusy(true);
    setError(null);
    setCreateRefreshFailure(null);
    try {
      const saved = await createScenarioDraft(requestedClientId, name.trim());
      if (currentClientId.current !== requestedClientId) return;
      if (saved.client_id !== requestedClientId) throw Error("תוצאת שרת בהקשר לקוח שגוי.");
      // The POST has already committed. Preserve its authoritative ID even if
      // the following GET fails, so a retry never creates another scenario.
      setName("");
      setDrafts(existing => [...existing.filter(item => item.scenario_id !== saved.scenario_id), saved]);
      selectScenario(saved.scenario_id, true);
      try {
        await reload(saved.scenario_id);
      } catch (cause) {
        if (currentClientId.current === requestedClientId) {
          setCreateRefreshFailure({ clientId: requestedClientId,
            scenarioId: saved.scenario_id, reason: message(cause) });
        }
      }
    } catch (cause) {
      if (currentClientId.current === requestedClientId) setError(message(cause));
    } finally {
      if (currentClientId.current === requestedClientId) setBusy(false);
    }
  }
  async function retryCreateRefresh() {
    const pending = createRefreshFailure;
    if (!pending || pending.clientId !== clientId || busy) return;
    setBusy(true);
    try {
      await reload(pending.scenarioId);
      if (currentClientId.current === pending.clientId) setCreateRefreshFailure(null);
    } catch (cause) {
      if (currentClientId.current === pending.clientId) {
        setCreateRefreshFailure({ ...pending, reason: message(cause) });
      }
    } finally {
      if (currentClientId.current === pending.clientId) setBusy(false);
    }
  }
  async function addDecision(event: FormEvent) {
    event.preventDefault();
    if (!active || active.status === "archived") return;
    const row = sources.find(item => item.key === source);
    if (!row || !exactAmount(amount) || !effectiveDate) {
      setError("בחר מקור, סכום חיובי בשתי ספרות עשרוניות לכל היותר ותאריך.");
      return;
    }
    const existing: DraftDecisionInput[] = active.decisions.map(item => ({
      decision_id: item.decision_id,
      source_product_id: item.source_product_id,
      source_component_id: item.source_component_id,
      component_code: item.component_code, amount: item.amount,
      action: item.action, effective_date: item.effective_date,
    }));
    const decision: DraftDecisionInput = preserveEditedDecisionId({
      source_product_id: row.productId, source_component_id: row.componentId,
      component_code: row.code, amount, action, effective_date: effectiveDate,
    }, editingDecisionId);
    const edited = editingDecisionId
      ? active.decisions.findIndex(item => item.decision_id === editingDecisionId) : -1;
    if (editingDecisionId && edited < 0) {
      setError("ההחלטה השתנתה. יש לטעון מחדש.");
      return;
    }
    const next = edited >= 0
      ? existing.map((item, i) => i === edited ? decision : item)
      : [...existing, decision];
    if (await run(() => replaceScenarioDraft(clientId, active, next))) {
      setEditingDecisionId(null);
      setAmount("");
    }
  }
  async function remove(index: number) {
    if (!active || active.status === "archived") return;
    const remaining = active.decisions.filter((_item, i) => i !== index).map(item => ({
      decision_id: item.decision_id,
      source_product_id: item.source_product_id,
      source_component_id: item.source_component_id,
      component_code: item.component_code, amount: item.amount,
      action: item.action, effective_date: item.effective_date,
    }));
    if (await run(() => replaceScenarioDraft(clientId, active, remaining))) {
      setEditingDecisionId(null);
      setAmount("");
    }
  }
  async function renameActive(event: FormEvent) {
    event.preventDefault();
    if (!active || active.status === "archived" || !rename.trim()) return;
    if (await run(() => renameScenarioDraft(clientId, active, rename.trim()))) setRename("");
  }
  function beginEdit(decision: ScenarioDraft["decisions"][number]) {
    setEditingDecisionId(decision.decision_id);
    setSource(decision.source_product_id + "|" + decision.source_component_id);
    setAmount(decision.amount);
    setAction(decision.action);
    setEffectiveDate(decision.effective_date);
    setError(null);
  }
  return <section aria-label="חלופות שמורות בשרת" className="scenario-workflow">
    <h2>{view === "planning" ? "בחר חלופה ותכנן" : "תוצאות החלופה"}</h2>
    {view === "results" && <p className="professional-workspace__boundary">
      חישוב קצבה חודשית ברוטו מוצג רק כאשר קיימים האישורים המקצועיים הדרושים.
    </p>}
    {loading && <p>טוען טיוטות...</p>}
    {error && <p role="alert">{error}</p>}
    {createRefreshFailure?.clientId === clientId && <div role="status">
      החלופה נוצרה ונשמרה בשרת (מזהה: {createRefreshFailure.scenarioId}), אך רענון הרשימה נכשל:
      {" "}{createRefreshFailure.reason}. אין ליצור אותה מחדש.
      <button type="button" disabled={busy} onClick={() => void retryCreateRefresh()}>נסה לרענן חלופות</button>
    </div>}
    {view === "planning" && <details open={visibleDrafts.length === 0}>
      <summary>יצירת חלופה חדשה</summary>
      <form onSubmit={create}>
        <label>שם חלופה חדשה <input value={name} maxLength={255} onChange={event => setName(event.target.value)} /></label>
        <button type="submit" disabled={busy || !name.trim()}>צור ושמור חלופה</button>
      </form>
    </details>}
    {visibleDrafts.length > 0 && <div role="group" aria-label="בחירת חלופה">
      <strong>חלופה פעילה: </strong>
      {visibleDrafts.map(item => <button type="button" key={item.scenario_id}
        aria-pressed={selected === item.scenario_id}
        onClick={() => selectScenario(item.scenario_id)} disabled={busy}>
        {item.name}{item.status === "archived" ? " (בארכיון)" : ""}
      </button>)}
    </div>}
}
    {view === "results" && <ScenarioOverviewComparison clientId={clientId} scenarios={visibleDrafts} retirementAge={retirementAge}/>}
    {active && <div>
      {view === "planning" && <form onSubmit={event => { event.preventDefault(); if (busy) return; setBusy(true); setError(null); void setScenarioRetirementDate(clientId, active, retirementDateInput || null).then(() => reload(active.scenario_id)).catch(cause => setError(cause instanceof Error ? cause.message : "לא ניתן לשמור מועד פרישה.")).finally(() => setBusy(false)); }}>
        <label>מועד פרישה בחלופה <HebrewDateInput value={retirementDateInput} onChange={setRetirementDateInput} disabled={busy || active.status !== "draft"} /></label>
        <button type="submit" disabled={busy || active.status !== "draft" || retirementDateInput === (active.retirement_date ?? "")}>שמור מועד פרישה בחלופה</button>
        <p>מועד הפרישה נשמר לחלופה בלבד. מועד תחילת הקצבה ומועדי המשיכה מוגדרים בנפרד.</p>
      </form>}
      {view === "results" && <h3>{active.name}</h3>}
      <details aria-label="בדיקות תקינות מקצועיות" className="professional-workspace__boundary">
        <summary>מצב כשירות התוצאות והשלמות נדרשות</summary>
        <h3>מצב בדיקת קבלה של חלופה שמורה</h3>
        <p>חלופה: {active.name} | מזהה: <bdi>{active.scenario_id}</bdi> | גרסה: {active.version} | מצב טיוטה: {active.status}</p>
        <p>בדיקת השרת היא ראיה מוגבלת לקריאה בלבד, ולא אישור מקצועי או הרשאה לחישוב.</p>
        {!visibleAdmission || visibleAdmission.state === "loading"
          ? <p role="status">בודק חסמי קבלה...</p>
          : visibleAdmission.state === "unavailable"
            ? <p role="alert">מצב הקבלה אינו ידוע. {visibleAdmission.error} אין אישור לחישוב.</p>
            : <>
              {visibleAdmission.evidence?.assessment_state === "gross_estimate_ready"
                && visibleAdmission.evidence.financial_result ? <div role="status">
                  <p>תחזית קצבה חודשית ברוטו, אומדן תכנוני שאינו התחייבות מוסדית: <strong>
                    {visibleAdmission.evidence.financial_result.monthly_pension_gross_ils} ₪</strong></p>
                  <p>מועד יעד הקצבה שאליו הותאם המקדם בתרחיש: {formatIsoDate(visibleAdmission.evidence.financial_result.comparison_basis.retirement_target_date)}
                    {" | "}תאריך נתוני המקור: {formatIsoDate(visibleAdmission.evidence.financial_result.comparison_basis.source_reference_date)}</p>
                  <p>תאריך התחולה המוסדי של מקדם הקצבה לא אומת.</p>
                  {visibleAdmission.evidence.financial_result.coefficient_provenance.map(item =>
                    <p key={item.decision_id}>מקדם: {item.factor_value}{" | "}מקור: {item.factor_evidence_reference}
                      {" | "}{item.factor_evidence_type === "PLANNER_ASSUMPTION"
                        ? "הנחת תכנון של המתכנן" : "אסמכתה מוסדית מזוהה"}</p>)}
                  <p>לא חושבו מס או נטו. זו תחזית ברוטו בלבד, ללא אישור למשיכה או לביצוע.</p>
                </div> : <p role="status">מצב הקבלה מהשרת: blocked (חסום). אין תוצאה פיננסית מורשית.</p>}
              {visibleAdmission.evidence?.blockers.some(item => item.code === "SOURCE_STALE") &&
                <p role="alert">מקור התיישן לפי בדיקת השרת. נדרשת בדיקה מחודשת של ההחלטות.</p>}
              <ul aria-label="חסמי קבלה">{visibleAdmission.evidence?.blockers.map((item, index) =>
                <li key={index}><bdi>{item.code}</bdi>{item.decision_id ? <> | החלטה <bdi>{item.decision_id}</bdi></> : null}</li>)}</ul>
            </>}
        <p>יתרות והקצאות בתכנון אינן חישוב מס, נטו או הרשאת ביצוע. תחזית ברוטו תוצג רק עם ראיות חישוב תקפות.</p>
        <button type="button" onClick={() => setAdmissionRefresh(n => n + 1)}>רענן ראיית קבלה (קריאה בלבד)</button>
      </details>
      {view === "planning" && <ScenarioSpecificAssumptionsPanel
        key={`specific-assumptions:${clientId}:${active.scenario_id}`}
        clientId={clientId} scenario={active} onSaved={async id => { await reload(id); }} />}
      {view === "planning" && <ScenarioConversionMatrix
        key={`${clientId}:${active.scenario_id}`}
        clientId={clientId} onSeveranceSaved={async id => { await reload(id); }}
        products={products} scenario={active} disabled={active.status !== "draft"}
        busy={busy} initialSource={initialSource}
        onApply={saveConversionBatch} onDirtyChange={setConversionDirty}
        onEditDecision={decision => {
          if (conversionDirty) { setError("יש לשמור או לבטל את ההקצאה הפתוחה לפני עריכת החלטה קיימת."); return; }
          beginEdit(decision);
        }}
        onRemoveDecision={id => {
          if (conversionDirty) { setError("יש לשמור או לבטל את ההקצאה הפתוחה לפני מחיקה."); return; }
          const index = active.decisions.findIndex(d => d.decision_id === id);
          if (index >= 0) void remove(index);
        }} />}
      {view === "planning" && editingDecisionId !== null && <div>
        {<form onSubmit={addDecision} aria-label="עריכת המרה מתוכננת">
          <h4>עריכת המרה</h4>
          <p>רכיב: <strong>{sources.find(item => item.key === source)?.label ?? "המקור אינו זמין בתיק"}</strong></p>
          <label>סכום מתוכנן (₪) <input inputMode="decimal" value={amount} onChange={event => setAmount(event.target.value)}/></label>
          <label>יעד <select value={action} onChange={event => setAction(event.target.value as DraftDecisionInput["action"])}>
            <option value="pension">קצבה — טיוטה</option>
            <option value="capitalization_planned">היוון מתוכנן</option>
            <option value="capital_asset">הון — טיוטה</option>
          </select></label>
          <label>תאריך תכנון <HebrewDateInput value={effectiveDate} onChange={setEffectiveDate}/></label>
          <button type="submit" disabled={busy || !source || !exactAmount(amount) || !effectiveDate}>שמור שינוי</button>
          <button type="button" onClick={() => { setEditingDecisionId(null); setAmount(""); }}>בטל עריכה</button>
        </form>}
      </div>}
      {view === "planning" && <details className="professional-workspace__advanced">
        <summary>הכרעות פיצויים, מענקים וקיבוע זכויות לפעולות שנבחרו</summary>
        <p>בדיקות מקצועיות הנדרשות לצורך תוצאה כשירה. הנתונים וההחלטות שנשמרו בחלופה אינם מוזנים מחדש.</p>
        <ScenarioFixationProfessionalReviewPanel
          key={`fixation-review:${clientId}:${active.scenario_id}`}
          clientId={clientId} scenario={active}
          onScenarioRefresh={async () => { await reload(active.scenario_id); }} />
      </details>}
      {view === "results" && stage6Enabled && active.decisions.length > 0 &&
        <ScenarioStage6Panel key={`${clientId}:${active.scenario_id}:${active.version}:${active.status}`}
          clientId={clientId} scenario={active} onSaved={reload} autoInspectAllocations/>}
      {view === "results" && !stage6Enabled && <p role="status">
        {stage6CapabilityLoading ? "בודק אפשרות להצגת תוצאות..." : "חישובי קצבה אינם מורשים בסביבה הזאת."}
      </p>}
      {view === "planning" && <>
      {active.status === "needs_revalidation" && <p role="status" className="professional-workspace__error">
        נתוני המקור של החלופה השתנו. יש לעדכן את ההחלטות הרלוונטיות לפני המשך התכנון.
      </p>}
      {active.status !== "archived" && <>
        <details>
          <summary>ניהול חלופה: שינוי שם, שכפול וארכיון</summary>
        <form onSubmit={renameActive}>
          <label>שינוי שם חלופה <input maxLength={255} value={rename} onChange={event => setRename(event.target.value)} placeholder={active.name}/></label>
          <button type="submit" disabled={busy || !rename.trim()}>שמור שם</button>
        </form>
        <button type="button" disabled={busy} onClick={() => void run(() => duplicateScenarioDraft(clientId, active.scenario_id, active.name + " — העתק"))}>שכפל חלופה</button>
        <button type="button" disabled={busy} onClick={() => void run(() => archiveScenarioDraft(clientId, active))}>העבר לארכיון</button>
        </details>

      </>}
      <details className="professional-workspace__advanced">
      <summary>החלטות שמורות וכלי בדיקה מקצועית ({active.decisions.length})</summary>
      <ul className="scenario-conversion__saved">{active.decisions.map((decision, index) => <li key={decision.decision_id}>
        <strong>{sources.find(item => item.componentId === decision.source_component_id)?.label ?? decision.component_code}</strong>
        {" "} - {decision.amount} ₪ {decision.action === "pension" ? "לקצבה" : decision.action === "capitalization_planned" ? "היוון מתוכנן (ללא חישוב תקבול)" : "לנכס הוני (לא משיכה או היוון)"}
        {" "} - ביצוע מתוכנן: {formatIsoDate(decision.effective_date)}
        <details><summary>בדיקות מקור והרשאות</summary><SavedDecisionEvidence key={`${clientId}:${active.scenario_id}:${active.version}:${decision.decision_id}`}
          clientId={clientId} scenarioId={active.scenario_id} scenarioVersion={active.version} decision={decision}/></details>
        {active.status !== "archived" && <>
          <button disabled={busy} type="button" onClick={() => beginEdit(decision)}>ערוך</button>
          <button disabled={busy} type="button" onClick={() => void remove(index)}>מחק המרה</button>
        </>}
      </li>)}</ul></details>
      </>}
    </div>}
    {view === "results" && stage6Enabled &&
      <ScenarioMonthlyComparisonPanel clientId={clientId} scenarios={visibleDrafts}/>}
    {view === "results" && <M11PreferredScenarioPanel key={clientId} clientId={clientId}
      scenarios={visibleDrafts} onChooseScenario={selectScenario}/>}
  </section>;
}
