import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { HebrewMonthInput } from "./HebrewMonthInput";

describe("HebrewMonthInput", () => {
  it("shows and emits a month without inventing a day", () => {
    const onChange = vi.fn();
    render(<HebrewMonthInput ariaLabel="חודש" value="2030-01" onChange={onChange} />);
    const input = screen.getByLabelText("חודש");
    expect(input).toHaveValue("01/2030");
    fireEvent.change(input, { target: { value: "02/2030" } });
    expect(onChange).toHaveBeenLastCalledWith("2030-02");
  });

  it("rejects an impossible month", () => {
    render(<HebrewMonthInput ariaLabel="חודש" value="" onChange={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("חודש"), { target: { value: "13/2030" } });
    expect(screen.getByRole("alert")).toHaveTextContent("חודש לא תקין");
  });
});
