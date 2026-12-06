import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import type { PensionProduct } from "../api/pensionProductsApi";
import type { DraftDecisionInput, ScenarioDraft } from "../api/scenarioDraftsApi";
import { PORTFOLIO_COMPONENT_COLUMNS } from "./portfolioComponentColumns";
import { HebrewDateInput } from "./HebrewDateInput";
import { formatIsoDate } from "../utils/dateFormat";
import { ScenarioSeverancePlanningPanel } from "./ScenarioSeverancePlanningPanel";
import {
  buildPlanDecisions, buildPlanRows, buildSplitPlanDecisions, commonDraftActions,
  planCents, planMoney, selectPlanScope,
  type PlanCell,
} from "./scenarioConversionPlan";

interface Props {
  clientId?: number;
  onSeveranceSaved?: (scenarioId: string) => Promise<void>;
  products: PensionProduct[];
  scenario: ScenarioDraft;
  disabled: boolean;
  busy: boolean;
  initialSource?: { productId: string; componentCode: string } | null;
  onApply: (decisions: DraftDecisionInput[]) => Promise<boolean>;
  onDirtyChange?: (dirty: boolean) => void;
  onEditDecision?: (decision: ScenarioDraft["decisions"][number]) => void;
  onRemoveDecision?: (decisionId: string) => void;
}
const displayAmount = (cents: bigint) => {
  const [integer, fraction] = planMoney(cents).split(".");
  return integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + "." + fraction;
};
const display = (value: string | null | undefined) =>
  value == null ? "לא דווח" : (planCents(value) === null ? "נתון לא תקין" : displayAmount(planCents(value)!));

/** Portfolio-shaped planning only; conversion always remains in the scenario draft. */
export function ScenarioConversionMatrix({
  clientId, onSeveranceSaved, products, scenario, disabled, busy, initialSource, onApply, onDirtyChange,
  onEditDecision, onRemoveDecision,
}: Props) {
  const rows = useMemo(() => buildPlanRows(products, scenario.decisions), [products, scenario.decisions]);
  const ledgerRef = useRef<HTMLDivElement>(null);
  const allocationDialog = useRef<HTMLDialogElement>(null);
  const [allocationOpen, setAllocationOpen] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const [multiSelect, setMultiSelect] = useState(false);
  const [severanceSource, setSeveranceSource] = useState<string | null>(null);
  const [showHistoricalGrants, setShowHistoricalGrants] = useState(false);
  const [scope, setScope] = useState("רכיב בודד");
  const [target, setTarget] = useState<DraftDecisionInput["action"] | "split">("pension");
  const [when, setWhen] = useState("");
  const [partial, setPartial] = useState("");
  const [splitPensionAmount, setSplitPensionAmount] = useState("");
  const [splitPensionDate, setSplitPensionDate] = useState("");
  const [splitCapitalAmount, setSplitCapitalAmount] = useState("");
  const [splitCapitalDate, setSplitCapitalDate] = useState("");
  const [splitCapitalizationAmount, setSplitCapitalizationAmount] = useState("");
  const [splitCapitalizationDate, setSplitCapitalizationDate] = useState("");
  const [rowDates, setRowDates] = useState<Record<string, string>>({});
  const [rowAmounts, setRowAmounts] = useState<Record<string, string>>({});
  const [issue, setIssue] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const pendingInput = chosen.length > 0 || saving || when !== "" || partial !== ""
    || splitPensionAmount !== "" || splitPensionDate !== ""
    || splitCapitalAmount !== "" || splitCapitalDate !== ""
    || splitCapitalizationAmount !== "" || splitCapitalizationDate !== ""
    || target !== "pension" || Object.keys(rowDates).length > 0 || Object.keys(rowAmounts).length > 0;
  useEffect(() => {
    onDirtyChange?.(pendingInput);
    return () => onDirtyChange?.(false);
  }, [pendingInput, onDirtyChange]);
  const all = rows.flatMap(row => row.cells);
  const selectedCells = chosen.map(key => all.find(cell => cell.key === key)).filter(
    (cell): cell is PlanCell => cell !== undefined,
  );
  const allowed = selectedCells.length === chosen.length ? commonDraftActions(selectedCells) : [];
  const splitAllowed = chosen.length === 1 && allowed.length >= 2;
  const targetAllowed = target === "split" ? splitAllowed : allowed.includes(target);
  const allowanceKey = allowed.join(",");
  useEffect(() => {
    if (allowanceKey && !targetAllowed) {
      setTarget(allowanceKey.split(",")[0] as DraftDecisionInput["action"]);
    }
  }, [allowanceKey, targetAllowed]);
  const total = selectedCells.reduce((sum, cell) => sum + (cell.available ?? 0n), 0n);
  const unable = disabled || busy || saving;
  const showAllocation = allocationOpen && chosen.length > 0;
  useEffect(() => {
    const dialog = allocationDialog.current;
    if (!dialog) return;
    if (showAllocation && !dialog.open) {
      if (typeof dialog.showModal === "function") dialog.showModal();
      else dialog.setAttribute("open", "");
    } else if (!showAllocation && dialog.open) {
      if (typeof dialog.close === "function") dialog.close();
      else dialog.removeAttribute("open");
    }
  }, [showAllocation]);

  function cancelAllocation() {
    setAllocationOpen(false);
    setChosen([]); setPartial(""); setWhen(""); setTarget("pension");
    setSplitPensionAmount(""); setSplitPensionDate("");
    setSplitCapitalAmount(""); setSplitCapitalDate("");
    setSplitCapitalizationAmount(""); setSplitCapitalizationDate("");
    setRowDates({}); setRowAmounts({}); setIssue(null);
  }
  const splitParts = [
    [splitPensionAmount, splitPensionDate],
    [splitCapitalAmount, splitCapitalDate],
    [splitCapitalizationAmount, splitCapitalizationDate],
  ] as const;
  const datesReady = target === "split"
    ? chosen.length === 1 && splitParts.filter(([amount]) => amount !== "").length >= 2
      && splitParts.every(([amount, date], index) => amount === "" ||
        (!!date && allowed.includes((["pension", "capital_asset", "capitalization_planned"] as const)[index])))
    : chosen.length === 1 ? !!when : chosen.length > 1
      && chosen.every(key => !!(rowDates[key] ?? when));

  useEffect(() => {
    if (!initialSource) return;
    const cell = all.find(cell => cell.productId === initialSource.productId
      && cell.code === initialSource.componentCode && cell.available !== null && cell.available > 0n);
    if (!cell) return;
    setChosen([cell.key]);
    setAllocationOpen(true);
    setScope("רכיב בודד");
    setPartial(planMoney(cell.available!));
    setRowDates({});
    setRowAmounts({});
  }, [initialSource?.productId, initialSource?.componentCode]);

  function chooseOne(cell: PlanCell) {
    if (unable) return;
    if (cell.blocked || cell.available === null || cell.available <= 0n || !cell.componentId) {
      setIssue(cell.blocked ?? "לא נותרה יתרה פנויה ברכיב הזה.");
      return;
    }
    if (multiSelect) {
      setChosen(previous => previous.includes(cell.key)
        ? previous.filter(key => key !== cell.key) : [...previous, cell.key]);
      setScope("רכיבים נבחרים");
      setPartial("");
    } else {
      setChosen([cell.key]);
      setAllocationOpen(true);
      setScope("רכיב בודד");
      setPartial(planMoney(cell.available));
    }
    setRowDates({});
    setRowAmounts({});
    setIssue(null);
  }

  function chooseScope(nextScope: { productId?: string; code?: string }, label: string) {
    if (unable) return;
    try {
      const keys = selectPlanScope(rows, nextScope);
      if (scenario.decisions.length + keys.length > 500) {
        throw Error("מספר ההחלטות בחלופה יחרוג מהמגבלה. יש לפצל את התכנון.");
      }
      setChosen(keys);
      setAllocationOpen(true);
      setScope(label);
      setPartial("");
      setRowDates({});
      setRowAmounts({});
      setIssue(null);
    } catch (cause) {
      setIssue(cause instanceof Error ? cause.message : "לא ניתן לבחור את ההיקף.");
    }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (unable) return;
    if (!targetAllowed) {
      setIssue("הפעולה אינה זמינה לכל הרכיבים שנבחרו.");
      return;
    }
    try {
      // Each selected source may have its own amount and execution date.
      // A bulk plan remains a single atomic, versioned draft replacement.
      const decisions = target === "split"
        ? buildSplitPlanDecisions(
            rows, chosen[0] ?? "", splitPensionAmount, splitPensionDate,
            splitCapitalAmount, splitCapitalDate, splitCapitalizationAmount, splitCapitalizationDate,
          )
        : chosen.length > 1
          ? chosen.flatMap(key => buildPlanDecisions(
            rows, [key], target, rowDates[key] ?? when, rowAmounts[key] ?? "",
          ))
          : buildPlanDecisions(rows, chosen, target, when, partial);
      if (scenario.decisions.length + decisions.length > 500) {
        throw Error("יותר מדי החלטות בחלופה זו.");
      }
      setIssue(null);
      setSaving(true);
      const saved = await onApply(decisions);
      if (saved) {
        setAllocationOpen(false);
        setChosen([]);
        setPartial("");
        setWhen("");
        setTarget("pension");
        setSplitPensionAmount("");
        setSplitPensionDate("");
        setSplitCapitalAmount("");
        setSplitCapitalDate("");
        setSplitCapitalizationAmount("");
        setSplitCapitalizationDate("");
        setRowDates({});
        setRowAmounts({});
        setScope("רכיב בודד");
      } else {
        setIssue("ההמרה לא נשמרה. יש לבדוק את הודעת השגיאה של החלופה.");
      }
    } catch (cause) {
      setIssue(cause instanceof Error ? cause.message : "לא ניתן לשמור את התכנון.");
    } finally {
      setSaving(false);
    }
  }

  return <section className="scenario-conversion" aria-label="תכנון המרות בטבלת היתרות">
    <div className="scenario-conversion__heading">
      <div>
        <h3>הקצאת יתרות בחלופה</h3>
        <p>לחץ על יתרה חיובית לתכנון רכיב, או על שם התוכנית לתכנון המרה של תוכנית שלמה.</p>
      </div>
      <span>יתרות המקור נשארות ללא שינוי</span>
    </div>
    <div className="scenario-conversion__scroll-tools" role="group" aria-label="ניווט אופקי בטבלת התכנון">
      <button type="button" onClick={() => ledgerRef.current?.scrollBy({ left: -480, behavior: "smooth" })}>גלול שמאלה</button>
      <button type="button" onClick={() => ledgerRef.current?.scrollBy({ left: 480, behavior: "smooth" })}>גלול ימינה</button>
      <button type="button" aria-pressed={multiSelect} onClick={() => {
        setMultiSelect(active => !active); cancelAllocation();
      }}>{multiSelect ? "סיים בחירה מרובה" : "בחר רכיבים מרובים"}</button>
      {multiSelect && <button type="button" disabled={unable || chosen.length === 0}
        onClick={() => { setIssue(null); setAllocationOpen(true); }}>
        פתח תכנון לרכיבים שנבחרו ({chosen.length})
      </button>}
      <span>11 רכיבי חשבון. אפשר גם לנווט באמצעות המקלדת בתוך הטבלה.</span>
    </div>
    <div ref={ledgerRef} className="professional-workspace__ledger scenario-conversion__ledger"
      role="region" tabIndex={0} dir="rtl" aria-label="טבלת יתרות לתכנון המרות">
      <table>
        <thead><tr>
          <th scope="col">תוכנית / פוליסה</th>
          <th scope="col">גוף מנהל</th>
          <th scope="col">יתרה מדווחת</th>
          {PORTFOLIO_COMPONENT_COLUMNS.map(([code, label]) => <th key={code} scope="col"><span>{label}</span></th>)}
          <th scope="col">פער</th>
        </tr></thead>
        <tbody>
          {rows.map(({ product, cells }) => <tr key={product.product_id}>
            <th scope="row">
              <strong>{product.product_name}</strong>
              <small>חשבון {product.account_reference ?? "לא נמסר"}</small>
              <button type="button" disabled={unable}
                aria-label={`המר תוכנית ${product.product_name}`}
                onClick={() => chooseScope({ productId: product.product_id }, `תוכנית: ${product.product_name}`)}>
                המר תוכנית
              </button>
            </th>
            <td>{product.provider_name ?? "לא נמסר"}</td>
            <td><bdi>{display(product.reported_product_total)}</bdi></td>
            {cells.map(cell => <td key={cell.code}>
              {cell.balance === null ? "לא דווח" : cell.balance === 0n ? "0.00"
                : <button type="button"
                  disabled={unable || cell.available === null || cell.available <= 0n}
                  aria-pressed={chosen.includes(cell.key)}
                  aria-label={`בחר יתרת ${cell.label} בתוכנית ${product.product_name}`}
                  title={cell.blocked ?? `פנוי להקצאה: ${displayAmount(cell.available ?? 0n)} ₪`}
                  className={"professional-workspace__cell" + (chosen.includes(cell.key) ? " is-selected" : "")}
                  onClick={() => chooseOne(cell)}>
                  <bdi>{displayAmount(cell.balance)}</bdi>
                  <small>הוקצה: {displayAmount(cell.allocated)} ₪</small>
                  {cell.available !== null && <small>נשאר במוצר (יתרה לא מוקצית): {displayAmount(cell.available)} ₪</small>}
                  {cell.blocked && <small>{cell.blocked}</small>}
                </button>}
              {cell.balance !== null && cell.balance > 0n && PORTFOLIO_COMPONENT_COLUMNS.slice(0, 5).some(([code]) => code === cell.code) && cell.componentId &&
                <button type="button" disabled={unable} onClick={() => setSeveranceSource(cell.componentId)}>
                  תכנן פיצויים
                </button>}
              {scenario.decisions.filter(d => d.source_component_id === cell.componentId).map(decision =>
                <div key={decision.decision_id} className="scenario-conversion__saved">
                  <strong>{decision.action === "pension" ? "קצבה מתוכננת" : decision.action === "capitalization_planned" ? "היוון מתוכנן" : "הקצאה לנכס הוני מתוכננת"}</strong>
                  <span> {planCents(decision.amount) === null ? "נתון סכום לא תקין" : displayAmount(planCents(decision.amount)!)} ₪, {formatIsoDate(decision.effective_date)}</span>
                  {decision.validation_state === "needs_revalidation" && <small>נדרשת בדיקה מחדש</small>}
                  {onEditDecision && <button type="button" disabled={unable} onClick={() => onEditDecision(decision)}>ערוך החלטה</button>}
                  {onRemoveDecision && <button type="button" disabled={unable} onClick={() => onRemoveDecision(decision.decision_id)}>מחק החלטה</button>}
                </div>)}
            </td>)}
            <td><bdi>{display(product.reconciliation?.product_discrepancy)}</bdi></td>
          </tr>)}
          {rows.length === 0 && <tr><td colSpan={PORTFOLIO_COMPONENT_COLUMNS.length + 4}>
            אין תוכניות פנסיוניות בתיק זה.
          </td></tr>}
        </tbody>
      </table>
    </div>
    {severanceSource && clientId !== undefined && onSeveranceSaved && <section aria-label="החלטות פיצויים מתוך טבלת המוצרים">
      <button type="button" onClick={() => setSeveranceSource(null)}>סגור תכנון פיצויים</button>
      <ScenarioSeverancePlanningPanel key={`${clientId}:${scenario.scenario_id}:${severanceSource}`}
        clientId={clientId} scenario={scenario} products={products}
        sourceComponentId={severanceSource} onSaved={onSeveranceSaved} />
    </section>}
    {clientId !== undefined && onSeveranceSaved && <section>
      <button type="button" aria-expanded={showHistoricalGrants}
        onClick={() => setShowHistoricalGrants(open => !open)}>
        מענקים היסטוריים שאינם רכיב מוצר
      </button>
      {showHistoricalGrants && <ScenarioSeverancePlanningPanel
        key={`grants:${clientId}:${scenario.scenario_id}`}
        clientId={clientId} scenario={scenario} products={products}
        grantsOnly onSaved={onSeveranceSaved} />}
    </section>}
    {!showAllocation && issue && <p className="scenario-conversion__error" role="alert">{issue}</p>}
    <dialog ref={allocationDialog} dir="rtl" className="scenario-conversion__dialog"
      aria-label="תכנון הקצאת כספים" onCancel={event => {
        event.preventDefault();
        if (!unable) cancelAllocation();
      }}>
    {showAllocation && <form className="scenario-conversion__plan" onSubmit={event => void save(event)}>
      <div>
        <strong>{chosen.length ? `${scope} - ${chosen.length} רכיבים` : "בחר מה להמיר בטבלה"}</strong>
        <p>{chosen.length ? `יתרה פנויה נבחרת: ${displayAmount(total)} ₪` : "בחירה אינה משנה את התיק. השמירה מוסיפה החלטות תכנון בלבד."}</p>
      </div>
      <label>יעד ההמרה
        <select value={target} disabled={unable} onChange={event =>
          setTarget(event.target.value as DraftDecisionInput["action"] | "split")}>
          <option value="pension" disabled={!allowed.includes("pension")}>לקצבה</option>
          <option value="capitalization_planned" disabled={!allowed.includes("capitalization_planned")}>היוון מתוכנן (תקבול אינו מחושב)</option>
          <option value="capital_asset" disabled={!allowed.includes("capital_asset")}>הקצאה לנכס הוני — לא משיכה או היוון</option>
          <option value="split" disabled={!splitAllowed}>פיצול בין פעולות תכנון</option>
        </select>
      </label>
      {allowed.length < 3 && <p role="status">
        ניתן לבחור רק פעולה שהמערכת תומכת בה לכל הרכיבים שנבחרו.
      </p>}
      {target !== "split" && <label>{chosen.length > 1 ? "ברירת מחדל לתאריך ביצוע" : "תאריך ביצוע מתוכנן"}
        <HebrewDateInput value={when} disabled={unable} onChange={setWhen} />
      </label>}
      {target !== "split" && chosen.length === 1 && <label>סכום להמרה (₪)
        <input inputMode="decimal" value={partial} disabled={unable}
          onChange={event => setPartial(event.target.value)}
          aria-label="סכום להמרה" />
      </label>}
      {target === "split" && chosen.length === 1 && <div className="scenario-conversion__bulk-detail"
        aria-label="פיצול יתרה בין פעולות נתמכות">
        <h4>פיצול יתרה</h4>
        <p>כל חלק נשמר כהחלטת תכנון נפרדת. היתרה שלא הוקצתה נשארת במוצר ואינה החלטה כספית נוספת.</p>
        <label>סכום לקצבה (₪) <input inputMode="decimal" value={splitPensionAmount}
          disabled={unable || !allowed.includes("pension")} onChange={event => setSplitPensionAmount(event.target.value)} /></label>
        <label>מועד תחילת קצבה מתוכנן <HebrewDateInput value={splitPensionDate}
          disabled={unable || !allowed.includes("pension")} onChange={setSplitPensionDate} /></label>
        <label>סכום לנכס הוני (₪) <input inputMode="decimal" value={splitCapitalAmount}
          disabled={unable || !allowed.includes("capital_asset")} onChange={event => setSplitCapitalAmount(event.target.value)} /></label>
        <label>מועד הקצאה לנכס הוני <HebrewDateInput value={splitCapitalDate}
          disabled={unable || !allowed.includes("capital_asset")} onChange={setSplitCapitalDate} /></label>
        <label>סכום להיוון מתוכנן (₪) <input inputMode="decimal" value={splitCapitalizationAmount}
          disabled={unable || !allowed.includes("capitalization_planned")} onChange={event => setSplitCapitalizationAmount(event.target.value)} /></label>
        <label>מועד היוון מתוכנן <HebrewDateInput value={splitCapitalizationDate}
          disabled={unable || !allowed.includes("capitalization_planned")} onChange={setSplitCapitalizationDate} /></label>
      </div>}
      {target !== "split" && chosen.length > 1 && <div className="scenario-conversion__bulk-detail"
        aria-label="תזמון המרות לפי רכיב">
        <h4>סכומים ומועדים לכל רכיב</h4>
        <p>כל רכיב ניתן לתזמון בנפרד. התאריך הכללי חל רק על רכיבים ללא תאריך משלהם.</p>
        <table>
          <thead><tr><th>תוכנית</th><th>רכיב</th><th>יתרה פנויה (₪)</th>
            <th>סכום להמרה (₪)</th><th>תאריך ביצוע מתוכנן</th></tr></thead>
          <tbody>{selectedCells.map(cell => <tr key={cell.key}>
            <th scope="row">{cell.productName}</th>
            <td>{cell.label}</td><td>{displayAmount(cell.available ?? 0n)}</td>
            <td><input inputMode="decimal" disabled={unable}
              aria-label={`סכום ${cell.label} ${cell.productName}`}
              value={rowAmounts[cell.key] ?? planMoney(cell.available ?? 0n)}
              onChange={event => setRowAmounts(old => ({ ...old, [cell.key]: event.target.value }))}/></td>
            <td><HebrewDateInput disabled={unable}
              ariaLabel={`תאריך ${cell.label} ${cell.productName}`}
              value={rowDates[cell.key] ?? when}
              onChange={value => setRowDates(old => ({ ...old, [cell.key]: value }))}/></td>
          </tr>)}</tbody>
        </table>
      </div>}
      <button type="submit" disabled={unable || !chosen.length || !datesReady || !targetAllowed}>
        {saving ? "שומר..." : target === "split" ? "שמור פיצול בחלופה"
          : chosen.length > 1 ? `שמור ${chosen.length} המרות בחלופה` : "שמור המרה בחלופה"}
      </button>
      <button type="button" disabled={unable} onClick={cancelAllocation}>בטל בחירה</button>
      {issue && <p className="scenario-conversion__error" role="alert">{issue}</p>}
      <p className="professional-workspace__boundary">
        משיכת פיצויים נערכת מתוך רכיב המקור בטבלה ונשמרת בחוזה הפיצויים הקיים.
        הקצאה לנכס הוני אינה משיכה או היוון; היוון מתוכנן נשמר ללא חישוב תקבול.
      </p>
    </form>}
    </dialog>
  </section>;
}
