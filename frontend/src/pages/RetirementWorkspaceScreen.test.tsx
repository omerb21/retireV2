import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useNavigate } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { getClient, getClientProfile, updateClientCase, updateClientProfile, getEmploymentRecords, getGrants, getActualCapitalizations, getCapitalAssets, getRecurringIncomes, getRecurringExpenses, updateEmploymentRecord, createEmploymentRecord, createHistoricalEmploymentSettlement, deleteEmploymentRecord, updateGrant, createGrantForEmployment, linkGrantToEmployment, deleteGrant, type ClientDetailItem } from "../api/clientsApi";
import { listPensionProducts, importPensionProducts, savePensionProduct, type PensionProduct } from "../api/pensionProductsApi";
import { RetirementWorkspaceScreen } from "./RetirementWorkspaceScreen";
vi.mock("../components/ScenarioDraftPanel", () => ({
  ScenarioDraftPanel: ({ initialSource, onDirtyChange }: { initialSource?: { productId: string; componentCode: string } | null; onDirtyChange?: (dirty: boolean) => void }) =>
    <section aria-label="עורך חלופות שמורות">
      {initialSource ? initialSource.productId + "|" + initialSource.componentCode : "חלופות שמורות"}
      <button type="button" onClick={() => onDirtyChange?.(true)}>ערוך המרה לא שמורה</button>
      <button type="button" onClick={() => onDirtyChange?.(false)}>בטל המרה לא שמורה</button>
    </section>,
}));

vi.mock("../components/M12DraftReportPanel", () => ({
  M12DraftReportPanel: ({ clientId }: { clientId: number }) =>
    <section aria-label="M12 טיוטת תכנון פרישה">
      <button type="button">הפק טיוטת תכנון פרישה</button>
      <span>תיק פעיל למסמך: {clientId}</span>
    </section>,
}));

vi.mock("./AdvisoryMissingInformationSection", () => ({
  AdvisoryMissingInformationSection: ({ clientId }: { clientId: number }) =>
    <section aria-label="ניהול מידע חסר לייעוץ">מידע חסר בתיק {clientId}</section>,
}));
vi.mock("./PlannerAssumptionsSection", () => ({
  PlannerAssumptionsSection: ({ clientId }: { clientId: number }) =>
    <section aria-label="ניהול הנחות מתכנן">הנחות מתכנן בתיק {clientId}</section>,
}));

vi.mock("../api/clientsApi", () => ({
  getClient: vi.fn(), getClientProfile: vi.fn(), updateClientCase: vi.fn(), updateClientProfile: vi.fn(),
  getEmploymentRecords: vi.fn(), getGrants: vi.fn(), getActualCapitalizations: vi.fn(),
  getCapitalAssets: vi.fn(), getRecurringIncomes: vi.fn(), getRecurringExpenses: vi.fn(),
  getRetirementTimingWorkIntentions: vi.fn(),
  createCapitalAsset: vi.fn(), updateCapitalAsset: vi.fn(), archiveCapitalAsset: vi.fn(),
  createRecurringIncome: vi.fn(), updateRecurringIncome: vi.fn(), archiveRecurringIncome: vi.fn(),
  createRecurringExpense: vi.fn(), updateRecurringExpense: vi.fn(), archiveRecurringExpense: vi.fn(),
  createRetirementTimingWorkIntention: vi.fn(), updateRetirementTimingWorkIntention: vi.fn(),
  updateEmploymentRecord: vi.fn(), createEmploymentRecord: vi.fn(), createHistoricalEmploymentSettlement: vi.fn(), deleteEmploymentRecord: vi.fn(), updateGrant: vi.fn(), createGrantForEmployment: vi.fn(), linkGrantToEmployment: vi.fn(), deleteGrant: vi.fn(),
}));
vi.mock("../api/pensionProductsApi", () => ({
  listPensionProducts: vi.fn(),
  importPensionProducts: vi.fn(),
  savePensionProduct: vi.fn(),
}));

function client(id = 1): ClientDetailItem {
  return {
    client_id: id,
    full_name: id === 1 ? "לקוח א" : "לקוח ב",
    id_number: id === 1 ? "000000001" : "000000002",
    birth_date: "1963-01-01",
    file_status: "file_created",
    professional_identification_status: "professionally_identified",
  };
}

function product(id = 1): PensionProduct {
  return {
    product_id: "p" + id, client_id: id, version: 1,
    product_name: "קרן פנסיה " + (id === 1 ? "א" : "ב"),
    source_kind: "imported", product_type: "קרן פנסיה",
    provider_name: "חברת ניהול", provider_identifier: null,
    account_reference: "123", start_date: null, statement_date: "2026-09-30",
    historical_employers: [], reported_product_total: "150.00",
    reported_rewards_total: null, reported_severance_total: null,
    components: {
      "פיצויים_מעסיק_נוכחי": "100.00",
      "פיצויים_לאחר_התחשבנות": "50.00",
    },
    conversion_components: [
      { component_id: "c1", component_code: "פיצויים_מעסיק_נוכחי",
        balance: "100.00", allowed_destinations: { pension: "taxable", capital: "exempt" } },
      { component_id: "c2", component_code: "פיצויים_לאחר_התחשבנות",
        balance: "50.00", allowed_destinations: { pension: "taxable", capital: "exempt" } },
    ],
    reconciliation: {
      rewards_component_sum: "0.00", severance_component_sum: "150.00",
      product_component_sum: "150.00", product_discrepancy: "0.00",
    },
    updated_at: "2026-09-30T12:00:00Z",
  };
}

function SwitchClient() {
  const navigate = useNavigate();
  return <>
    <button type="button" onClick={() => navigate("/clients/1/workspace")}>עבור ללקוח א</button>
    <button type="button" onClick={() => navigate("/clients/2/workspace")}>עבור ללקוח ב</button>
    <button type="button" onClick={() => navigate("/clients/1/workspace?step=supplement")}>חזור לנתונים משלימים</button>
  </>;
}

function open() {
  return render(<MemoryRouter initialEntries={["/clients/1/workspace"]}>
    <SwitchClient />
    <Routes>
      <Route path="/clients/:clientId/workspace" element={<RetirementWorkspaceScreen />} />
    </Routes>
  </MemoryRouter>);
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getClient).mockImplementation(id => Promise.resolve(client(id)));
  vi.mocked(getClientProfile).mockResolvedValue({ profile: null });
  vi.mocked(getEmploymentRecords).mockResolvedValue([]);
  vi.mocked(getGrants).mockResolvedValue([]);
  vi.mocked(getActualCapitalizations).mockResolvedValue([]);
  vi.mocked(getCapitalAssets).mockResolvedValue([]);
  vi.mocked(getRecurringIncomes).mockResolvedValue([]);
  vi.mocked(getRecurringExpenses).mockResolvedValue([]);
  vi.mocked(listPensionProducts).mockImplementation(id => Promise.resolve([product(id)]));
});

describe("סביבת העבודה המקצועית החדשה", () => {

  it("shows the component sum without presenting it as a verified balance and keeps reported balance and gap at the end", async () => {
    vi.mocked(listPensionProducts).mockResolvedValue([{ ...product(), start_date: "2010-03-04",
      historical_employers: ["מעסיק היסטורי"], reported_product_total: "175.00" }]);
    open();
    const ledger = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    const headers = within(ledger).getAllByRole("columnheader").map(node => node.textContent);
    expect(headers.slice(0, 6)).toEqual(["תוכנית / פוליסה", "גוף מנהל", "תאריך התחלה", "סוג מוצר", "מעסיקים היסטוריים", "יתרה"]);
    expect(headers.slice(-2)).toEqual(["יתרה מדווחת", "פער"]);
    expect(within(ledger).getByText("סכום רכיבי הכספים בלבד, לא יתרה מאומתת")).toBeInTheDocument();
    expect(within(ledger).getByText("04/03/2010")).toBeInTheDocument();
    expect(within(ledger).getByText("מעסיק היסטורי")).toBeInTheDocument();
  });

  it("marks a component total unverified when source classification is unresolved", async () => {
    vi.mocked(listPensionProducts).mockResolvedValue([{ ...product(), source_history: [{
      checksum: "x", filename: "synthetic.xml", statement_date: "2026-09-30",
      diagnostics: [{ code: "unmapped_layer", unresolved: true, value: "25.00" }],
    }] }]);
    open();
    expect(await screen.findByText("סכום רכיבי הכספים, קיימת אי־ודאות במיפוי")).toBeInTheDocument();
    expect(screen.getByText("שכבת יתרה במקור לא מופתה לרכיב מקצועי")).toBeInTheDocument();
  });

  it("shows unresolved mapping even when the reported balance matches the component sum", async () => {
    vi.mocked(listPensionProducts).mockResolvedValue([{ ...product(), source_history: [{
      checksum: "x", filename: "synthetic.xml", statement_date: "2026-09-30",
      diagnostics: [{ code: "unclassified_source", unresolved: true, value: "25.00" }],
    }] }]);
    open();
    const ledger = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    expect(within(ledger).getByText("סכום רכיבי הכספים, קיימת אי־ודאות במיפוי")).toBeInTheDocument();
    expect(within(ledger).getByText("יתרה במקור טרם מופתה לרכיב מקצועי")).toBeInTheDocument();
    expect(within(ledger).getByText("ללא פער כספי")).toBeInTheDocument();
  });

  it("removes employment and grants only through their existing guarded endpoints", async () => {
    vi.mocked(getEmploymentRecords).mockResolvedValue([{ employment_record_id: "e1", client_id: 1,
      employer_name: "מעסיק בדיקה", work_start_date: "2020-01-01", work_end_date: "2021-01-01",
      is_current: false, notes: null, exempt_grant_status: "recorded" }]);
    vi.mocked(getGrants).mockResolvedValue([{ grant_id: "g1", client_id: 1, employment_record_id: "e1",
      employer_name: "מעסיק בדיקה", employer_withholding_file_number: "1", employment_start_date: "2020-01-01",
      employment_end_date: "2021-01-01", grant_receipt_date: "2021-02-01", exempt_grant_amount: "10.00" }]);
    vi.mocked(deleteGrant).mockResolvedValue({});
    vi.mocked(deleteEmploymentRecord).mockResolvedValue({});
    vi.spyOn(window, "confirm").mockReturnValue(true);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: /3\. נתונים משלימים/ }));
    fireEvent.change(await screen.findByLabelText("קטגוריית נתונים משלימים"), { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "הסר מענק" }));
    await waitFor(() => expect(deleteGrant).toHaveBeenCalledWith(1, "g1"));
    fireEvent.change(screen.getByLabelText("קטגוריית נתונים משלימים"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "הסר רשומת תעסוקה" }));
    await waitFor(() => expect(deleteEmploymentRecord).toHaveBeenCalledWith(1, "e1"));
  });

  it("blocks step and query navigation while scenario conversion input is unsaved", async () => {
    open();
    await screen.findByText(/תיק פעיל: לקוח א/);
    fireEvent.click(screen.getByRole("button", { name: /4\. תכנון תרחישים/ }));
    fireEvent.click(screen.getByRole("button", { name: "ערוך המרה לא שמורה" }));
    const unload = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unload);
    expect(unload.defaultPrevented).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /5\. תוצאות והשוואה/ }));
    expect(screen.getByRole("heading", { name: "תכנון תרחישים" })).toBeTruthy();
    expect(screen.getByText(/יש לשמור או לבטל את תיקון הנתונים/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "חזור לנתונים משלימים" }));
    expect(screen.getByRole("heading", { name: "תכנון תרחישים" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "בטל המרה לא שמורה" }));
    fireEvent.click(screen.getByRole("button", { name: /5\. תוצאות והשוואה/ }));
    expect(screen.getByRole("heading", { name: "תוצאות והשוואה" })).toBeTruthy();
  });

  it("requires explicit confirmation before leaving an unsaved scenario for another client", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    try {
      open();
      await screen.findByText(/תיק פעיל: לקוח א/);
      fireEvent.click(screen.getByRole("button", { name: /4\. תכנון תרחישים/ }));
      fireEvent.click(screen.getByRole("button", { name: "ערוך המרה לא שמורה" }));
      fireEvent.click(screen.getByRole("link", { name: "החלפת לקוח" }));
      expect(confirm).toHaveBeenCalledOnce();
      expect(screen.getByRole("heading", { name: "תכנון תרחישים" })).toBeTruthy();
      expect(screen.getByText(/תיק פעיל: לקוח א/)).toBeTruthy();
    } finally { confirm.mockRestore(); }
  });

  it("imports clearinghouse files inside the single money-color ledger without a second table", async () => {
    vi.mocked(listPensionProducts).mockResolvedValueOnce([product()]).mockResolvedValueOnce([
      { ...product(), product_name: "קרן מסלקה", reported_product_total: "250.00" }
    ]);
    vi.mocked(importPensionProducts).mockResolvedValue({
      batch_identity: "synthetic-batch", file_count: 1, product_count: 1,
      products: [{ ...product(), product_name: "קרן מסלקה", reported_product_total: "250.00" }],
      diagnostics: [],
    });
    open();
    const grid = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    expect(within(grid).getByText("קרן פנסיה א")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "רשימת מוצרים פנסיוניים" })).toBeNull();
    fireEvent.change(screen.getByLabelText("קובצי מסלקה"), {
      target: { files: [new File(["<source/>"], "synthetic.xml", { type: "text/xml" })] }
    });
    fireEvent.submit(screen.getByRole("button", { name: "ייבוא מסלקה ועדכון הטבלה" }).closest("form")!);
    await waitFor(() => expect(importPensionProducts).toHaveBeenCalledWith(1, expect.any(Array)));
    expect(await within(grid).findByText("קרן מסלקה")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("טבלת צבעי הכסף עודכנה");
  });

  it("shows existing unmapped source warnings in the single money-color table without changing balances", async () => {
    vi.mocked(listPensionProducts).mockResolvedValue([{
      ...product(), components: { ...product().components, "פיצויים_לאחר_התחשבנות": "0.00" },
      source_history: [{
        checksum: "synthetic-checksum", filename: "synthetic.xml", statement_date: "2026-09-30",
        diagnostics: [{ code: "UNMAPPED", state: "SOURCE_PRESENT_NONZERO_UNMAPPED", unresolved: true }],
      }],
    }]);
    open();
    const ledger = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    expect(within(ledger).queryByRole("columnheader", { name: "מצב מקור וקליטה" })).toBeNull();
    expect(screen.getByRole("region", { name: "פערי מיפוי ונתוני מקור" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "הצג רק פערי התאמה" }));
    expect(within(ledger).getByText("קרן פנסיה א")).toBeInTheDocument();
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("returns to the requested workspace step without changing client data", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    // A specialist return link uses the same workspace URL with a step query.
    // Navigation remains client-scoped and read-only.
    fireEvent.click(screen.getByRole("button", { name: "חזור לנתונים משלימים" }));
    await screen.findByRole("heading", { name: "נתונים משלימים" });
    expect(updateClientCase).not.toHaveBeenCalled();
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("keeps intake inside the professional workspace and saves explicit client facts", async () => {
    vi.mocked(updateClientCase).mockResolvedValue({
      client_id: 1, display_name: "לקוח א", id_number: "000000001",
      birth_date: "1963-01-01", gender: "זכר", employment_status: "salaried_employee",
      planned_retirement_age: 67, planned_retirement_date: null,
      lifecycle_status: "draft",
      completeness: { status: "complete", missing_field_ids: [], conflicting_field_ids: [] },
      updated_at: "2026-11-11T12:00:00Z",
    });
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "1. תיק לקוח" }));
    expect(screen.getByRole("region", { name: "פרטי הלקוח ותכנון פרישה" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "מגדר" }), { target: { value: "male" } });
    fireEvent.click(screen.getByRole("button", { name: "שמירת פרטי תיק" }));
    await waitFor(() => expect(updateClientCase).toHaveBeenCalledWith(1, expect.objectContaining({
      gender: "male", id_number: "000000001"
    })));
    expect(await screen.findByText("פרטי תיק הפרישה נשמרו.")).toBeInTheDocument();
  });

  it("loads a single ledger from authoritative client/product APIs and never writes on selection", async () => {
    open();
    const region = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    expect(within(region).getAllByRole("row")).toHaveLength(2);
    expect(within(region).getByText("קרן פנסיה א")).toBeInTheDocument();
    fireEvent.click(within(region).getByRole("button", { name: "פיצויים מעסיק נוכחי — קרן פנסיה א" }));
    expect(screen.getByText("1 רכיבים נבחרו")).toBeInTheDocument();
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("corrects two selected factual components with one versioned PUT, preserving metadata", async () => {
    const result = { ...product(), version: 2,
      components: { ...product().components,
        "פיצויים_מעסיק_נוכחי": "90.00", "פיצויים_לאחר_התחשבנות": "60.00" } };
    vi.mocked(savePensionProduct).mockResolvedValue(result);
    open();
    const region = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(within(region).getByRole("button", { name: "פיצויים מעסיק נוכחי — קרן פנסיה א" }));
    fireEvent.click(within(region).getByRole("button", { name: "פיצויים לאחר התחשבנות — קרן פנסיה א" }));
    fireEvent.click(screen.getByRole("button", { name: "תיקון יתרות נבחרות" }));
    fireEvent.change(screen.getByRole("textbox", { name: "פיצויים מעסיק נוכחי" }),
      { target: { value: "90.00" } });
    fireEvent.change(screen.getByRole("textbox", { name: "פיצויים לאחר התחשבנות" }),
      { target: { value: "60.00" } });
    expect(savePensionProduct).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון נתונים" }));
    await waitFor(() => expect(savePensionProduct).toHaveBeenCalledWith(
      1, "p1", expect.objectContaining({
        expected_version: 1,
        product_name: "קרן פנסיה א",
        components: {
          "פיצויים_מעסיק_נוכחי": "90.00",
          "פיצויים_לאחר_התחשבנות": "60.00",
        },
      }),
    ));
    expect(savePensionProduct).toHaveBeenCalledTimes(1);
    expect(await within(region).findByText("90")).toBeInTheDocument();
  });

  it("does not claim success or discard a correction when the backend rejects the write", async () => {
    vi.mocked(savePensionProduct).mockRejectedValue(new Error("המוצר השתנה. יש לטעון מחדש לפני שמירה"));
    open();
    const region = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(within(region).getByRole("button", { name: "פיצויים מעסיק נוכחי — קרן פנסיה א" }));
    fireEvent.click(screen.getByRole("button", { name: "תיקון יתרות נבחרות" }));
    fireEvent.change(screen.getByRole("textbox", { name: "פיצויים מעסיק נוכחי" }),
      { target: { value: "90.00" } });
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון נתונים" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("המוצר השתנה");
    expect(screen.getByRole("textbox", { name: "פיצויים מעסיק נוכחי" })).toHaveValue("90.00");
    expect(within(region).getByText("100")).toBeInTheDocument();
  });

  it("shows only the canonical saved scenario editor and never the browser-only mock", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "4. תכנון תרחישים" }));
    expect(screen.getByRole("region", { name: "עורך חלופות שמורות" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "צור חלופת הדמיה" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "5. תוצאות והשוואה" }));
    expect(screen.getByRole("region", { name: "עורך חלופות שמורות" })).toBeInTheDocument();
    expect(screen.queryByText(/חלופת בדיקה 1/)).not.toBeInTheDocument();
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("passes a selected ledger source to the saved scenario editor without changing actual balances", async () => {
    open();
    const ledger = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(within(ledger).getByRole("button", { name: "פיצויים מעסיק נוכחי — קרן פנסיה א" }));
    fireEvent.click(screen.getByRole("button", { name: "העבר רכיב לחלופה שמורה" }));
    expect(screen.getByRole("region", { name: "עורך חלופות שמורות" })).toHaveTextContent("p1|פיצויים_מעסיק_נוכחי");
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("keeps an unsaved correction open when a workflow stage is clicked", async () => {
    open();
    const ledger = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(within(ledger).getByRole("button", { name: "פיצויים מעסיק נוכחי — קרן פנסיה א" }));
    fireEvent.click(screen.getByRole("button", { name: "תיקון יתרות נבחרות" }));
    fireEvent.change(screen.getByRole("textbox", { name: "פיצויים מעסיק נוכחי" }),
      { target: { value: "89.00" } });
    fireEvent.click(screen.getByRole("button", { name: "4. תכנון תרחישים" }));
    expect(screen.getByRole("alert")).toHaveTextContent("יש לשמור או לבטל");
    expect(screen.getByRole("textbox", { name: "פיצויים מעסיק נוכחי" })).toHaveValue("89.00");
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("rejects malformed monetary input before calling the factual write endpoint", async () => {
    open();
    const ledger = await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(within(ledger).getByRole("button", { name: "פיצויים מעסיק נוכחי — קרן פנסיה א" }));
    fireEvent.click(screen.getByRole("button", { name: "תיקון יתרות נבחרות" }));
    fireEvent.change(screen.getByRole("textbox", { name: "פיצויים מעסיק נוכחי" }),
      { target: { value: "-10" } });
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון נתונים" }));
    expect(screen.getByRole("alert")).toHaveTextContent("לא שליליים");
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("rejects a late B response after an A-to-B-to-A route change", async () => {
    let resolveSecond!: (value: ClientDetailItem) => void;
    const second = new Promise<ClientDetailItem>(resolve => { resolveSecond = resolve; });
    vi.mocked(getClient).mockImplementation(id => id === 2 ? second : Promise.resolve(client(id)));
    open();
    expect(await screen.findByText("קרן פנסיה א")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "עבור ללקוח ב" }));
    fireEvent.click(screen.getByRole("button", { name: "עבור ללקוח א" }));
    expect(await screen.findByText("קרן פנסיה א")).toBeInTheDocument();
    await act(async () => { resolveSecond(client(2)); await second; });
    expect(screen.queryByText("קרן פנסיה ב")).toBeNull();
    expect(screen.queryByText("לקוח ב")).toBeNull();
    expect(screen.getByText("קרן פנסיה א")).toBeInTheDocument();
  });
  it("shows read-only supplementary counts from actual scoped GET responses", async () => {
    vi.mocked(getEmploymentRecords).mockResolvedValue([{
      employment_record_id: "e1", client_id: 1, employer_name: "מעסיק",
      work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null,
    }]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    expect(await screen.findByRole("heading", { name: "רשומות תעסוקה (1)" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("טוען נתונים משלימים...")).toBeNull());
    expect(screen.getByText("מעסיק")).toBeInTheDocument();
    expect(getEmploymentRecords).toHaveBeenCalledWith(1);
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("explains write-conflict safety without displaying internal codes", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("שמירת נתונים מוגנת מפני דריסת שינויים");
    expect(note).toHaveTextContent("תתבקש לרענן ולבדוק אותו לפני שמירה");
    expect(note).not.toHaveTextContent("CAS");
    expect(note).not.toHaveTextContent("PKG02");
  });

  it("keeps supplementary editing in the central workspace without legacy navigation", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (0)" });
    expect(screen.queryByRole("link", { name: "פתיחת עריכה: רשומות תעסוקה" })).not.toBeInTheDocument();
    expect(screen.getByText(/עריכת תקופות תעסוקה והתחשבנות מתבצעת כאן/)).toBeInTheDocument();
    expect(screen.getByText(/תיקון מענקים מתוך הרשימה/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /ממשק הוותיק|פתיחת עריכה:/ })).not.toBeInTheDocument();
    expect(screen.getAllByText(/הוספה ועריכה של נתונים בקטגוריה זו זמינות כאן/)).toHaveLength(4);
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("edits an existing employment record in the workspace using its accepted PUT API", async () => {
    const initial = { employment_record_id: "e1", client_id: 1, employer_name: "מעסיק קודם",
      work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null };
    vi.mocked(getEmploymentRecords).mockResolvedValueOnce([initial])
      .mockResolvedValueOnce([{ ...initial, employer_name: "מעסיק מתוקן" }]);
    vi.mocked(updateEmploymentRecord).mockResolvedValue({ ...initial, employer_name: "מעסיק מתוקן" });
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByText("מעסיק קודם");
    fireEvent.click(screen.getByRole("button", { name: "תקן רשומת תעסוקה" }));
    fireEvent.change(screen.getByRole("textbox", { name: "שם מעסיק" }), {
      target: { value: "מעסיק מתוקן" },
    });
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון תעסוקה" }));
    await screen.findByText("מעסיק מתוקן");
    expect(updateEmploymentRecord).toHaveBeenCalledWith(1, "e1", {
      employer_name: "מעסיק מתוקן", work_start_date: "2000-01-01",
      work_end_date: null, is_current: true, notes: null,
    });
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("rejects an employment end date before its start without a PUT", async () => {
    const initial = { employment_record_id: "e1", client_id: 1, employer_name: "מעסיק",
      work_start_date: "2020-01-01", work_end_date: "2021-01-01", is_current: false, notes: null };
    vi.mocked(getEmploymentRecords).mockResolvedValue([initial]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByText("מעסיק");
    fireEvent.click(screen.getByRole("button", { name: "תקן רשומת תעסוקה" }));
    fireEvent.change(within(screen.getByRole("button", { name: "שמור תיקון תעסוקה" }).closest("form")!).getByLabelText("תאריך סיום"), { target: { value: "01/01/2019" } });
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון תעסוקה" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("תאריך הסיום");
    expect(updateEmploymentRecord).not.toHaveBeenCalled();
  });

  it("does not apply an old client's employment save after switching client", async () => {
    const initial = { employment_record_id: "e1", client_id: 1, employer_name: "מעסיק",
      work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null };
    vi.mocked(getEmploymentRecords).mockImplementation(id => Promise.resolve(id === 1 ? [initial] : []));
    let resolveSave!: (record: typeof initial) => void;
    const pendingSave = new Promise<typeof initial>(resolve => { resolveSave = resolve; });
    vi.mocked(updateEmploymentRecord).mockReturnValue(pendingSave);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByText("מעסיק");
    fireEvent.click(screen.getByRole("button", { name: "תקן רשומת תעסוקה" }));
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון תעסוקה" }));
    fireEvent.click(screen.getByRole("button", { name: "עבור ללקוח ב" }));
    await screen.findByText("קרן פנסיה ב");
    await act(async () => { resolveSave(initial); await pendingSave; });
    expect(screen.queryByText("מעסיק")).toBeNull();
    expect(getEmploymentRecords).toHaveBeenCalledTimes(1);
  });

  it("updates an existing historical grant through its authorized API only", async () => {
    const record = {
      grant_id: "g1", client_id: 1, employer_name: "מעסיק קודם",
      employer_withholding_file_number: "123456789", employment_start_date: "2000-01-01",
      employment_end_date: "2010-01-01", grant_receipt_date: "2010-02-01",
      exempt_grant_amount: "1000.00",
    };
    vi.mocked(getGrants).mockResolvedValueOnce([record])
      .mockResolvedValueOnce([{ ...record, exempt_grant_amount: "1200.00" }]);
    vi.mocked(updateGrant).mockResolvedValue({ ...record, exempt_grant_amount: "1200.00" });
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "מענקים (1)" });
    fireEvent.click(screen.getByRole("button", { name: "תקן מענק" }));
    fireEvent.change(screen.getByRole("textbox", { name: "סכום מענק פטור מדווח" }), {
      target: { value: "1200.00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון מענק" }));
    await screen.findByText(/1200.00/);
    expect(updateGrant).toHaveBeenCalledWith(1, "g1", {
      employer_name: "מעסיק קודם", employer_withholding_file_number: "123456789",
      employment_start_date: "2000-01-01", employment_end_date: "2010-01-01",
      grant_receipt_date: "2010-02-01", exempt_grant_amount: "1200.00",
    });
    expect(savePensionProduct).not.toHaveBeenCalled();
  });

  it("rejects negative historical grant values without writing", async () => {
    const record = {
      grant_id: "g1", client_id: 1, employer_name: "מעסיק קודם",
      employer_withholding_file_number: "123456789", employment_start_date: "2000-01-01",
      employment_end_date: "2010-01-01", grant_receipt_date: "2010-02-01",
      exempt_grant_amount: "1000.00",
    };
    vi.mocked(getGrants).mockResolvedValue([record]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "מענקים (1)" });
    fireEvent.click(screen.getByRole("button", { name: "תקן מענק" }));
    fireEvent.change(screen.getByRole("textbox", { name: "סכום מענק פטור מדווח" }), {
      target: { value: "-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "שמור תיקון מענק" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("סכום מענק פטור");
    expect(updateGrant).not.toHaveBeenCalled();
  });

  it("keeps an unsaved supplementary employment edit when switching workflow stages", async () => {
    const record = { employment_record_id: "e1", client_id: 1, employer_name: "מעסיק",
      work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null };
    vi.mocked(getEmploymentRecords).mockResolvedValue([record]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByText("מעסיק");
    fireEvent.click(screen.getByRole("button", { name: "תקן רשומת תעסוקה" }));
    fireEvent.change(screen.getByRole("textbox", { name: "שם מעסיק" }), { target: { value: "עריכה שטרם נשמרה" } });
    fireEvent.click(screen.getByRole("button", { name: "4. תכנון תרחישים" }));
    expect(screen.getByRole("alert")).toHaveTextContent("יש לשמור או לבטל");
    expect(screen.getByRole("textbox", { name: "שם מעסיק" })).toHaveValue("עריכה שטרם נשמרה");
    expect(updateEmploymentRecord).not.toHaveBeenCalled();
  });

  it("preserves an unsaved employment edit when another supplementary record is opened", async () => {
    vi.mocked(getEmploymentRecords).mockResolvedValue([
      { employment_record_id: "e1", client_id: 1, employer_name: "מעסיק ראשון",
        work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null },
      { employment_record_id: "e2", client_id: 1, employer_name: "מעסיק שני",
        work_start_date: "2010-01-01", work_end_date: null, is_current: true, notes: null },
    ]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (2)" });
    fireEvent.click(screen.getAllByRole("button", { name: "תקן רשומת תעסוקה" })[0]);
    fireEvent.change(screen.getByRole("textbox", { name: "שם מעסיק" }), { target: { value: "טיוטה שלא נשמרה" } });
    fireEvent.click(screen.getAllByRole("button", { name: "תקן רשומת תעסוקה" })[1]);
    expect(screen.getByRole("alert")).toHaveTextContent("יש לשמור או לבטל");
    expect(screen.getByRole("textbox", { name: "שם מעסיק" })).toHaveValue("טיוטה שלא נשמרה");
    expect(updateEmploymentRecord).not.toHaveBeenCalled();
  });

  it("filters supplementary categories without changing stored facts", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "מענקים (0)" });
    const filter = screen.getByRole("combobox", { name: "קטגוריית נתונים משלימים" });
    fireEvent.change(filter, { target: { value: "1" } });
    expect(screen.getByRole("heading", { name: "מענקים (0)" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "רשומות תעסוקה (0)" })).toBeNull();
    fireEvent.change(filter, { target: { value: "all" } });
    expect(screen.getByRole("heading", { name: "רשומות תעסוקה (0)" })).toBeInTheDocument();
    expect(updateGrant).not.toHaveBeenCalled();
    expect(updateEmploymentRecord).not.toHaveBeenCalled();
  });

  it("guards return to all supplementary data while an employment edit is open", async () => {
    vi.mocked(getEmploymentRecords).mockResolvedValue([{
      employment_record_id: "e1", client_id: 1, employer_name: "מעסיק",
      work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null,
    }]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (1)" });
    const filters = screen.getByRole("combobox", { name: "קטגוריית נתונים משלימים" });
    fireEvent.change(filters, { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "תקן רשומת תעסוקה" }));
    fireEvent.change(screen.getByRole("textbox", { name: "שם מעסיק" }), { target: { value: "טיוטה" } });
    fireEvent.change(filters, { target: { value: "all" } });
    expect(screen.getByRole("alert")).toHaveTextContent("יש לשמור או לבטל");
    expect(filters).toHaveValue("0");
    expect(screen.getByRole("textbox", { name: "שם מעסיק" })).toHaveValue("טיוטה");
    expect(updateEmploymentRecord).not.toHaveBeenCalled();
  });

  it("marks populated and empty supplementary categories without writing facts", async () => {
    vi.mocked(getEmploymentRecords).mockResolvedValue([{
      employment_record_id: "e1", client_id: 1, employer_name: "מעסיק",
      work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null,
    }]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (1)" });
    expect(screen.getByRole("heading", { name: "רשומות תעסוקה (1)" }).closest("section")).toHaveClass("has-records");
    expect(screen.getByRole("heading", { name: "מענקים (0)" }).closest("section")).toHaveClass("is-empty");
    expect(updateEmploymentRecord).not.toHaveBeenCalled();
    expect(updateGrant).not.toHaveBeenCalled();
  });

  it("creates a new employment record through the existing POST API and refetches", async () => {
    const created = { employment_record_id: "new-e", client_id: 1, employer_name: "מעסיק חדש",
      work_start_date: "2020-01-01", work_end_date: null, is_current: true, notes: null };
    vi.mocked(createEmploymentRecord).mockResolvedValue(created);
    vi.mocked(getEmploymentRecords).mockResolvedValueOnce([]).mockResolvedValueOnce([created]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (0)" });
    fireEvent.click(screen.getByRole("button", { name: "הוסף רשומת תעסוקה" }));
    fireEvent.change(screen.getByRole("textbox", { name: "שם מעסיק" }), { target: { value: "מעסיק חדש" } });
    fireEvent.change(screen.getByLabelText("תאריך תחילה"), { target: { value: "01/01/2020" } });
    fireEvent.click(screen.getByRole("button", { name: "שמור רשומת תעסוקה חדשה" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (1)" });
    expect(createEmploymentRecord).toHaveBeenCalledWith(1, {
      employer_name: "מעסיק חדש", work_start_date: "2020-01-01",
      work_end_date: null, is_current: true, notes: null,
    });
    expect(updateEmploymentRecord).not.toHaveBeenCalled();
  });

  it("keeps the grant add path visible in an empty grant category and starts its required employment period", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    const categories = await screen.findByRole("combobox", { name: "קטגוריית נתונים משלימים" });
    fireEvent.change(categories, { target: { value: "1" } });
    fireEvent.click(screen.getByRole("button", { name: "הוסף מענק דרך תקופת העסקה" }));
    expect(categories).toHaveValue("0");
    expect(screen.getByRole("heading", { name: "הוספת רשומת תעסוקה" })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "מועסק כיום" })).not.toBeChecked();
  });

  it("creates a historical employment period and its recorded exempt grant in one request", async () => {
    const created = { employment_record_id: "historical-1", client_id: 1,
      employer_name: "מעסיק היסטורי", work_start_date: "2000-01-01",
      work_end_date: "2020-01-01", is_current: false, notes: null };
    const grant = { grant_id: "one-grant", client_id: 1, employment_record_id: "historical-1",
      employer_name: "מעסיק היסטורי", employer_withholding_file_number: "12345",
      employment_start_date: "2000-01-01", employment_end_date: "2020-01-01",
      grant_receipt_date: "2020-02-01", exempt_grant_amount: "1200" };
    vi.mocked(createHistoricalEmploymentSettlement).mockResolvedValue({
      employment_record_id: "historical-1", client_id: 1, exempt_grant_status: "recorded", grant_id: "one-grant",
    });
    vi.mocked(getEmploymentRecords).mockResolvedValueOnce([]).mockResolvedValueOnce([created]);
    vi.mocked(getGrants).mockResolvedValueOnce([]).mockResolvedValueOnce([grant]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (0)" });
    fireEvent.click(screen.getByRole("button", { name: "הוסף רשומת תעסוקה" }));
    fireEvent.change(screen.getByRole("textbox", { name: "שם מעסיק" }), { target: { value: "מעסיק היסטורי" } });
    fireEvent.change(screen.getByLabelText("תאריך תחילה"), { target: { value: "01/01/2000" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "מועסק כיום" }));
    fireEvent.change(screen.getByLabelText("תאריך סיום"), { target: { value: "01/01/2020" } });
    fireEvent.change(screen.getByLabelText("מצב מענק הפיצויים הפטור"), { target: { value: "recorded" } });
    fireEvent.change(screen.getByRole("textbox", { name: "מספר תיק ניכויים" }), { target: { value: "12345" } });
    fireEvent.change(screen.getByLabelText("מועד קבלת מענק"), { target: { value: "01/02/2020" } });
    fireEvent.change(screen.getByRole("textbox", { name: "מענק פיצויים פטור מדווח" }), { target: { value: "1200" } });
    fireEvent.click(screen.getByRole("button", { name: "שמור רשומת תעסוקה חדשה" }));
    await waitFor(() => expect(createHistoricalEmploymentSettlement).toHaveBeenCalledWith(1, {
      employment: { employer_name: "מעסיק היסטורי", work_start_date: "2000-01-01",
        work_end_date: "2020-01-01", is_current: false, notes: null },
      exempt_grant_status: "recorded", employer_withholding_file_number: "12345",
      grant_receipt_date: "2020-02-01", exempt_grant_amount: "1200",
    }));
    expect(createEmploymentRecord).not.toHaveBeenCalled();
  });

  it("creates a grant within its historical employment period atomically", async () => {
    const period = { employment_record_id: "e1", client_id: 1, employer_name: "מעסיק קודם",
      work_start_date: "2000-01-01", work_end_date: "2020-01-01", is_current: false, notes: null };
    const created = { grant_id: "new-grant", client_id: 1, employment_record_id: "e1",
      employer_name: "מעסיק קודם", employer_withholding_file_number: "123456789",
      employment_start_date: "2000-01-01", employment_end_date: "2020-01-01",
      grant_receipt_date: "2020-02-01", exempt_grant_amount: "1200.00" };
    vi.mocked(getEmploymentRecords).mockResolvedValue([period]);
    vi.mocked(createGrantForEmployment).mockResolvedValue(created);
    vi.mocked(getGrants).mockResolvedValueOnce([]).mockResolvedValueOnce([created]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    await screen.findByRole("heading", { name: "רשומות תעסוקה (1)" });
    fireEvent.click(screen.getByRole("button", { name: "הוסף מענק לתקופת העסקה" }));
    fireEvent.change(screen.getByRole("textbox", { name: "מספר תיק ניכויים" }), { target: { value: "123456789" } });
    fireEvent.change(screen.getByLabelText("מועד קבלת מענק"), { target: { value: "01/02/2020" } });
    fireEvent.change(screen.getByRole("textbox", { name: "סכום מענק פטור מדווח" }), { target: { value: "1200.00" } });
    fireEvent.click(screen.getByRole("button", { name: "שמור מענק חדש" }));
    await screen.findByText(/מענק משויך: מעסיק קודם/);
    expect(createGrantForEmployment).toHaveBeenCalledWith(1, "e1", {
      employer_name: "מעסיק קודם", employer_withholding_file_number: "123456789",
      employment_start_date: "2000-01-01", employment_end_date: "2020-01-01",
      grant_receipt_date: "2020-02-01", exempt_grant_amount: "1200.00",
    });
    expect(updateGrant).not.toHaveBeenCalled();
  });

  it("links a grant to its ended employment period only after explicit confirmation", async () => {
    const period = { employment_record_id: "e1", client_id: 1, employer_name: "מעסיק קודם",
      work_start_date: "2010-01-01", work_end_date: "2020-01-01", is_current: false, notes: null };
    const grant = { grant_id: "g1", client_id: 1, employment_record_id: null, employer_name: "מעסיק קודם",
      employer_withholding_file_number: "123", employment_start_date: "2010-01-01",
      employment_end_date: "2020-01-01", grant_receipt_date: "2020-01-15", exempt_grant_amount: "1000" };
    vi.mocked(getEmploymentRecords).mockResolvedValue([period]);
    vi.mocked(getGrants).mockResolvedValueOnce([grant]).mockResolvedValueOnce([{ ...grant, employment_record_id: "e1" }]);
    vi.mocked(linkGrantToEmployment).mockResolvedValue({ ...grant, employment_record_id: "e1" });
    const confirmation = vi.spyOn(window, "confirm").mockReturnValue(true);
    try {
      open();
      await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
      fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
      await screen.findByRole("heading", { name: "רשומות תעסוקה (1)" });
      fireEvent.click(screen.getByRole("button", { name: /שייך מענק לא מקושר/ }));
      await waitFor(() => expect(linkGrantToEmployment).toHaveBeenCalledWith(1, "g1", "e1"));
      await screen.findByText(/מענק משויך: מעסיק קודם/);
      expect(confirmation).toHaveBeenCalledOnce();
    } finally {
      confirmation.mockRestore();
    }
  });

  it("fails closed when supplementary API returns another client's record", async () => {
    vi.mocked(getEmploymentRecords).mockResolvedValue([{
      employment_record_id: "e2", client_id: 2, employer_name: "לא שייך",
      work_start_date: "2000-01-01", work_end_date: null, is_current: true, notes: null,
    }]);
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("אינם תואמים");
    expect(screen.queryByRole("heading", { name: /רשומות תעסוקה/ })).toBeNull();
  });

  it("shows M12 in step 5 only, without opening the legacy screen", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    expect(screen.queryByRole("region", { name: "M12 טיוטת תכנון פרישה" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "5. תוצאות והשוואה" }));
    expect(screen.getByRole("region", { name: "M12 טיוטת תכנון פרישה" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "הפק טיוטת תכנון פרישה" })).toBeInTheDocument();
    expect(screen.getByText("תיק פעיל למסמך: 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "4. תכנון תרחישים" }));
    expect(screen.queryByRole("region", { name: "M12 טיוטת תכנון פרישה" })).toBeNull();
  });

  it("remounts M12 under the new client identity after navigating between clients", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "5. תוצאות והשוואה" }));
    expect(screen.getByText("תיק פעיל למסמך: 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "עבור ללקוח ב" }));
    await screen.findByText("קרן פנסיה ב");
    expect(screen.queryByText("תיק פעיל למסמך: 1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "5. תוצאות והשוואה" }));
    expect(screen.getByText("תיק פעיל למסמך: 2")).toBeInTheDocument();
    expect(screen.queryByText("תיק פעיל למסמך: 1")).toBeNull();
  });

  it("exposes both existing editors only in step 3 of the main workspace", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    expect(screen.queryByRole("region", { name: "ניהול מידע חסר לייעוץ" })).toBeNull();
    expect(screen.queryByRole("region", { name: "ניהול הנחות מתכנן" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    expect(screen.getByText("מידע חסר בתיק 1")).toBeInTheDocument();
    expect(screen.getByText("הנחות מתכנן בתיק 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "4. תכנון תרחישים" }));
    expect(screen.queryByRole("region", { name: "ניהול מידע חסר לייעוץ" })).toBeNull();
    expect(screen.queryByRole("region", { name: "ניהול הנחות מתכנן" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "5. תוצאות והשוואה" }));
    expect(screen.getByRole("region", { name: "M12 טיוטת תכנון פרישה" })).toBeInTheDocument();
  });

  it("remounts both step 3 editors for each selected client and never retains the prior client", async () => {
    open();
    await screen.findByRole("region", { name: "טבלת רכיבים נגללת" });
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    expect(screen.getByText("מידע חסר בתיק 1")).toBeInTheDocument();
    expect(screen.getByText("הנחות מתכנן בתיק 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "עבור ללקוח ב" }));
    await screen.findByText("קרן פנסיה ב");
    expect(screen.queryByText("מידע חסר בתיק 1")).toBeNull();
    expect(screen.queryByText("הנחות מתכנן בתיק 1")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "3. נתונים משלימים" }));
    expect(screen.getByText("מידע חסר בתיק 2")).toBeInTheDocument();
    expect(screen.getByText("הנחות מתכנן בתיק 2")).toBeInTheDocument();
    expect(screen.queryByText("מידע חסר בתיק 1")).toBeNull();
    expect(screen.queryByText("הנחות מתכנן בתיק 1")).toBeNull();
  });

});
