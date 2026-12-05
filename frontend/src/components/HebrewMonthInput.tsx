import { useEffect, useState } from "react";
import { formatIsoMonth, parseHebrewMonth } from "../utils/dateFormat";

type Props = {
  value: string;
  onChange: (isoMonth: string) => void;
  disabled?: boolean;
  required?: boolean;
  ariaLabel?: string;
};

export function HebrewMonthInput({ value, onChange, disabled, required, ariaLabel }: Props) {
  const [display, setDisplay] = useState(() => formatIsoMonth(value));
  const [invalid, setInvalid] = useState(false);
  useEffect(() => { setDisplay(formatIsoMonth(value)); setInvalid(false); }, [value]);
  return <span>
    <input value={display} inputMode="numeric" dir="ltr" placeholder="MM/YYYY"
      aria-label={ariaLabel} aria-invalid={invalid} disabled={disabled} required={required}
      onChange={event => {
        const next = event.target.value;
        setDisplay(next);
        if (!next.trim()) {
          event.currentTarget.setCustomValidity("");
          setInvalid(false);
          onChange("");
          return;
        }
        const iso = parseHebrewMonth(next);
        const message = iso === null ? "חודש לא תקין. יש להזין בתבנית MM/YYYY." : "";
        event.currentTarget.setCustomValidity(message);
        setInvalid(iso === null);
        if (iso !== null) onChange(iso);
      }} />
    {invalid ? <span role="alert">חודש לא תקין. יש להזין בתבנית MM/YYYY.</span> : null}
  </span>;
}
