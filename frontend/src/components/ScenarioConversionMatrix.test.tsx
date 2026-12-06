import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { PensionProduct } from "../api/pensionProductsApi";
import type { ScenarioDraft } from "../api/scenarioDraftsApi";
import { PORTFOLIO_COMPONENT_COLUMNS } from "./portfolioComponentColumns";
import { ScenarioConversionMatrix } from "./ScenarioConversionMatrix";

const first = PORTFOLIO_COMPONENT_COLUMNS[0][0];
const second = PORTFOLIO_COMPONENT_COLUMNS[6][0];

const product = (id: string, name: string, balances: Record<string, string>): PensionProduct => ({
  product_id: id, product_name: name, product_type: "קרן פנסיה",
  client_id: 1, source_kind: "manual", version: 1,
  provider_name: "גוף בדיקה", provider_identifier: null, account_reference: "99",
  start_date: "2010-01-01", statement_date: "2026-10-31", historical_employers: [],
  reported_product_total: "300.00", reported_rewards_total: "200.00",
  reported_severance_total: "100.00", components: balances, updated_at: "",
  reconciliation: { product_discrepancy: "0.00" },
  conversion_components: Object.entries(balances).map(([code, balance]) => ({
    component_id: `${id}:${code}`, component_code: code, balance, allowed_destinations: { pension: "taxable", capital: "exempt" },
  })),
});
const scenario: ScenarioDraft = {
  scenario_id: "s1", client_id: 1, version: 2, name: "תרחיש בדיקה",
  status: "draft", created_by: "test", updated_by: "test",
  financial_validation: "not_evaluated", decisions: [],
};
afterEach(cleanup);

it("reports unsaved amounts and dates until save or cancel, including a failed save", async () => {
  const onDirtyChange = vi.fn();
  const onApply = vi.fn().mockResolvedValue(false);
  const p = product("p1", "Program A", { [second]: "200.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario} disabled={false}
    busy={false} onApply={onApply} onDirtyChange={onDirtyChange} />);
  expect(screen.queryByRole("dialog", { name: "תכנון הקצאת כספים" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${PORTFOLIO_COMPONENT_COLUMNS[6][1]} בתוכנית Program A` }));
  expect(screen.getByRole("dialog", { name: "תכנון הקצאת כספים" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("סכום להמרה"), { target: { value: "42.50" } });
  fireEvent.change(screen.getByLabelText("תאריך ביצוע מתוכנן"), { target: { value: "03/02/2029" } });
  expect(onDirtyChange).toHaveBeenLastCalledWith(true);
  fireEvent.click(screen.getByRole("button", { name: "שמור המרה בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledOnce());
  expect(screen.getByLabelText("סכום להמרה")).toHaveProperty("value", "42.50");
  expect(onDirtyChange).toHaveBeenLastCalledWith(true);
  fireEvent.click(screen.getByRole("button", { name: "בטל בחירה" }));
  expect(onDirtyChange).toHaveBeenLastCalledWith(false);
});

it("shows the complete portfolio grid with one button per component and effective date", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const p = product("p1", "Program A", { [second]: "200.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario}
    disabled={false} busy={false} onApply={onApply} />);
  expect(screen.getByRole("region", { name: "טבלת יתרות לתכנון המרות" })).toBeTruthy();
  expect(screen.getAllByRole("columnheader")).toHaveLength(15);
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${PORTFOLIO_COMPONENT_COLUMNS[6][1]} בתוכנית Program A` }));
  fireEvent.change(screen.getByLabelText("סכום להמרה"), { target: { value: "75.50" } });
  fireEvent.change(screen.getByLabelText("תאריך ביצוע מתוכנן"), { target: { value: "01/05/2028" } });
  fireEvent.click(screen.getByRole("button", { name: "שמור המרה בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledOnce());
  expect(onApply).toHaveBeenCalledWith([expect.objectContaining({
    amount: "75.50", effective_date: "2028-05-01", action: "pension",
    source_product_id: "p1", component_code: second,
  })]);
  expect(p.components[second]).toBe("200.00");
});

it("saves a split with separate exact amounts and dates and leaves the residual unallocated", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const p = product("p1", "Program A", { [second]: "200.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario}
    disabled={false} busy={false} onApply={onApply} />);
  fireEvent.click(screen.getByRole("button", {
    name: `בחר יתרת ${PORTFOLIO_COMPONENT_COLUMNS[6][1]} בתוכנית Program A`,
  }));
  fireEvent.change(screen.getByLabelText("יעד ההמרה"), { target: { value: "split" } });
  fireEvent.change(screen.getByLabelText("סכום לקצבה (₪)"), { target: { value: "75.50" } });
  fireEvent.change(screen.getByLabelText("מועד תחילת קצבה מתוכנן"), { target: { value: "01/05/2028" } });
  fireEvent.change(screen.getByLabelText("סכום לנכס הוני (₪)"), { target: { value: "44.25" } });
  fireEvent.change(screen.getByLabelText("מועד הקצאה לנכס הוני"), { target: { value: "15/06/2029" } });
  fireEvent.click(screen.getByRole("button", { name: "שמור פיצול בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledOnce());
  expect(onApply).toHaveBeenCalledWith([
    expect.objectContaining({ amount: "75.50", action: "pension", effective_date: "2028-05-01" }),
    expect.objectContaining({ amount: "44.25", action: "capital_asset", effective_date: "2029-06-15" }),
  ]);
  expect(p.components[second]).toBe("200.00");
});

it("can split one balance across pension, capital allocation and planned capitalization", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const p = product("p1", "Program A", { [second]: "200.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario} disabled={false}
    busy={false} onApply={onApply} />);
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${PORTFOLIO_COMPONENT_COLUMNS[6][1]} בתוכנית Program A` }));
  fireEvent.change(screen.getByLabelText("יעד ההמרה"), { target: { value: "split" } });
  fireEvent.change(screen.getByLabelText("סכום לקצבה (₪)"), { target: { value: "75.00" } });
  fireEvent.change(screen.getByLabelText("מועד תחילת קצבה מתוכנן"), { target: { value: "01/05/2028" } });
  fireEvent.change(screen.getByLabelText("סכום לנכס הוני (₪)"), { target: { value: "25.00" } });
  fireEvent.change(screen.getByLabelText("מועד הקצאה לנכס הוני"), { target: { value: "15/06/2029" } });
  fireEvent.change(screen.getByLabelText("סכום להיוון מתוכנן (₪)"), { target: { value: "20.00" } });
  fireEvent.change(screen.getByLabelText("מועד היוון מתוכנן"), { target: { value: "20/06/2029" } });
  fireEvent.click(screen.getByRole("button", { name: "שמור פיצול בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledOnce());
  expect(onApply.mock.calls[0][0].map((row: { action: string; amount: string }) => [row.action, row.amount])).toEqual([
    ["pension", "75.00"], ["capital_asset", "25.00"], ["capitalization_planned", "20.00"],
  ]);
});

it("blocks an overallocated split before invoking the draft writer", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const p = product("p1", "Program A", { [second]: "100.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario}
    disabled={false} busy={false} onApply={onApply} />);
  fireEvent.click(screen.getByRole("button", {
    name: `בחר יתרת ${PORTFOLIO_COMPONENT_COLUMNS[6][1]} בתוכנית Program A`,
  }));
  fireEvent.change(screen.getByLabelText("יעד ההמרה"), { target: { value: "split" } });
  fireEvent.change(screen.getByLabelText("סכום לקצבה (₪)"), { target: { value: "60.00" } });
  fireEvent.change(screen.getByLabelText("מועד תחילת קצבה מתוכנן"), { target: { value: "01/05/2028" } });
  fireEvent.change(screen.getByLabelText("סכום לנכס הוני (₪)"), { target: { value: "40.01" } });
  fireEvent.change(screen.getByLabelText("מועד הקצאה לנכס הוני"), { target: { value: "15/06/2029" } });
  fireEvent.click(screen.getByRole("button", { name: "שמור פיצול בחלופה" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("חורגים מהיתרה");
  expect(onApply).not.toHaveBeenCalled();
});

it("saves an entire program with multiple components in one atomic draft call", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const p = product("p1", "Program A", { [first]: "100.00", [second]: "200.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario}
    disabled={false} busy={false} onApply={onApply} />);
  fireEvent.click(screen.getByRole("button", { name: "המר תוכנית Program A" }));
  fireEvent.change(screen.getByLabelText("יעד ההמרה"), { target: { value: "capital_asset" } });
  fireEvent.change(screen.getByLabelText("ברירת מחדל לתאריך ביצוע"), { target: { value: "01/01/2029" } });
  fireEvent.click(screen.getByRole("button", { name: "שמור 2 המרות בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledOnce());
  expect(onApply.mock.calls[0][0]).toEqual([
    expect.objectContaining({ amount: "100.00", action: "capital_asset", effective_date: "2029-01-01" }),
    expect.objectContaining({ amount: "200.00", action: "capital_asset", effective_date: "2029-01-01" }),
  ]);
});

it("allows cross-program multiple-cell planning without a whole-column button", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  render(<ScenarioConversionMatrix products={[
    product("p1", "Program A", { [second]: "180.00" }),
    product("p2", "Program B", { [second]: "90.00" }),
  ]} scenario={scenario} disabled={false} busy={false} onApply={onApply} />);
  expect(screen.queryByRole("button", { name: `המר טור ${PORTFOLIO_COMPONENT_COLUMNS[6][1]}` })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "בחר רכיבים מרובים" }));
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${PORTFOLIO_COMPONENT_COLUMNS[6][1]} בתוכנית Program A` }));
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${PORTFOLIO_COMPONENT_COLUMNS[6][1]} בתוכנית Program B` }));
  expect(screen.queryByRole("dialog", { name: "תכנון הקצאת כספים" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "פתח תכנון לרכיבים שנבחרו (2)" }));
  expect(screen.getByRole("dialog", { name: "תכנון הקצאת כספים" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("ברירת מחדל לתאריך ביצוע"), { target: { value: "02/04/2030" } });
  fireEvent.click(screen.getByRole("button", { name: "שמור 2 המרות בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledOnce());
  expect(onApply.mock.calls[0][0].map((row: { source_product_id: string }) => row.source_product_id))
    .toEqual(["p1", "p2"]);
});

it("exposes and selects the furthest of all eleven RTL columns", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const last = PORTFOLIO_COMPONENT_COLUMNS[PORTFOLIO_COMPONENT_COLUMNS.length - 1];
  const p = product("p1", "Program A", { [last[0]]: "150.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario}
    disabled={false} busy={false} onApply={onApply} />);
  expect(screen.getByRole("region", { name: "טבלת יתרות לתכנון המרות" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "גלול שמאלה" })).toBeTruthy();
  expect(screen.getAllByRole("columnheader")).toHaveLength(15);
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${last[1]} בתוכנית Program A` }));
  fireEvent.change(screen.getByLabelText("סכום להמרה"), { target: { value: "55.00" } });
  fireEvent.change(screen.getByLabelText("תאריך ביצוע מתוכנן"), { target: { value: "18/03/2030" } });
  fireEvent.click(screen.getByRole("button", { name: "שמור המרה בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledWith([
    expect.objectContaining({ component_code: last[0], amount: "55.00", effective_date: "2030-03-18" }),
  ]));
});

it("blocks whole-program conversion if any positive component has no valid source ID", () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const p = product("p1", "Program A", { [first]: "100.00", [second]: "200.00" });
  p.conversion_components = p.conversion_components!.filter(c => c.component_code !== second);
  render(<ScenarioConversionMatrix products={[p]} scenario={scenario}
    disabled={false} busy={false} onApply={onApply} />);
  fireEvent.click(screen.getByRole("button", { name: "המר תוכנית Program A" }));
  expect(screen.getByRole("alert").textContent).toContain("חסרה מיפוי");
  expect(onApply).not.toHaveBeenCalled();
});

it("never enables a conversion action for archived drafts", () => {
  const p = product("p1", "Program A", { [first]: "100.00" });
  render(<ScenarioConversionMatrix products={[p]} scenario={{ ...scenario, status: "archived" }}
    disabled busy={false} onApply={vi.fn()} />);
  expect((screen.getByRole("button", { name: "המר תוכנית Program A" }) as HTMLButtonElement).disabled).toBe(true);
});

it("lets every component in a whole-column conversion use a different amount and date", async () => {
  const onApply = vi.fn().mockResolvedValue(true);
  const label = PORTFOLIO_COMPONENT_COLUMNS[6][1];
  render(<ScenarioConversionMatrix products={[
    product("p1", "Program A", { [second]: "180.00" }),
    product("p2", "Program B", { [second]: "90.00" }),
  ]} scenario={scenario} disabled={false} busy={false} onApply={onApply} />);
  fireEvent.click(screen.getByRole("button", { name: "בחר רכיבים מרובים" }));
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${label} בתוכנית Program A` }));
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${label} בתוכנית Program B` }));
  expect(screen.queryByRole("dialog", { name: "תכנון הקצאת כספים" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "פתח תכנון לרכיבים שנבחרו (2)" }));
  expect(screen.getByRole("dialog", { name: "תכנון הקצאת כספים" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("ברירת מחדל לתאריך ביצוע"), {
    target: { value: "01/01/2030" },
  });
  fireEvent.change(screen.getByLabelText(`סכום ${label} Program B`), {
    target: { value: "40.50" },
  });
  fireEvent.change(screen.getByLabelText(`תאריך ${label} Program B`), {
    target: { value: "25/08/2031" },
  });
  fireEvent.click(screen.getByRole("button", { name: "שמור 2 המרות בחלופה" }));
  await waitFor(() => expect(onApply).toHaveBeenCalledOnce());
  expect(onApply.mock.calls[0][0]).toEqual([
    expect.objectContaining({ amount: "180.00", effective_date: "2030-01-01" }),
    expect.objectContaining({ amount: "40.50", effective_date: "2031-08-25" }),
  ]);
});

it("disables a destination unless it is available for every selected source", () => {
  const p = product("p1", "Program A", { [second]: "200.00" });
  const q = product("p2", "Program B", { [second]: "100.00" });
  q.conversion_components![0].allowed_destinations = { pension: "taxable" };
  const onApply = vi.fn();
  render(<ScenarioConversionMatrix products={[p, q]} scenario={scenario} disabled={false}
    busy={false} onApply={onApply} />);
  const label = PORTFOLIO_COMPONENT_COLUMNS[6][1];
  fireEvent.click(screen.getByRole("button", { name: "בחר רכיבים מרובים" }));
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${label} בתוכנית Program A` }));
  fireEvent.click(screen.getByRole("button", { name: `בחר יתרת ${label} בתוכנית Program B` }));
  fireEvent.click(screen.getByRole("button", { name: "פתח תכנון לרכיבים שנבחרו (2)" }));
  const capital = screen.getByRole("option", { name: /הקצאה לנכס הוני/ }) as HTMLOptionElement;
  expect(capital.disabled).toBe(true);
  expect((screen.getByRole("option", { name: "לקצבה" }) as HTMLOptionElement).disabled).toBe(false);
  expect((screen.getByRole("option", { name: /פיצול בין פעולות/ }) as HTMLOptionElement).disabled).toBe(true);
  expect(onApply).not.toHaveBeenCalled();
});
