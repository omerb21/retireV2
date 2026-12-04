import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ScenarioDraft } from "../api/scenarioDraftsApi";
import { ScenarioOverviewComparison } from "./ScenarioOverviewComparison";

const api = vi.hoisted(() => ({ read: vi.fn(), aggregate: vi.fn(), monthly: vi.fn(), unified: vi.fn() }));
vi.mock("../api/scenarioDraftsApi", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/scenarioDraftsApi")>()),
  readCalculationAdmission: api.read,
}));

vi.mock("../api/scenarioStage6Api", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/scenarioStage6Api")>()),
  readScenarioPensionAggregate: api.aggregate,
  readScenarioMonthlyCashflow: api.monthly,
  readWorkflowFinancialEvidence: api.unified,
}));

const scenarios: ScenarioDraft[] = [
  { scenario_id: "a", client_id: 7, name: "חלופה א", version: 1, status: "draft",
    created_by: "planner", updated_by: "planner", decisions: [], financial_validation: "not_evaluated" },
  { scenario_id: "b", client_id: 7, name: "חלופה ב", version: 2, status: "draft",
    created_by: "planner", updated_by: "planner", decisions: [], financial_validation: "not_evaluated" },
];
const H = "a".repeat(64);
function admission(scenarioId: string, scenarioVersion: number) {
  return {
    schema_version: "SCENARIO_CALCULATION_ADMISSION_V1", client_id: 7,
    scenario_id: scenarioId, scenario_version: scenarioVersion,
    assessment_state: "gross_estimate_ready", blockers: [],
    warnings: ["TAX_NOT_EVALUATED", "NET_NOT_EVALUATED"],
    financial_result: {
      result_type: "NONBINDING_GROSS_PENSION_FORECAST",
      monthly_pension_gross_ils: "350.00",
      comparison_basis: { currency: "ILS", income_basis: "GROSS", retirement_target_date: "2030-01-15", source_reference_date: "2026-12-01" },
      coefficient_provenance: [{ decision_id: "d", factor_value: "200", factor_evidence_type: "PLANNER_ASSUMPTION",
        factor_evidence_reference: "test", factor_admission_revision: 1,
        professional_admission_fingerprint: H, monthly_estimate_gross_ils: "350.00",
        source_reference_date: "2026-12-01", retirement_target_date: "2030-01-15", result_fingerprint: H }],
      tax_calculated: false, net_calculated: false, aggregate_fingerprint: H,
    },
  };
}

describe("ScenarioOverviewComparison", () => {
  beforeEach(() => {
    api.read.mockReset(); api.aggregate.mockReset(); api.monthly.mockReset(); api.unified.mockReset();
    api.aggregate.mockRejectedValue(new Error("unavailable"));
    api.monthly.mockRejectedValue(new Error("unavailable"));
    api.unified.mockRejectedValue(new Error("unavailable"));
  });

  it("renders all nine metrics and only gross pension from canonical admitted evidence", async () => {
    api.read.mockImplementation((_client: number, id: string) => Promise.resolve(admission(id, id === "a" ? 1 : 2)));
    render(<ScenarioOverviewComparison clientId={7} scenarios={scenarios} retirementAge={67} />);
    await waitFor(() => expect(screen.getAllByText("350.00 ₪ (אומדן)")).toHaveLength(2));
    const rows = within(screen.getByRole("table")).getAllByRole("row");
    expect(rows).toHaveLength(10);
    expect(screen.getAllByText("מנוע נטו טרם אומת")).toHaveLength(2);
    expect(screen.getAllByText("נדרש תזרים נטו מאומת ומנגנון היוון")).toHaveLength(2);
    expect(screen.queryByText("0 ₪")).not.toBeInTheDocument();
  });

  it("shows pension only when the saved scenario date equals its canonical calculation date", async () => {
    api.read.mockImplementation((_client: number, id: string) =>
      Promise.resolve(admission(id, id === "a" ? 1 : 2)));
    const dated = [
      { ...scenarios[0], retirement_date: "2030-01-15", retirement_age: 70 },
      { ...scenarios[1], retirement_date: "2029-01-15", retirement_age: 69 },
    ];
    render(<ScenarioOverviewComparison clientId={7} scenarios={dated} retirementAge={67} />);
    await waitFor(() => expect(screen.queryByText("טוען...")).not.toBeInTheDocument());
    expect(screen.getAllByText("350.00 ₪ (אומדן)")).toHaveLength(1);
    expect(screen.getAllByText("ממתין לתוצאה מותאמת למועד החלופה").length).toBeGreaterThan(1);
    expect(screen.getByText(/70 \(מועד: 15\/01\/2030\)/)).toBeInTheDocument();
    expect(screen.getByText(/69 \(מועד: 15\/01\/2029\)/)).toBeInTheDocument();
  });

  it("does not accept a gross result from the wrong scenario version", async () => {
    api.read.mockImplementation((_client: number, id: string) => Promise.resolve(admission(id, 1)));
    render(<ScenarioOverviewComparison clientId={7} scenarios={scenarios} retirementAge={null} />);
    await waitFor(() => expect(screen.queryByText("טוען...")).not.toBeInTheDocument());
    expect(screen.getAllByText("350.00 ₪ (אומדן)")).toHaveLength(1);
    expect(screen.getAllByText("לא נקבע בנפרד לחלופה")).toHaveLength(2);
    expect(api.read).toHaveBeenCalledTimes(2);
  });

  it("shows canonical monthly income and planned receipts for the selected month only", async () => {
    api.read.mockRejectedValue(new Error("unavailable"));
    const period = "2031-04";
    const unified = (scenarioId: string, version: number) => ({
      schema_version: "UNIFIED_RETIREMENT_SCENARIO_ENGINE_BINDINGS_V1",
      identity: { client_id: 7, scenario_id: scenarioId, scenario_version: version, scenario_status: "draft" },
      manifest_fingerprint: H, result_fingerprint: H, execution_allowed: false,
      domain_results: {
        pension_gross: { state: "BLOCKED", result: null, result_fingerprint: null },
        monthly_cashflow: { state: "NONBINDING_GROSS", result_fingerprint: H,
          result: { cashflow_state: "COMPLETE", monthly_rows: [{
            month: period, cashflow_state: "COMPLETE", known_income_subtotal_ils: "1000.00",
            gross_income_total_ils: "1500.00",
          }] } },
        capital: { state: "BLOCKED", result: null, result_fingerprint: null },
      },
      hypothetical_withdrawal_simulation: {
        client_id: 7, scenario_id: scenarioId, scenario_version: version,
        manifest_fingerprint: H, execution_allowed: false,
        dated_planning_receipts: [{
          month: period, decision_id: "d", event_date: "2031-04-15", planned_receipt_ils: "30.00",
          receipt_kind: "PLANNED_NOT_PAID_OR_AUTHORIZED",
        }],
        capital_at_source_reference: [],
      },
    });
    api.unified.mockImplementation((_client: number, id: string, version: number) =>
      Promise.resolve(unified(id, version)));
    render(<ScenarioOverviewComparison clientId={7} scenarios={scenarios} retirementAge={67}/>);
    fireEvent.change(screen.getByLabelText("חודש להשוואת הכנסות ברוטו"), {
      target: { value: `01/${period.slice(5, 7)}/${period.slice(0, 4)}` },
    });
    await waitFor(() => expect(screen.getAllByText("1000.00 ₪")).toHaveLength(2));
    expect(screen.getAllByText("1500.00 ₪")).toHaveLength(2);
    expect(screen.getAllByText(/30\.00 ₪ \(תכנון בלבד, לא שולם/)).toHaveLength(2);
    expect(api.unified).toHaveBeenCalledWith(7, "a", 1, period);
    expect(api.unified).toHaveBeenCalledWith(7, "b", 2, period);
    expect(screen.queryByText("0 ₪")).not.toBeInTheDocument();
  });

  it("rejects a bound result with an unrelated scenario identity", async () => {
    api.read.mockRejectedValue(new Error("unavailable"));
    api.unified.mockResolvedValue({
      identity: {client_id: 7, scenario_id: "another-scenario", scenario_version: 1, scenario_status: "draft"},
      result_fingerprint: H, manifest_fingerprint: H, execution_allowed: false,
    });
    render(<ScenarioOverviewComparison clientId={7} scenarios={scenarios} retirementAge={67}/>);
    await waitFor(() => expect(screen.queryByText("טוען...")).not.toBeInTheDocument());
    expect(screen.queryByText(/30.00 ₪/)).not.toBeInTheDocument();
    expect(screen.getAllByText("טרם ניתן לחישוב").length).toBeGreaterThan(2);
  });

  it("fails closed when the result endpoint is unavailable", async () => {
    api.read.mockRejectedValue(new Error("blocked"));
    render(<ScenarioOverviewComparison clientId={7} scenarios={scenarios} retirementAge={67} />);
    await waitFor(() => expect(screen.queryByText("טוען...")).not.toBeInTheDocument());
    expect(screen.queryByText("350.00 ₪ (אומדן)")).not.toBeInTheDocument();
    expect(screen.getAllByText("טרם ניתן לחישוב").length).toBeGreaterThan(2);
  });
});
