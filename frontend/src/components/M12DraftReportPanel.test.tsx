import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { M12DraftReportPanel } from "./M12DraftReportPanel";

const load = vi.fn();
const getCapability = vi.fn();
const download = vi.fn();
vi.mock("../api/scenarioStage6Api", () => ({
  readStage6GrossResultsCapability: (...args: unknown[]) => getCapability(...args),
}));
vi.mock("../api/m12DraftReportApi", () => ({
  loadM12Draft: (...args: unknown[]) => load(...args),
  downloadM12DraftPdf: (...args: unknown[]) => download(...args),
}));

afterEach(() => {
  vi.clearAllMocks();
  getCapability.mockResolvedValue(false);
});
getCapability.mockResolvedValue(false);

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

it.each(["conversion", "manual"] as const)("renders saved %s pension and only a computed rate", async (origin) => {
  const fixation = {
    source_state: "AVAILABLE",
    saved_pensions: [{origin, payer_name:"קצבת בדיקה", monthly_amount_ils:"6000.00", start_date:"2026-01-01"}],
    simulation: null,
  };
  const base = {
    generated_at:"2026-12-08T12:00:00Z",
    client:{name:"לקוח בדיקה"}, pension_products:[], capital_assets:[], incomes:[], expenses:[],
    scenarios:[], assumptions:[], missing_information:[], warnings:[], preferred:null,
  };
  load.mockResolvedValueOnce({...base, fixation_summary:fixation}).mockResolvedValueOnce({...base,
    fixation_summary:{...fixation, simulation:{
      monthly_exemption_ceiling_ils:"5422.25", remaining_exempt_capital_ils:"976005",
      exemption_rate_percent:"57.5",
    }},
  });
  render(<M12DraftReportPanel clientId={7} />);
  fireEvent.click(screen.getByRole("button", {name:"הפק טיוטת תכנון פרישה"}));
  expect(await screen.findByRole("heading", {name:"קצבאות שמורות"})).toBeInTheDocument();
  expect(screen.getByText(origin === "conversion" ? "המרת יתרה" : "הזנה ידנית")).toBeInTheDocument();
  expect(screen.getByText("6,000 ₪")).toBeInTheDocument();
  expect(screen.getByText("01/01/2026")).toBeInTheDocument();
  expect(screen.getByText("לא חושב פטור לקצבה בטיוטה זו.")).toBeInTheDocument();
  expect(screen.queryByRole("heading", {name:"קיבוע זכויות: תוצאת סימולציה"})).toBeNull();
  expect(screen.queryByText(/57[.]5%/)).toBeNull();
  fireEvent.click(screen.getByRole("button", {name:"הפק טיוטת תכנון פרישה"}));
  expect(await screen.findByText("57.5%")).toBeInTheDocument();
  const saved = screen.getByRole("region", {name:"קצבאות שמורות"});
  const simulated = screen.getByRole("region", {name:"קיבוע זכויות: תוצאת סימולציה"});
  expect(saved).toHaveTextContent("6,000 ₪");
  expect(saved).not.toHaveTextContent("57.5%");
  expect(simulated).toHaveTextContent("57.5%");
  expect(simulated).not.toHaveTextContent("קצבת בדיקה");
  expect(screen.getByText("5,422.25 ₪")).toBeInTheDocument();
  expect(screen.getByText("976,005 ₪")).toBeInTheDocument();
  expect(screen.queryByText("לא חושב פטור לקצבה בטיוטה זו.")).toBeNull();
});

it.each([true, false])("labels a prior preferred selection consistently (outdated=%s)", async outdated => {
  load.mockResolvedValue({
    document_kind: "M12_FIRST_STAGE_DRAFT", draft: true, generated_at: "2026-12-09T12:00:00Z",
    client: { name: "תיק פיקטיבי", birth_date: null, employment_status: null,
      planned_retirement_date: null, planned_retirement_age: null },
    pension_products: [], capital_assets: [], incomes: [], expenses: [],
    scenarios: [{ scenario_id: "b", name: "חלופה ב", version: 2, status: "draft", preferred: true, decisions: [] }],
    preferred: { name: "חלופה ב", version_at_selection: outdated ? 1 : 2,
      rationale: "נימוק לדוגמה", saved_at: "2026-12-09T12:00:00Z", outdated },
    assumptions: [], missing_information: [], warnings: [], cashflow_results: null,
    calculation_traceability: "not_established",
  });
  render(<M12DraftReportPanel clientId={9} />);
  fireEvent.click(screen.getByRole("button", { name: "הפק טיוטת תכנון פרישה" }));
  if (outdated) {
    expect(await screen.findByText("נימוק הבחירה הקודמת:")).toBeInTheDocument();
    expect(screen.getAllByText(/חלופה ב \(נבחרה בגרסה קודמת\)/)).toHaveLength(2);
    expect(screen.queryByText(/חלופה ב \(מועדפת\)/)).toBeNull();
  } else {
    expect(await screen.findByText("נימוק המתכנן:")).toBeInTheDocument();
    expect(screen.getAllByText(/חלופה ב \(מועדפת\)/)).toHaveLength(2);
    expect(screen.queryByText(/נבחרה בגרסה קודמת/)).toBeNull();
  }
});

it("passes the selected month and preview fingerprint to the PDF and clears stale preview on month change", async () => {
  getCapability.mockResolvedValue(true);
  const fingerprint = "a".repeat(64);
  const content = {
    document_kind: "M12_FIRST_STAGE_DRAFT", draft: true, generated_at: "2026-12-09T12:00:00Z",
    client: { name: "תיק פיקטיבי", birth_date: null, employment_status: null,
      planned_retirement_date: null, planned_retirement_age: null },
    pension_products: [], capital_assets: [], incomes: [], expenses: [],
    scenarios: [], preferred: null, assumptions: [], missing_information: [], warnings: [],
    cashflow_results: null, calculation_traceability: "not_established", preview_fingerprint: fingerprint,
  };
  load.mockResolvedValue({...content, gross_month: {month:"2040-01", state:"COMPLETE", gross_ils:"1983.77"},
    unified_financial_results: {scenario_version: 1, domains: {
      pension_gross: {state: "NONBINDING_ESTIMATE", result: {monthly_pension_gross_total_ils: "6.00"}},
    }},
  });
  download.mockRejectedValue(new Error("הנתונים השתנו"));
  render(<M12DraftReportPanel clientId={9} />);
  const month = await screen.findByLabelText("חודש לתזרים ברוטו (לא חובה)");
  fireEvent.change(month, {target: {value: "2040-01"}});
  fireEvent.click(screen.getByRole("button", {name: "הפק טיוטת תכנון פרישה"}));
  expect(await screen.findByText("1,983.77 ₪")).toBeInTheDocument();
  expect(screen.getByText(/קצבה חודשית ברוטו מהחלטות החלופה: 6 ₪/)).toBeInTheDocument();
  expect(load).toHaveBeenLastCalledWith(9, expect.any(AbortSignal), "2040-01");
  fireEvent.click(screen.getByRole("button", {name: "הורד טיוטת תכנון פרישה (PDF)"}));
  expect(download).toHaveBeenLastCalledWith(9, "2040-01", fingerprint);
  expect(await screen.findByRole("alert")).toHaveTextContent("הנתונים השתנו");
  fireEvent.change(month, {target: {value: "2040-02"}});
  expect(screen.queryByText("1,983.77 ₪")).toBeNull();
  expect(screen.queryByRole("button", {name:"הורד טיוטת תכנון פרישה (PDF)"})).toBeNull();
  load.mockResolvedValue({...content, gross_month: {month:"2040-02", state:"PARTIAL_MONTH", gross_ils:null}});
  fireEvent.click(screen.getByRole("button", {name: "הפק טיוטת תכנון פרישה"}));
  expect(await screen.findByText("חודש חלקי: אין אומדן ברוטו לחודש זה.")).toBeInTheDocument();
});

it("separates counts of each planning action from monetary outcomes", async () => {
  const decision = {component:"תגמולי_עובד_אחרי_2000", declared_amount:"4200.00", validation_state:"unverified"};
  load.mockResolvedValue({
    client:{name:"תיק לבדיקה"}, pension_products:[], capital_assets:[], incomes:[], expenses:[],
    scenarios:[
      {scenario_id:"planned",name:"חלופה עם הקצאות",preferred:true,status:"draft",version:1,
        decisions:[{...decision,action:"pension"},{...decision,action:"capitalization_planned"}]},
      {scenario_id:"empty",name:"חלופה ללא הקצאות",preferred:false,status:"draft",version:1,decisions:[]},
    ],
    preferred:null, assumptions:[], missing_information:[], warnings:[],
  });
  render(<M12DraftReportPanel clientId={7} />);
  fireEvent.click(screen.getByRole("button", {name:"הפק טיוטת תכנון פרישה"}));
  const section=await screen.findByRole("region",{name:"השוואת החלטות תכנון בין החלופות"});
  const table=within(section).getByRole("table");
  const [, withDecisions, withoutDecisions]=within(table).getAllByRole("row");
  expect(within(withDecisions).getAllByRole("cell").map(c=>c.textContent))
    .toEqual(["חלופה עם הקצאות (מועדפת)","2","1","0","1"]);
  expect(within(withoutDecisions).getAllByRole("cell").map(c=>c.textContent))
    .toEqual(["חלופה ללא הקצאות","0","0","0","0"]);
  expect(section).not.toHaveTextContent("₪");
  expect(section).not.toHaveTextContent("תוצאה כספית מאומתת");
  expect(within(section).getByText("הטבלה מציגה מספר החלטות, לא סכומי קצבה או הון.")).toBeInTheDocument();
});
