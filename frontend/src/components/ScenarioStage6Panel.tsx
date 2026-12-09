import { useEffect, useRef, useState, type FormEvent } from "react";
import type { ScenarioDraft } from "../api/scenarioDraftsApi";
import { ScenarioFactorAdmissionPanel } from "./ScenarioFactorAdmissionPanel";
import { HebrewDateInput } from "./HebrewDateInput";
import { HebrewMonthInput } from "./HebrewMonthInput";
import { formatIsoDate, formatIsoMonth } from "../utils/dateFormat";
import {
  listScenarioPensionElections, saveScenarioPensionElections, readScenarioGrossEstimate,
  readScenarioPensionAggregate,
  readScenarioMonthlyCashflow,
  readScenarioAllocationEvidence, validScenarioAllocationEvidence, type ScenarioAllocationEvidence,
  type ScenarioPensionElection, type ScenarioGrossEstimate, type ScenarioPensionAggregate,
  type ScenarioMonthlyCashflow,
} from "../api/scenarioStage6Api";

interface Props {
  clientId: number;
  scenario: ScenarioDraft;
  onSaved: (id: string) => Promise<void>;
  autoInspectAllocations?: boolean;
}
function explain(error: unknown): string {
  return error instanceof Error ? error.message : "לא ניתן להשלים את הפעולה.";
}

const estimateFields = [
  "schema_version", "client_id", "scenario_id", "scenario_version", "decision_id",
  "source_id", "result_state", "execution_allowed", "blockers",
  "coefficient_provenance", "professional_admission_fingerprint",
  "planning_calculation_input_fingerprint", "monthly_basis_semantic_fingerprint",
  "monthly_basis_source_fingerprint", "temporal_semantic_fingerprint",
  "temporal_source_fingerprint", "pte_source_execution_fingerprint",
  "pte_source_result_fingerprint", "monthly_estimate_gross_ils",
  "retirement_target_date", "statement_date", "result_fingerprint",
] as const;
const identityHashes = [
  "planning_calculation_input_fingerprint", "monthly_basis_semantic_fingerprint",
  "monthly_basis_source_fingerprint", "temporal_semantic_fingerprint",
  "temporal_source_fingerprint",
] as const;
const hash = (value: unknown): value is string => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const optionalHash = (value: unknown): boolean => value === null || hash(value);
const scenarioSourceId = (scenarioId: string, decisionId: string): string =>
  `scenario-decision:${scenarioId.replace(/%/g, "%25").replace(/:/g, "%3A")}`
  + `:${decisionId.replace(/%/g, "%25").replace(/:/g, "%3A")}`;

function closedEstimateEnvelope(value: ScenarioGrossEstimate, clientId: number,
  scenarioId: string, decisionId: string, scenarioVersion: number): boolean {
  if (Object.keys(value).sort().join("|") !== [...estimateFields].sort().join("|")
      || value.schema_version !== "STAGE6_SINGLE_PENSION_DECISION_ESTIMATE_V1"
      || value.client_id !== clientId || value.scenario_id !== scenarioId
      || value.decision_id !== decisionId || !hash(value.result_fingerprint)
      || value.source_id !== scenarioSourceId(scenarioId, decisionId)
      || !Array.isArray(value.blockers)
      || value.blockers.some(code => typeof code !== "string" || !code)
      || value.blockers.join("|") !== [...new Set(value.blockers)].sort().join("|")) return false;
  if (value.result_state === "BLOCKED") {
    return value.execution_allowed === false && value.blockers.length > 0
      && value.monthly_estimate_gross_ils === null
      && value.pte_source_execution_fingerprint === null
      && value.pte_source_result_fingerprint === null
      && (value.scenario_version === null || Number.isInteger(value.scenario_version))
      && identityHashes.every(field => optionalHash(value[field]))
      && optionalHash(value.professional_admission_fingerprint)
      && (value.retirement_target_date === null || typeof value.retirement_target_date === "string")
      && (value.statement_date === null || typeof value.statement_date === "string");
  }
  const provenance=value.coefficient_provenance;
  return value.result_state === "RESULT_READY" && value.execution_allowed === true
    && value.scenario_version === scenarioVersion && value.blockers.length === 0
    && typeof value.source_id === "string" && value.source_id.length > 0
    && identityHashes.every(field => hash(value[field]))
    && hash(value.professional_admission_fingerprint)
    && hash(value.pte_source_execution_fingerprint) && hash(value.pte_source_result_fingerprint)
    && /^(?:0|[1-9][0-9]*)\.[0-9]{2}$/.test(value.monthly_estimate_gross_ils ?? "")
    && typeof value.retirement_target_date === "string" && value.retirement_target_date.length > 0
    && typeof value.statement_date === "string" && value.statement_date.length > 0
    && provenance !== null
    && Object.keys(provenance).sort().join("|") === [
      "source_level", "factor_value", "factor_evidence_type", "factor_evidence_reference",
      "payout_option_name", "admission_revision",
    ].sort().join("|")
    && provenance.source_level === "MANUAL_PROFESSIONAL_OVERRIDE"
    && typeof provenance.factor_value === "string" && provenance.factor_value.length > 0
    && typeof provenance.factor_evidence_type === "string" && provenance.factor_evidence_type.length > 0
    && typeof provenance.factor_evidence_reference === "string" && provenance.factor_evidence_reference.length > 0
    && typeof provenance.payout_option_name === "string" && provenance.payout_option_name.length > 0
    && Number.isInteger(provenance.admission_revision) && provenance.admission_revision > 0;
}

const aggregateFields = [
  "schema_version", "client_id", "scenario_id", "scenario_version",
  "aggregation_state", "blockers", "decision_results",
  "monthly_pension_gross_total_ils", "comparison_basis", "execution_allowed",
  "aggregate_fingerprint",
] as const;

function closedAggregateEnvelope(value: ScenarioPensionAggregate, clientId: number,
  scenarioId: string, scenarioVersion: number, decisionIds: string[]): boolean {
  if (!value || Object.keys(value).sort().join("|") !== [...aggregateFields].sort().join("|")
      || value.schema_version !== "STAGE6_PENSION_DECISION_AGGREGATE_V1"
      || value.client_id !== clientId || value.scenario_id !== scenarioId
      || value.execution_allowed !== false || !hash(value.aggregate_fingerprint)
      || !Array.isArray(value.blockers) || !Array.isArray(value.decision_results)
      || value.blockers.some(code => typeof code !== "string" || !code)
      || value.blockers.join("|") !== [...new Set(value.blockers)].sort().join("|")) return false;
  const expected = [...decisionIds].sort();
  const actual = value.decision_results.map(result => result.decision_id);
  const completeSnapshot = value.scenario_version === scenarioVersion
    && actual.join("|") === expected.join("|")
    && value.decision_results.every(result => closedEstimateEnvelope(
      result, clientId, scenarioId, result.decision_id, scenarioVersion));
  if (value.aggregation_state === "COMPLETE") {
    const basis = value.comparison_basis;
    return completeSnapshot && value.blockers.length === 0
      && value.decision_results.length > 0
      && value.decision_results.every(result => result.result_state === "RESULT_READY"
        && result.execution_allowed)
      && /^(?:0|[1-9][0-9]*)\.[0-9]{2}$/.test(
        value.monthly_pension_gross_total_ils ?? "")
      && basis !== null
      && Object.keys(basis).sort().join("|") === [
        "currency", "income_basis", "price_basis", "retirement_target_date",
        "source_reference_date",
      ].sort().join("|")
      && basis.currency === "ILS" && basis.income_basis === "GROSS"
      && basis.price_basis === "NOMINAL_UNINDEXED"
      && typeof basis.retirement_target_date === "string" && basis.retirement_target_date.length > 0
      && typeof basis.source_reference_date === "string" && basis.source_reference_date.length > 0;
  }
  if (value.aggregation_state !== "PARTIAL" && value.aggregation_state !== "BLOCKED") return false;
  if (value.monthly_pension_gross_total_ils !== null || value.comparison_basis !== null
      || value.blockers.length === 0) return false;
  if (value.aggregation_state === "PARTIAL") {
    const ready = value.decision_results.filter(result => result.result_state === "RESULT_READY").length;
    return completeSnapshot && ready > 0 && ready < value.decision_results.length;
  }
  return (value.scenario_version === null && value.decision_results.length === 0)
    || completeSnapshot;
}

const money = (value: unknown): value is string => typeof value === "string"
  && /^(?:0|[1-9][0-9]*)\.[0-9]{2}$/.test(value);
const sortedUnique = (values: string[]): boolean => values.every(
  (value, index) => typeof value === "string" && value.length > 0
    && (index === 0 || values[index - 1] < value),
);
const cents = (value: string): bigint => {
  const [whole, fraction] = value.split(".");
  return BigInt(whole) * 100n + BigInt(fraction);
};
function monthSequence(start: string, end: string): string[] {
  if (!/^\d{4}-(?:0[1-9]|1[0-2])$/.test(start)
      || !/^\d{4}-(?:0[1-9]|1[0-2])$/.test(end)) return [];
  const values: string[] = [];
  let year = Number(start.slice(0, 4));
  let month = Number(start.slice(5));
  const endValue = Number(end.replace("-", ""));
  while (year * 100 + month <= endValue && values.length <= 600) {
    values.push(`${year.toString().padStart(4, "0")}-${month.toString().padStart(2, "0")}`);
    month += 1;
    if (month === 13) { year += 1; month = 1; }
  }
  return values.length <= 600 ? values : [];
}

function closedCashflowEnvelope(value: ScenarioMonthlyCashflow, clientId: number,
  scenarioId: string, scenarioVersion: number, startMonth: string, endMonth: string): boolean {
  if (!value || value.schema_version !== "STAGE6_MONTHLY_RETIREMENT_CASHFLOW_V1"
      || value.client_id !== clientId || value.scenario_id !== scenarioId
      || value.start_month !== startMonth || value.end_month !== endMonth
      || value.execution_allowed !== false || !hash(value.cashflow_fingerprint)
      || !Array.isArray(value.sources) || !Array.isArray(value.monthly_rows)
      || !Array.isArray(value.blocker_codes) || !sortedUnique(value.blocker_codes)
      || (value.scenario_version !== scenarioVersion && value.scenario_version !== null)
      || ((value.scenario_version === null) !== (value.manifest_fingerprint === null))
      || (value.scenario_version === null && value.cashflow_state !== "BLOCKED")
      || (value.manifest_fingerprint !== null && !hash(value.manifest_fingerprint))) return false;
  const sourceIds = value.sources.map(source => source.source_id);
  if (sourceIds.join("|") !== [...new Set(sourceIds)].sort().join("|")
      || value.sources.some(source => !source || !source.source_id || !source.label
        || !hash(source.authority_fingerprint) || !Array.isArray(source.blocker_codes)
        || !sortedUnique(source.blocker_codes)
        || !["CALCULATED_PENSION", "KNOWN_RECURRING_INCOME", "SAVED_PENSION"].includes(source.source_kind)
        || !["READY", "BLOCKED"].includes(source.source_state)
        || (source.source_state === "READY" && (!money(source.monthly_amount_gross_ils)
          || source.income_basis !== "GROSS" || source.blocker_codes.length !== 0
          || !["NOMINAL_UNINDEXED", "STATED_NOMINAL_NO_INDEXATION"].includes(source.price_basis ?? "")))
        || (source.source_state === "BLOCKED" && source.monthly_amount_gross_ils !== null))) return false;
  const expectedMonths = monthSequence(startMonth, endMonth);
  if (expectedMonths.length === 0
      || value.monthly_rows.map(row => row.month).join("|") !== expectedMonths.join("|")) return false;
  const sourceMap = new Map(value.sources.map(source => [source.source_id, source]));
  for (const row of value.monthly_rows) {
    if (!Array.isArray(row.contributions) || !Array.isArray(row.blocker_codes)
        || !sortedUnique(row.blocker_codes)
        || !money(row.known_income_subtotal_ils)
        || !money(row.calculated_pension_subtotal_ils)) return false;
    const ids = row.contributions.map(item => item.source_id);
    if (ids.length !== new Set(ids).size) return false;
    let known = 0n;
    let calculated = 0n;
    for (const item of row.contributions) {
      const source = sourceMap.get(item.source_id);
      if (!source || source.source_state !== "READY"
          || source.source_kind !== item.source_kind
          || item.contribution_state !== (source.source_kind === "CALCULATED_PENSION" ? "CALCULATED" : "KNOWN")
          || source.monthly_amount_gross_ils !== item.amount_monthly_gross_ils
          || !money(item.amount_monthly_gross_ils)) return false;
      if (item.contribution_state === "KNOWN") known += cents(item.amount_monthly_gross_ils);
      else if (item.contribution_state === "CALCULATED") calculated += cents(item.amount_monthly_gross_ils);
      else return false;
    }
    if (cents(row.known_income_subtotal_ils) !== known
        || cents(row.calculated_pension_subtotal_ils) !== calculated) return false;
    if (row.cashflow_state === "COMPLETE") {
      if (row.blocker_codes.length !== 0 || !money(row.gross_income_total_ils)
          || cents(row.gross_income_total_ils) !== known + calculated) return false;
    } else if ((row.cashflow_state !== "PARTIAL" && row.cashflow_state !== "BLOCKED")
        || row.blocker_codes.length === 0 || row.gross_income_total_ils !== null) return false;
  }
  const states = new Set(value.monthly_rows.map(row => row.cashflow_state));
  const rowBlockers = [...new Set(value.monthly_rows.flatMap(row => row.blocker_codes))].sort();
  if (rowBlockers.join("|") !== value.blocker_codes.join("|")) return false;
  return (value.cashflow_state === "COMPLETE" && states.size === 1 && states.has("COMPLETE"))
    || (value.cashflow_state === "PARTIAL" && (states.has("COMPLETE") || states.has("PARTIAL")))
    || (value.cashflow_state === "BLOCKED" && states.size === 1 && states.has("BLOCKED"));
}

/** Phase-1 internal workspace only; does NOT enter or approve factor values. */
export function ScenarioStage6Panel({ clientId, scenario, onSaved, autoInspectAllocations = false }: Props) {
  const [elections, setElections] = useState<ScenarioPensionElection[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [estimates, setEstimates] = useState<Record<string, ScenarioGrossEstimate>>({});
  const [aggregate, setAggregate] = useState<ScenarioPensionAggregate | null>(null);
  const [cashflow, setCashflow] = useState<ScenarioMonthlyCashflow | null>(null);
  const [cashflowStartMonth, setCashflowStartMonth] = useState("");
  const [cashflowEndMonth, setCashflowEndMonth] = useState("");
  const [allocation, setAllocation] = useState<ScenarioAllocationEvidence | null>(null);
  const [allocationBusy, setAllocationBusy] = useState(false);
  const [allocationError, setAllocationError] = useState<string | null>(null);
  const epoch = useRef(0);
  const allocationEpoch = useRef(0);
  const scenarioKey = `${clientId}|${scenario.scenario_id}|${scenario.version}`;

  useEffect(() => {
    const current = ++epoch.current;
    setLoaded(false);
    setBusy(false);
    setDirty(false);
    setError(null);
    setEstimates({});
    setAggregate(null);
    setCashflow(null);
    setCashflowStartMonth(scenario.decisions
      .filter(decision => decision.action === "pension")
      .map(decision => decision.effective_date.slice(0, 7)).sort()[0] ?? "");
    setCashflowEndMonth("");
    allocationEpoch.current += 1;
    setAllocation(null);
    setAllocationError(null);
    setAllocationBusy(false);
    setElections([]);
    // Capital-only alternatives have no pension choices to load. Keep their
    // structural allocation workspace usable if the pension API is unavailable.
    if (!scenario.decisions.some(decision => decision.action === "pension")) {
      setLoaded(true);
      return () => { epoch.current += 1; allocationEpoch.current += 1; };
    }
    void listScenarioPensionElections(clientId, scenario.scenario_id)
      .then(rows => {
        if (epoch.current !== current) return;
        setElections(rows);
        setLoaded(true);
      })
      .catch(cause => {
        if (epoch.current === current) setError(explain(cause));
      });
    return () => { epoch.current += 1; allocationEpoch.current += 1; };
  }, [scenarioKey, clientId, scenario.scenario_id, scenario.decisions]);

  function modify(id: string, patch: Partial<ScenarioPensionElection>) {
    allocationEpoch.current += 1;
    setAllocationBusy(false);
    setAllocation(null);
    setEstimates({});
    setAggregate(null);
    setCashflow(null);
    setDirty(true);
    setElections(current => current.map(row => row.decision_id === id ? { ...row, ...patch } : row));
  }

  const pensionDecisions = scenario.decisions.filter(d => d.action === "pension");
  function startEditing(id: string) {
    allocationEpoch.current += 1;
    setAllocationBusy(false);
    setAllocation(null);
    const decision = pensionDecisions.find(row => row.decision_id === id);
    if (!decision || elections.some(row => row.decision_id === id)) return;
    setEstimates({});
    setAggregate(null);
    setCashflow(null);
    setDirty(true);
    setElections(current => [...current, {
      decision_id: id, pension_start_date: decision.effective_date,
      target_year: Number(decision.effective_date.slice(0, 4)),
      survivors_option: "לבדיקה מקצועית", spouse_age_diff: 0,
      coefficient_selection: "manual_review_required", company_name: null,
      option_name: null,
    }]);
  }

  async function save(event: FormEvent) {
    allocationEpoch.current += 1;
    setAllocationBusy(false);
    setAllocation(null);
    event.preventDefault();
    if (busy || !loaded || scenario.status !== "draft") return;
    const current = ++epoch.current;
    setBusy(true);
    setError(null);
    setEstimates({});
    setAggregate(null);
    setCashflow(null);
    try {
      const rows = elections.map(row => ({
        ...row, target_year: Number(row.pension_start_date.slice(0, 4)),
      }));
      if (rows.some(row => !row.pension_start_date || !row.survivors_option.trim()
        || !row.option_name?.trim() || !row.company_name?.trim())) {
        throw Error("יש להשלים תאריך, זכויות שאירים, חברה ומסלול לפני השמירה.");
      }
      await saveScenarioPensionElections(clientId, scenario.scenario_id, scenario.version, rows);
      if (epoch.current === current) await onSaved(scenario.scenario_id);
    } catch (cause) {
      if (epoch.current === current) setError(explain(cause));
    } finally {
      if (epoch.current === current) setBusy(false);
    }
  }

  async function checkEstimate(decisionId: string) {
    if (busy || !loaded || dirty || scenario.status !== "draft") return;
    const current = ++epoch.current;
    setBusy(true);
    setEstimates(current => {
      const next = { ...current };
      delete next[decisionId];
      return next;
    });
    setAggregate(null);
    setError(null);
    try {
      const result = await readScenarioGrossEstimate(clientId, scenario.scenario_id, decisionId);
      if (epoch.current !== current) return;
      if (result.scenario_id !== scenario.scenario_id || result.decision_id !== decisionId
          || result.schema_version !== "STAGE6_SINGLE_PENSION_DECISION_ESTIMATE_V1"
          || !/^[0-9a-f]{64}$/.test(result.result_fingerprint)) {
        throw Error("STAGE6_CONTEXT_MISMATCH");
      }
      if (!closedEstimateEnvelope(result, clientId, scenario.scenario_id,
          decisionId, scenario.version)) {
        throw Error("STAGE6_RESULT_AUTHORITY_INCOMPLETE");
      }
      setEstimates(current => ({ ...current, [decisionId]: result }));
    } catch (cause) {
      if (epoch.current === current) setError(explain(cause));
    } finally {
      if (epoch.current === current) setBusy(false);
    }
  }

  async function checkAggregate() {
    if (busy || !loaded || dirty || scenario.status !== "draft") return;
    const current = ++epoch.current;
    setBusy(true);
    setAggregate(null);
    setError(null);
    try {
      const result = await readScenarioPensionAggregate(clientId, scenario.scenario_id);
      if (epoch.current !== current) return;
      if (!closedAggregateEnvelope(
        result, clientId, scenario.scenario_id, scenario.version,
        pensionDecisions.map(decision => decision.decision_id),
      )) throw Error("STAGE6_AGGREGATE_AUTHORITY_INCOMPLETE");
      setAggregate(result);
      setEstimates(Object.fromEntries(
        result.decision_results.map(item => [item.decision_id, item]),
      ));
    } catch (cause) {
      if (epoch.current === current) setError(explain(cause));
    } finally {
      if (epoch.current === current) setBusy(false);
    }
  }

  async function checkCashflow() {
    if (busy || !loaded || dirty || scenario.status !== "draft"
        || !cashflowStartMonth || !cashflowEndMonth) return;
    const current = ++epoch.current;
    setBusy(true);
    setCashflow(null);
    setError(null);
    try {
      const result = await readScenarioMonthlyCashflow(
        clientId, scenario.scenario_id, cashflowStartMonth, cashflowEndMonth,
      );
      if (epoch.current !== current) return;
      if (!closedCashflowEnvelope(result, clientId, scenario.scenario_id,
          scenario.version, cashflowStartMonth, cashflowEndMonth)) {
        throw Error("STAGE6_CASHFLOW_AUTHORITY_INCOMPLETE");
      }
      setCashflow(result);
    } catch (cause) {
      if (epoch.current === current) setError(explain(cause));
    } finally {
      if (epoch.current === current) setBusy(false);
    }
  }

  async function inspectAllocations() {
    if (allocationBusy || dirty || scenario.status !== "draft") return;
    const current = ++allocationEpoch.current;
    setAllocationBusy(true);
    setAllocation(null);
    setAllocationError(null);
    try {
      const result = await readScenarioAllocationEvidence(clientId, scenario.scenario_id);
      if (allocationEpoch.current !== current) return;
      if (!validScenarioAllocationEvidence(result, clientId, scenario.scenario_id, scenario.version)) {
        throw Error("SCENARIO_ALLOCATION_EVIDENCE_INCOMPLETE");
      }
      setAllocation(result);
    } catch (cause) {
      if (allocationEpoch.current === current) setAllocationError(explain(cause));
    } finally {
      if (allocationEpoch.current === current) setAllocationBusy(false);
    }
  }

  // Loading a saved alternative now reads its already-authorized structural
  // allocation evidence in the same workspace; no separate inspection step.
  // The existing epoch/identity checks discard stale responses after switching
  // client, scenario or version. The button below remains a manual retry.
  useEffect(() => {
    if (!autoInspectAllocations || scenario.status !== "draft" || scenario.decisions.length === 0) return;
    void inspectAllocations();
    // A scenario version change refreshes the evidence request; edits clear it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scenarioKey, autoInspectAllocations]);
  const evaluatedEstimates = pensionDecisions
    .map(decision => estimates[decision.decision_id])
    .filter((value): value is ScenarioGrossEstimate => value !== undefined);
  const readyEstimateCount = evaluatedEstimates.filter(
    value => value.result_state === "RESULT_READY" && value.execution_allowed,
  ).length;
  const blockedEstimateCount = evaluatedEstimates.length - readyEstimateCount;
  const calculationStatus = aggregate === null
    ? "טרם חושב סיכום קצבה מצרפי מאושר לחלופה."
    : aggregate.aggregation_state === "COMPLETE"
      ? "החישוב הושלם: כל החלטות הקצבה אושרו ונמצאו בנות־השוואה."
      : aggregate.aggregation_state === "PARTIAL"
        ? "תוצאה חלקית: מוצגות תוצאות מאושרות נפרדות, ללא סכום קצבה כולל."
        : "החישוב חסום: לא הופק סכום קצבה כולל.";
  const cashflowStatus = cashflow === null
    ? "התזרים טרם חושב. יש לבחור אופק סיום מפורש."
    : cashflow.cashflow_state === "COMPLETE"
      ? "התזרים הושלם לכל החודשים על בסיס מקורות תקפים ובני־השוואה."
      : cashflow.cashflow_state === "PARTIAL"
        ? "התזרים חלקי: חודשים חסומים אינם כוללים סכום כולל."
        : "התזרים חסום: לא נמצא חודש עם סכום כולל תקף.";

  return <section aria-label="בחירת קצבה ואומדן תרחיש פנימי">
    <h4>{pensionDecisions.length > 0 ? "תוצאת קצבה" : "נתוני הקצאה"}</h4>
    <p className="professional-workspace__boundary">קצבה חודשית ברוטו בלבד. ללא אישור מקצועי תקף לא יוצג סכום מחושב.</p>
    {error && <p role="alert">{error}</p>}
    <details>
      <summary>פירוט הקצאות ויתרות</summary>
      <section aria-label="בדיקת הקצאות ללא חישוב פיננסי">
      <h5>בקרת הקצאות תרחיש</h5>
      <p>נתונים מבניים בלבד לרכיבים שהוקצו בהחלטות התרחיש. זו אינה סקירה של כל נכסי הלקוח, ואינה קצבה מחושבת, מס, תזרים או אישור מקצועי.</p>
      <button type="button" disabled={allocationBusy || dirty || scenario.status !== "draft"} onClick={() => void inspectAllocations()}>
        בדוק הקצאות ויתרות לא מוקצות
      </button>
      {allocationError && <p role="alert">{allocationError}</p>}
      {allocationBusy && <p role="status">מאמת נתוני הקצאה...</p>}
      {allocation && <section aria-label="תוצאות בקרת הקצאות">
        <p role="status">{allocation.overall_status === "BLOCKED" ? "קיימות חסימות בבקרת ההקצאות" : "בדיקה מבנית בלבד, אינה מאשרת חישוב"}</p>
        {allocation.candidate_blockers.length > 0 && <p role="alert">חסימות מבניות: {allocation.candidate_blockers.join(", ")}</p>}
        {allocation.allocation_evidence.blocker_codes.length > 0 && <p role="alert">חסימות הקצאה: {allocation.allocation_evidence.blocker_codes.join(", ")}</p>}
        {allocation.allocation_evidence.sources.length === 0 && <p>לא נמצאו החלטות הקצאה בתרחיש.</p>}
        {allocation.allocation_evidence.sources.map(row => <p key={`${row.product_id}:${row.component_id}`}>
          {row.component_code ?? row.component_id}: יתרה מקורית {row.balance ?? "לא זמינה"} ₪,
          מוקצה {row.allocated} ₪ (להחלטות קצבה {row.allocation_by_action.pension} ₪; להחלטות הון {row.allocation_by_action.capital_asset} ₪),
          לא מוקצה {row.unallocated ?? "חסום"} ₪.
          {row.blocker_codes.length > 0 && ` חסימות: ${row.blocker_codes.join(", ")}`}
        </p>)}
      </section>}
      </section>
    </details>
    {pensionDecisions.length > 0 && <details>
      <summary>בחירות קצבה, שאירים ואישור מקדם</summary>
    {!loaded && !error && pensionDecisions.length > 0 && <p>טוען בחירות קצבה...</p>}
    {loaded && pensionDecisions.length > 0 && <form onSubmit={event => void save(event)}>
      {pensionDecisions.map(decision => {
        const row = elections.find(item => item.decision_id === decision.decision_id);
        return <fieldset key={decision.decision_id} disabled={busy || scenario.status !== "draft"}>
          <legend>{decision.component_code} — {decision.amount} ₪</legend>
          {!row ? <button type="button" onClick={() => startEditing(decision.decision_id)}>
            הגדר בחירת קצבה
          </button> : <>
            <label>מועד תחילת הקצבה
              <HebrewDateInput value={row.pension_start_date} min={decision.effective_date}
                onChange={value => modify(row.decision_id, {
                  pension_start_date: value, target_year: Number(value.slice(0, 4)),
                })}/>
            </label>
            <label>בחירת שאירים
              <input value={row.survivors_option} maxLength={128}
                onChange={event => modify(row.decision_id, { survivors_option: event.target.value })}/>
            </label>
            <label>פער גיל בן/בת זוג
              <input type="number" min={-100} max={100} value={row.spouse_age_diff}
                onChange={event => modify(row.decision_id, { spouse_age_diff: Number(event.target.value) })}/>
            </label>
            <label>חברה
              <input value={row.company_name ?? ""} maxLength={255}
                onChange={event => modify(row.decision_id, { company_name: event.target.value || null })}/>
            </label>
            <label>מסלול קצבה
              <input value={row.option_name ?? ""} maxLength={255}
                onChange={event => modify(row.decision_id, { option_name: event.target.value || null })}/>
            </label>
            <label>מקור מקדם
              <select value={row.coefficient_selection}
                onChange={event => modify(row.decision_id, {
                  coefficient_selection: event.target.value as ScenarioPensionElection["coefficient_selection"],
                })}>
                <option value="manual_review_required">מקדם ידני - יש להזין ולשמור מקדם</option>
                <option value="catalog_candidate">מועמד קטלוגי — חישוב אינו זמין בשלב זה</option>
              </select>
            </label>
            <p>מקדם ידני: יש להזין ולשמור ערך, מקור ואסמכתה. המקדם אינו נגזר מטופס הבחירות.</p>
            <button type="button" disabled={busy || dirty || row.coefficient_selection !== "manual_review_required"} onClick={() => void checkEstimate(decision.decision_id)}>
              בדוק אומדן קצבה
            </button>
            {estimates[decision.decision_id] && <section
              aria-label={`תוצאת אומדן עבור ${decision.component_code}`}>
              {estimates[decision.decision_id].result_state === "RESULT_READY"
                && estimates[decision.decision_id].execution_allowed
                && estimates[decision.decision_id].monthly_estimate_gross_ils != null
                ? <>
                  <p>אומדן קצבה חודשית ברוטו: {estimates[decision.decision_id].monthly_estimate_gross_ils} ₪</p>
                  <p>לפי מקדם שנבחר ונשמר - {estimates[decision.decision_id].coefficient_provenance?.factor_evidence_type ?? "מקור לא ידוע"}.
                    אומדן נומינלי, ללא מס, הצמדה או הבטחת זכאות.</p>
                </>
                : <>
                  <p role="status">לא ניתן להפיק אומדן קצבה מהנתונים המאושרים כעת.</p>
                  <ul>{estimates[decision.decision_id].blockers.map(code => <li key={code}>{code}</li>)}</ul>
                </>}
            </section>}
          </>}
        </fieldset>;
      })}
      {dirty && <p>בחירות הקצבה שונו. שמור ורענן את החלופה לפני בדיקת אומדן.</p>}
      <button type="submit" disabled={busy || !dirty || scenario.status !== "draft" || !pensionDecisions.length}>
        שמור בחירות קצבה כטיוטה
      </button>
    </form>}
    {loaded && !dirty && scenario.status === "draft" &&
      elections.filter(row => row.coefficient_selection === "manual_review_required" &&
        pensionDecisions.some(d => d.decision_id === row.decision_id))
        .map(row => <ScenarioFactorAdmissionPanel
          key={row.decision_id} clientId={clientId} scenarioId={scenario.scenario_id}
          scenarioVersion={scenario.version} decisionId={row.decision_id}
          disabled={busy} onApproved={() => {
            setEstimates({});
            setAggregate(null);
            setCashflow(null);
            allocationEpoch.current += 1;
            setAllocation(null);
            setAllocationBusy(false);
            void onSaved(scenario.scenario_id).catch(cause => setError(explain(cause)));
          }} />)}
    </details>}
    {loaded && pensionDecisions.length > 0 && <section aria-label="מצב חישוב החלופה">
      <h5>קצבה חודשית ברוטו</h5>
      <button type="button" disabled={busy || dirty || scenario.status !== "draft"}
        onClick={() => void checkAggregate()}>
        בדוק תוצאת קצבה
      </button>
      <p role="status">{calculationStatus}</p>
      <details>
        <summary>פירוט בדיקות מקצועיות</summary>
        <p>{readyEstimateCount} אומדנים הושלמו; {blockedEstimateCount} חסומים; {pensionDecisions.length - evaluatedEstimates.length} טרם נבדקו.</p>
      {aggregate?.aggregation_state === "COMPLETE"
        && aggregate.monthly_pension_gross_total_ils !== null
        && aggregate.comparison_basis !== null
        ? <>
          <p><strong>סך קצבה חודשית ברוטו: {aggregate.monthly_pension_gross_total_ils} ₪</strong></p>
          <p>בסיס השוואה: ברוטו בשקלים, נומינלי ללא הצמדה; מועד יעד {formatIsoDate(aggregate.comparison_basis.retirement_target_date)}; תאריך אסמכתת מקור {formatIsoDate(aggregate.comparison_basis.source_reference_date)}.</p>
          <p>הסכום אינו קצבה נטו, חישוב מס, תזרים או NPV.</p>
        </>
        : <p>לא מוצג סכום כולל. תוצאות תקינות, אם קיימות, מוצגות לכל החלטה בנפרד בלבד.</p>}
      {aggregate && aggregate.blockers.length > 0
        && <ul aria-label="חסימות סיכום הקצבה">{aggregate.blockers.map(code => <li key={code}>{code}</li>)}</ul>}
      </details>
    </section>}
    {loaded && <details>
      <summary>תזרים חודשי ברוטו (מתקדם)</summary>
      <section aria-label="תזרים הכנסות חודשי מבוקר">
      <h5>תזרים הכנסות חודשי ברוטו</h5>
      <p>התזרים כולל הכנסות חודשיות תקפות, קצבאות שמורות עם סכום ברוטו תקף וקצבאות שחושבו בחלופה.
        אין בה מס, נטו, הצמדה, תשואה, היוון, NPV או משיכות הון.</p>
      <div className="professional-workspace__grid">
        <label>חודש תחילת התזרים
          <HebrewMonthInput value={cashflowStartMonth} disabled={busy || dirty}
            onChange={value => { setCashflowStartMonth(value); setCashflow(null); }} />
        </label>
        <label>חודש סיום התזרים
          <HebrewMonthInput value={cashflowEndMonth} disabled={busy || dirty}
            onChange={value => { setCashflowEndMonth(value); setCashflow(null); }} />
        </label>
      </div>
      <button type="button" disabled={busy || dirty || scenario.status !== "draft"
        || !cashflowStartMonth || !cashflowEndMonth}
        onClick={() => void checkCashflow()}>
        חשב תזרים חודשי מבוקר
      </button>
      <p role="status">{cashflowStatus}</p>
      {cashflow && <>
        <ul aria-label="מקורות תזרים">
          {cashflow.sources.map(source => <li key={source.source_id}>
            {source.label}: {source.source_state === "READY"
              ? `${source.monthly_amount_gross_ils} ₪ ברוטו לחודש`
              : `חסום — ${source.blocker_codes.join(", ")}`}
          </li>)}
        </ul>
        <div className="table-wrap">
          <table>
            <caption>טבלת תזרים חודשי לפי Snapshot חלופה {cashflow.scenario_version ?? "לא זמין"}</caption>
            <thead><tr><th>חודש</th><th>הכנסה ידועה</th><th>קצבה מחושבת</th><th>סך ברוטו</th><th>מקורות ומצב</th></tr></thead>
            <tbody>{cashflow.monthly_rows.map(row => <tr key={row.month}>
              <td>{formatIsoMonth(row.month)}</td>
              <td>{row.known_income_subtotal_ils} ₪</td>
              <td>{row.calculated_pension_subtotal_ils} ₪</td>
              <td>{row.gross_income_total_ils === null ? "לא זמין" : `${row.gross_income_total_ils} ₪`}</td>
              <td>{row.contributions.map(item => cashflow.sources.find(source => source.source_id === item.source_id)?.label
                ?? item.source_id).join("; ") || row.blocker_codes.join(", ")}</td>
            </tr>)}</tbody>
          </table>
        </div>
        {cashflow.blocker_codes.length > 0 && <ul aria-label="חסימות תזרים">
          {cashflow.blocker_codes.map(code => <li key={code}>{code}</li>)}
        </ul>}
      </>}
      </section>
    </details>}
  </section>;
}
