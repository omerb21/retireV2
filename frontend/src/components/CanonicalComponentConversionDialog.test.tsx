import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { CanonicalComponentConversionDialog } from "./CanonicalComponentConversionDialog";
import * as api from "../api/canonicalConversionsApi";
vi.mock("../api/canonicalConversionsApi", async original => ({ ...await original<typeof api>(), previewConversion: vi.fn(), executeConversion: vi.fn() }));
const component = { component_id: "c", component_code: "תגמולי_עובד_אחרי_2000", balance: "100.00", allowed_destinations: { pension: "taxable" } };
const preview: api.ConversionPreview = { groups: [{ amount: "40.00", tax_treatment: "taxable", allocations: [{ component_id: "c", component_code: component.component_code, amount: "40.00", before: "100.00", after: "60.00" }], coefficient: { annuity_factor: "200.00", source: "default", fallback_used: true, notes: "", catalog_version: "v1", warnings: ["ANNUITY_COEFFICIENT_DEFAULT_200"] }, monthly_display_amount: "0.20" }], skipped: [] };
const validated: api.ConversionPreview = { ...preview, groups: preview.groups.map(group => ({
  ...group, coefficient: { ...group.coefficient!, annuity_factor: "209.35",
    source: "policy_generation_coefficient", fallback_used: false, warnings: [] },
  monthly_display_amount: "0.19",
})) };
beforeEach(() => { vi.resetAllMocks(); vi.mocked(api.previewConversion).mockResolvedValue(preview); vi.mocked(api.executeConversion).mockResolvedValue({ product_version: 3 }); });
function dates() {
  fireEvent.change(screen.getByLabelText("תאריך המרה"), { target: { value: "12/09/2026" } });
  fireEvent.change(screen.getByLabelText("תאריך תחילת קצבה"), { target: { value: "01/01/2030" } });
}
it("uses only server destinations, saves a matched coefficient with the same preview request and refreshes", async () => {
  vi.mocked(api.previewConversion).mockResolvedValue(validated);
  const done = vi.fn(async () => {});
  render(<CanonicalComponentConversionDialog clientId={1} productId="p" version={2} component={component} onDone={done} onClose={vi.fn()} />);
  expect(screen.queryByRole("option", { name: "הון" })).toBeNull();
  fireEvent.click(screen.getByLabelText("כל היתרה"));
  fireEvent.change(screen.getByLabelText("סכום חלקי"), { target: { value: "40.00" } });
  dates(); fireEvent.click(screen.getByText("תצוגה מקדימה"));
  expect(await screen.findByText("209.35")).toBeVisible();
  expect(screen.getByText(/חייב במס/)).toBeVisible();
  const req = vi.mocked(api.previewConversion).mock.calls[0][1];
  expect(req.selections).toEqual([{ component_id: "c", component_code: component.component_code, amount: "40.00" }]);
  expect(req.effective_date).toBe("2026-09-12");
  expect(req).not.toHaveProperty("tax_treatment");
  fireEvent.click(screen.getByText("אישור המרה"));
  await waitFor(() => expect(done).toHaveBeenCalledOnce());
  expect(api.executeConversion).toHaveBeenCalledWith(1, req);
});
it("whole product sends no totals, displays skipped components, and invalidates preview when destination changes", async () => {
  vi.mocked(api.previewConversion).mockResolvedValue({ ...preview, skipped: [{ component_code: "פיצויים_מעסיק_נוכחי", reason: "INVALID_COMPONENT_DESTINATION" }] });
  render(<CanonicalComponentConversionDialog clientId={1} productId="p" version={2} onDone={vi.fn()} onClose={vi.fn()} />);
  expect(screen.queryByLabelText("סכום חלקי")).toBeNull(); dates();
  fireEvent.click(screen.getByText("תצוגה מקדימה"));
  expect(await screen.findByText(/פיצויים מעסיק נוכחי — היעד אינו מותר/)).toBeVisible();
  expect(vi.mocked(api.previewConversion).mock.calls[0][1]).toMatchObject({ whole_product: true, selections: [] });
  fireEvent.change(screen.getByLabelText("יעד"), { target: { value: "capital" } });
  expect(screen.queryByText("אישור המרה")).toBeNull();
});

it("shows default 200 for estimation only and cannot execute", async () => {
  render(<CanonicalComponentConversionDialog clientId={1} productId="p" version={2} onDone={vi.fn()} onClose={vi.fn()} />);
  dates(); fireEvent.click(screen.getByText("תצוגה מקדימה"));
  expect(await screen.findByRole("status")).toHaveTextContent("לא ניתן לשמור");
  expect(screen.getByText("200.00")).toBeVisible();
  expect(screen.getByText("0.20")).toBeVisible();
  const save = screen.getByRole("button", { name: "אישור המרה" });
  expect(save).toBeDisabled();
  fireEvent.click(save);
  expect(api.executeConversion).not.toHaveBeenCalled();
});
it("blocks the whole conversion if any pension group has a fallback", async () => {
  vi.mocked(api.previewConversion).mockResolvedValue({
    ...preview, groups: [validated.groups[0], { ...preview.groups[0], tax_treatment: "exempt" }],
  });
  render(<CanonicalComponentConversionDialog clientId={1} productId="p" version={2} onDone={vi.fn()} onClose={vi.fn()} />);
  dates(); fireEvent.click(screen.getByText("תצוגה מקדימה"));
  await screen.findByRole("status");
  expect(screen.getByRole("button", { name: "אישור המרה" })).toBeDisabled();
});
it("dropping the old preview on a retry prevents reusing its approval", async () => {
  vi.mocked(api.previewConversion).mockResolvedValueOnce(validated).mockRejectedValueOnce(new Error("לא ניתן לחשב כעת"));
  render(<CanonicalComponentConversionDialog clientId={1} productId="p" version={2} onDone={vi.fn()} onClose={vi.fn()} />);
  dates(); fireEvent.click(screen.getByText("תצוגה מקדימה"));
  expect(await screen.findByRole("button", { name: "אישור המרה" })).toBeEnabled();
  fireEvent.click(screen.getByText("תצוגה מקדימה"));
  expect(await screen.findByRole("alert")).toHaveTextContent("לא ניתן לחשב כעת");
  expect(screen.queryByRole("button", { name: "אישור המרה" })).toBeNull();
  expect(api.executeConversion).not.toHaveBeenCalled();
});
