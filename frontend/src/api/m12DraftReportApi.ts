import { apiFetch, buildApiUrl } from "./apiBase";

export interface M12ScenarioDecision {
  decision_id?: string;
  source_product_id?: string;
  source_product_name?: string | null;
  source_component_id?: string;
  component: string; action: string; declared_amount: string;
  effective_date: string; validation_state: string; qualified_calculation: false;
}
export interface M12SeveranceChoice {
  source_kind: "grant" | "pension_component";
  source_id: string;
  choice: string;
  planned_amount_ils: string | null;
  planned_date: string | null;
  state: string;
}
export interface M12ScenarioAssumption {
  title: string;
  value: string;
  rationale: string;
}
export interface M12Draft {
  document_kind: "M12_FIRST_STAGE_DRAFT";
  draft: true; generated_at: string;
  client: { name: string; birth_date: string | null;
    employment_status: string | null; planned_retirement_date: string | null;
    planned_retirement_age: number | null };
  pension_products: Array<{name: string; type: string; provider: string | null;
    reported_total: string | null; statement_date: string | null; verification: string;
    components?: Array<{component: string; balance: string}>}>;
  fixation_summary?: {
    source_state: "AVAILABLE" | "UNAVAILABLE";
    saved_pensions: Array<{origin: "conversion" | "manual"; payer_name: string | null;
      monthly_amount_ils: string | null; start_date: string | null}>;
    simulation: {monthly_exemption_ceiling_ils: string; remaining_exempt_capital_ils: string;
      exemption_rate_percent: string} | null;
  };
  capital_assets: Array<{name: string; category: string; value: string | null;
    value_date: string | null; verification: string}>;
  incomes: Array<{name: string; amount: string; frequency: string;
    amount_basis: string; verification: string}>;
  expenses: Array<{name: string; amount: string; frequency: string; verification: string}>;
  scenarios: Array<{scenario_id: string; name: string; version: number; status: string;
    preferred: boolean; retirement_date?: string | null;
    decisions: M12ScenarioDecision[];
    severance_planning_decisions?: M12SeveranceChoice[];
    scenario_specific_assumptions?: M12ScenarioAssumption[]}>;
  preferred: {name: string; version_at_selection: number;
    rationale: string; saved_at: string | null; outdated: boolean} | null;
  assumptions: Array<{title: string; value: string; rationale: string}>;
  missing_information: Array<{label: string; status: string}>;
  warnings: string[];
  cashflow_results: null;
  gross_month?: {month: string; state: "COMPLETE" | "PARTIAL_MONTH" | "UNAVAILABLE"; gross_ils: string | null};
  preview_fingerprint: string;
  calculation_traceability: "not_established" | "unified_snapshot_draft_only";
  unified_financial_results?: {
    scenario_id: string;
    scenario_version: number;
    result_fingerprint: string;
    domains: Record<string, {
      state: string; result: unknown; blockers: string[];
    }>;
    hypothetical_withdrawal_simulation?: {
      dated_planning_receipts?: Array<{month: string; decision_id: string; planned_receipt_ils: string}>;
    } | null;
    net_income: { state: "BLOCKED"; result: null; blockers: string[] };
  };
}
export async function loadM12Draft(clientId: number, signal?: AbortSignal, month?: string): Promise<M12Draft> {
  const query = month ? "?" + new URLSearchParams({month}) : "";
  const response = await apiFetch(buildApiUrl(`/clients/${clientId}/m12-draft${query}`), {
    method: "GET", signal,
  });
  if (!response.ok) throw new Error("לא ניתן לטעון את טיוטת התכנון.");
  const result = await response.json() as M12Draft;
  if (result.document_kind !== "M12_FIRST_STAGE_DRAFT" || result.draft !== true
    || !result.client || result.cashflow_results !== null
    || !["not_established", "unified_snapshot_draft_only"].includes(result.calculation_traceability)) {
    throw new Error("תוכן הטיוטה אינו תואם לחוזה התוכנית.");
  }
  if (result.calculation_traceability === "unified_snapshot_draft_only") {
    const unified = result.unified_financial_results;
    const selected = result.scenarios.filter(s => s.preferred);
    if (!unified || !result.preferred || result.preferred.outdated
      || selected.length !== 1
      || selected[0].scenario_id !== unified.scenario_id
      || selected[0].version !== unified.scenario_version
      || selected[0].version !== result.preferred.version_at_selection
      || !/^[0-9a-f]{64}$/.test(unified.result_fingerprint)
      || unified.net_income?.state !== "BLOCKED"
      || unified.net_income.result !== null) {
      throw new Error("נתוני התכנון אינם תואמים לחלופה המועדפת ולגרסתה.");
    }
  }
  if (!/^[0-9a-f]{64}$/.test(result.preview_fingerprint ?? "")) {
    throw new Error("לא ניתן לאמת את גרסת הטיוטה. יש להפיק את הטיוטה מחדש.");
  }
  const gross = result.gross_month;
  if (month && (!gross || gross.month !== month
      || (gross.state === "COMPLETE"
          ? (typeof gross.gross_ils !== "string" || !/^[0-9]+(?:[.][0-9]+)?$/.test(gross.gross_ils)
              || result.unified_financial_results?.domains.monthly_cashflow?.state !== "NONBINDING_GROSS")
          : (!["PARTIAL_MONTH", "UNAVAILABLE"].includes(gross.state) || gross.gross_ils !== null)))) {
    throw new Error("התזרים בטיוטה אינו תואם לחודש שנבחר.");
  }
  if (!month && gross) throw new Error("לא נבחר חודש לתזרים.");
  return result;
}

export async function downloadM12DraftPdf(clientId: number, month?: string, fingerprint?: string): Promise<Blob> {
  if (!fingerprint || !/^[0-9a-f]{64}$/.test(fingerprint)) {
    throw new Error("יש להפיק טיוטה לפני הורדת PDF.");
  }
  const params = new URLSearchParams({expected_fingerprint: fingerprint});
  if (month) params.set("month", month);
  const query = "?" + params;
  const response = await apiFetch(buildApiUrl(`/clients/${clientId}/m12-draft/pdf${query}`), { method: "GET" });
  if (response.status === 409) throw new Error("הנתונים השתנו מאז התצוגה המקדימה. יש להפיק את הטיוטה מחדש.");
  if (!response.ok || !response.headers.get("Content-Type")?.includes("application/pdf")) {
    throw new Error("הפקת PDF נכשלה.");
  }
  const result = await response.blob();
  if (result.size < 600) throw new Error("קובץ PDF ריק או פגום.");
  return result;
}
