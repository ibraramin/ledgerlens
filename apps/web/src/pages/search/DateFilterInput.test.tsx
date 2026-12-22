import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import {
  DATE_FILTER_ERROR,
  DATE_FILTER_HINT,
  DateFilterInput,
  isValidIsoDate,
} from "./DateFilterInput";
import { Field } from "../../components/ui";

describe("isValidIsoDate", () => {
  it("accepts real ISO calendar dates only", () => {
    expect(isValidIsoDate("2026-01-31")).toBe(true);
    expect(isValidIsoDate("2024-02-29")).toBe(true);
    expect(isValidIsoDate("2026-02-29")).toBe(false);
    expect(isValidIsoDate("2026-13-01")).toBe(false);
    expect(isValidIsoDate("2026-04-31")).toBe(false);
    expect(isValidIsoDate("2026-1-31")).toBe(false);
    expect(isValidIsoDate("31/01/2026")).toBe(false);
    expect(isValidIsoDate("")).toBe(false);
    expect(isValidIsoDate(null)).toBe(false);
  });
});

function Harness({ initial = "", onCommit }: { initial?: string; onCommit?: (v: string) => void }) {
  const [value, setValue] = useState(initial);
  return (
    <Field label="Invoice date from" hint={DATE_FILTER_HINT}>
      {(controlProps) => (
        <DateFilterInput
          {...controlProps}
          data-testid="date-filter"
          value={value}
          onCommit={(next) => {
            setValue(next);
            onCommit?.(next);
          }}
        />
      )}
    </Field>
  );
}

describe("DateFilterInput", () => {
  it("uses a text input with YYYY-MM-DD placeholder, hint and numeric keypad", () => {
    render(<Harness />);
    const input = screen.getByTestId("date-filter");
    expect(input).toHaveAttribute("type", "text");
    expect(input).toHaveAttribute("inputmode", "numeric");
    expect(input).toHaveAttribute("placeholder", "YYYY-MM-DD");
    expect(screen.getByText(DATE_FILTER_HINT)).toBeInTheDocument();
    expect(input).toHaveAccessibleName("Invoice date from");
  });

  it("keeps invalid drafts local, shows an inline error and never commits them", () => {
    const onCommit = vi.fn();
    render(<Harness onCommit={onCommit} />);
    const input = screen.getByTestId("date-filter");
    fireEvent.change(input, { target: { value: "2026-02-30" } });
    expect(input).toHaveValue("2026-02-30");
    expect(input).toHaveAttribute("aria-invalid", "true");
    const error = screen.getByText(DATE_FILTER_ERROR);
    expect(error).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-describedby", expect.stringContaining(error.id));
    expect(onCommit).not.toHaveBeenCalled();
  });

  it("commits complete valid dates and empty values, and clears the error", () => {
    const onCommit = vi.fn();
    render(<Harness onCommit={onCommit} />);
    const input = screen.getByTestId("date-filter");
    fireEvent.change(input, { target: { value: "2026-01-31" } });
    expect(onCommit).toHaveBeenLastCalledWith("2026-01-31");
    expect(screen.queryByText(DATE_FILTER_ERROR)).not.toBeInTheDocument();
    expect(input).not.toHaveAttribute("aria-invalid");
    fireEvent.change(input, { target: { value: "" } });
    expect(onCommit).toHaveBeenLastCalledWith("");
  });

  it("syncs the local draft when the external value changes", () => {
    const { rerender } = render(
      <Field label="Invoice date from" hint={DATE_FILTER_HINT}>
        {(props) => <DateFilterInput {...props} data-testid="date-filter" value="2026-01-31" onCommit={() => {}} />}
      </Field>,
    );
    const input = screen.getByTestId("date-filter");
    expect(input).toHaveValue("2026-01-31");
    rerender(
      <Field label="Invoice date from" hint={DATE_FILTER_HINT}>
        {(props) => <DateFilterInput {...props} data-testid="date-filter" value="2026-02-28" onCommit={() => {}} />}
      </Field>,
    );
    expect(input).toHaveValue("2026-02-28");
  });
});
