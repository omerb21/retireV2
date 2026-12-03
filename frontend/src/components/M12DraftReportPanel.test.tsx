import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { M12DraftReportPanel } from "./M12DraftReportPanel";

const load = vi.fn();
vi.mock("../api/m12DraftReportApi", () => ({
  loadM12Draft: (...args: unknown[]) => load(...args),
  downloadM12DraftPdf: vi.fn(),
}));

afterEach(() => vi.clearAllMocks());

it("renders professional M12 values in Hebrew without changing their canonical API values", async () => {
  load.mockResolvedValue({
    document_kind: "M12_FIRST_STAGE_DRAFT", draft: true,
    generated_at: "2026-11-25T10:00:00Z",
    client: { name: "לקוח סינתטי", birth_date: "1960-01-02",
      employment_status: "not_currently_working", planned_retirement_date: "2027-03-04",
      planned_retirement_age: 67 },
    pension_products: [{ name: "קרן בדיקה", type: "pension_fund", provider: null,
      reported_total: "12345678901234567890.50", statement_date: "2026-10-01",
      verification: "unverified" }],
    capital_assets: [{ name: "נכס בדיקה", category: "real estate", value: "1000.00",
      value_date: "2026-09-01", verification: "collected - not yet reviewed" }],
    incomes: [{ name: "הכנסה", amount: "5000.00", frequency: "monthly",
      amount_basis: "gross", verification: "verified" }], expenses: [],
    scenarios: [{ name: "חלופה א", version: 2, status: "needs_revalidation", preferred: true,
      decisions: [{ component: "תגמולי_עובד_אחרי_2000", action: "pension", declared_amount: "100.00",
        effective_date: "2027-03-04", validation_state: "unverified", qualified_calculation: false }] }],
    preferred: null, assumptions: [],
    missing_information: [{ label: "מסמך חסר", status: "open" }], warnings: [],
    cashflow_results: null, calculation_traceability: "not_established",
  });

  render(<M12DraftReportPanel clientId={7} />);
  fireEvent.click(screen.getByRole("button", { name: "הפק טיוטת תכנון פרישה" }));

  expect(await screen.findByText(/אינו עובד כעת/)).toBeInTheDocument();
  expect(screen.getByText("קרן פנסיה")).toBeInTheDocument();
  expect(screen.getByText("טרם אומת")).toBeInTheDocument();
  expect(screen.getByText("מקרקעין")).toBeInTheDocument();
  expect(screen.getByText("חודשי")).toBeInTheDocument();
  expect(screen.getByText(/סטטוס חלופה: נדרשת בדיקה מחדש/)).toBeInTheDocument();
  expect(screen.getByText("קצבה")).toBeInTheDocument();
  expect(screen.getByText("תגמולי עובד אחרי 2000")).toBeInTheDocument();
  expect(screen.getByText(/מסמך חסר \(פתוח\)/)).toBeInTheDocument();
  expect(screen.getByText("12,345,678,901,234,567,890.5 ₪")).toBeInTheDocument();
  expect(screen.queryByText(/not_currently_working|pension_fund|needs_revalidation|unverified|תגמולי_עובד_אחרי_2000/)).toBeNull();
});

it("491 case 9: renders planned allocations, severance date and isolated 2.5% assumption", async () => {
  load.mockResolvedValue({
    document_kind: "M12_FIRST_STAGE_DRAFT", draft: true,
    generated_at: "2026-12-03T12:00:00Z",
    client: { name: "לקוח בדיקה", birth_date: null, employment_status: null,
      planned_retirement_date: null, planned_retirement_age: null },
    pension_products: [{ name: "מוצר בדיקה", type: "provident_fund",
      provider: null, reported_total: null, statement_date: null,
      verification: "unverified", components: [
        { component: "תגמולי_עובד_אחרי_2000", balance: "100.00" },
      ] }],
    capital_assets: [], incomes: [], expenses: [],
    scenarios: [{
      scenario_id: "case9", name: "חלופה א", version: 4, status: "draft",
      retirement_date: "2027-02-04", preferred: true,
      decisions: [
        { component: "תגמולי_עובד_אחרי_2000", action: "capital_asset",
          declared_amount: "30.00", effective_date: "2027-02-04",
          validation_state: "unverified", qualified_calculation: false },
        { component: "תגמולי_עובד_אחרי_2000", action: "capitalization_planned",
          declared_amount: "20.00", effective_date: "2027-02-04",
          validation_state: "needs_revalidation", qualified_calculation: false },
      ],
      severance_planning_decisions: [{
        source_kind: "pension_component", source_id: "source-severance",
        choice: "PLANNED_WITHDRAWAL", planned_amount_ils: "40.00",
        planned_date: "2027-02-04", state: "DRAFT_ONLY",
      }],
      scenario_specific_assumptions: [
        {title: "רגישות", value: "2.5%", rationale: "תרחיש ייחודי"},
      ],
    }, {
      scenario_id: "case10", name: "חלופה ב", version: 1, status: "draft",
      preferred: false, decisions: [], severance_planning_decisions: [],
      scenario_specific_assumptions: [],
    }],
    preferred: null, assumptions: [], missing_information: [], warnings: [],
    cashflow_results: null, calculation_traceability: "not_established",
  });
  render(<M12DraftReportPanel clientId={9} />);
  fireEvent.click(screen.getByRole("button", { name: "הפק טיוטת תכנון פרישה" }));
  expect((await screen.findAllByText(/חלופה א/)).length).toBeGreaterThan(0);
  expect(screen.getByText("היוון מתוכנן")).toBeInTheDocument();
  expect(screen.getByText("30 ₪")).toBeInTheDocument();
  expect(screen.getByText("20 ₪")).toBeInTheDocument();
  expect(screen.getByText("40 ₪")).toBeInTheDocument();
  expect(screen.getByText("משיכת פיצויים מתוכננת")).toBeInTheDocument();
  expect(screen.getAllByText("04/02/2027").length).toBeGreaterThan(0);
  expect(screen.getByText(/רגישות: 2.5%/)).toBeInTheDocument();
  expect(screen.getAllByText(/2.5%/)).toHaveLength(1);
  expect(screen.getByText(/לא חושב תקבול מהיוון/)).toBeInTheDocument();
  expect(screen.getByText(/לא נמסרה יתרה כוללת/)).toBeInTheDocument();
  expect(screen.getByText(/לא תועדו הנחות כלליות/)).toBeInTheDocument();
  expect(screen.queryByText(/תקבול מהיוון: 20/)).toBeNull();
});
