import { render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ScenarioDraft } from "../api/scenarioDraftsApi";
import { ScenarioOverviewComparison } from "./ScenarioOverviewComparison";

const api = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("../api/scenarioDraftsApi", async importOriginal => ({
  ...(await importOriginal<typeof import("../api/scenarioDraftsApi")>()),
  readCalculationAdmission: api.read,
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
  beforeEach(() => api.read.mockReset());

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

  it("does not accept a gross result from the wrong scenario version", async () => {
    api.read.mockImplementation((_client: number, id: string) => Promise.resolve(admission(id, 1)));
    render(<ScenarioOverviewComparison clientId={7} scenarios={scenarios} retirementAge={null} />);
    await waitFor(() => expect(screen.queryByText("טוען...")).not.toBeInTheDocument());
    expect(screen.getAllByText("350.00 ₪ (אומדן)")).toHaveLength(1);
    expect(screen.getAllByText("לא נקבע")).toHaveLength(2);
    expect(api.read).toHaveBeenCalledTimes(2);
  });

  it("fails closed when the result endpoint is unavailable", async () => {
    api.read.mockRejectedValue(new Error("blocked"));
    render(<ScenarioOverviewComparison clientId={7} scenarios={scenarios} retirementAge={67} />);
    await waitFor(() => expect(screen.queryByText("טוען...")).not.toBeInTheDocument());
    expect(screen.queryByText("350.00 ₪ (אומדן)")).not.toBeInTheDocument();
    expect(screen.getAllByText("טרם ניתן לחישוב").length).toBeGreaterThan(2);
  });
});
