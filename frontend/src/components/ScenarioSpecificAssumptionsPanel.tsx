import { useEffect, useState, type FormEvent } from "react";
import type { ScenarioDraft } from "../api/scenarioDraftsApi";
import { apiFetch, buildApiUrl } from "../api/apiBase";

type Entry = { title: string; value: string; rationale: string };
type Snapshot = {
  client_id: number; scenario_id: string; scenario_version: number;
  assumptions: Entry[]; financial_authority: false;
};

export function ScenarioSpecificAssumptionsPanel({ clientId, scenario, onSaved }: {
  clientId: number; scenario: ScenarioDraft; onSaved: (id: string) => Promise<void>;
}) {
  const [expanded, setExpanded] = useState(false);
  const [items, setItems] = useState<Entry[]>([]);
  const [input, setInput] = useState<Entry>({ title: "", value: "", rationale: "" });
  const [version, setVersion] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const url = buildApiUrl(`/clients/${clientId}/scenario-drafts/${encodeURIComponent(scenario.scenario_id)}/assumptions`);

  useEffect(() => {
    if (!expanded) return;
    let current = true;
    setVersion(null);
    setError(null);
    void apiFetch(url, { cache: "no-store" }).then(async response => {
      if (!response.ok) throw Error("לא ניתן לטעון הנחות לחלופה.");
      const result = await response.json() as Snapshot;
      if (result.client_id !== clientId || result.scenario_id !== scenario.scenario_id ||
          result.scenario_version !== scenario.version || result.financial_authority !== false ||
          !Array.isArray(result.assumptions)) throw Error("נתוני ההנחות אינם תואמים לחלופה הנוכחית.");
      if (current) { setItems(result.assumptions); setVersion(result.scenario_version); }
    }).catch(cause => { if (current) setError(cause instanceof Error ? cause.message : "טעינת הנחות נכשלה."); });
    return () => { current = false; };
  }, [url, clientId, scenario.scenario_id, scenario.version, expanded]);

  async function save(next: Entry[]) {
    if (busy || version !== scenario.version) return;
    setBusy(true);
    setError(null);
    try {
      const response = await apiFetch(url, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_version: version, assumptions: next }),
      });
      if (!response.ok) throw Error(response.status === 409
        ? "החלופה השתנתה. יש לרענן לפני שמירה." : "שמירת ההנחות נכשלה.");
      const saved = await response.json() as Snapshot;
      if (saved.client_id !== clientId || saved.scenario_id !== scenario.scenario_id ||
          saved.scenario_version !== version + 1) throw Error("השרת החזיר גרסה לא תואמת.");
      setItems(saved.assumptions);
      setVersion(saved.scenario_version);
      setInput({ title: "", value: "", rationale: "" });
      await onSaved(scenario.scenario_id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "שמירה נכשלה.");
    } finally { setBusy(false); }
  }

  function add(event: FormEvent) {
    event.preventDefault();
    const entry = { title: input.title.trim(), value: input.value.trim(), rationale: input.rationale.trim() };
    if (!entry.title || !entry.value || !entry.rationale || items.length >= 50) return;
    void save([...items, entry]);
  }

  return <details className="professional-workspace__advanced"
    onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>הנחות ייחודיות לחלופה (לפי הצורך)</summary>
    <p>הנחות כלליות מוזנות פעם אחת בנתונים המשלימים. כאן נרשמים רק שינויים ייחודיים לחלופה, ללא חישוב אוטומטי.</p>
    {expanded && error && <p role="alert">{error}</p>}
    {expanded && (version === null ? <p>טוען הנחות...</p> : <>
      {items.length === 0 && <p>לא נרשמו הנחות מיוחדות לחלופה.</p>}
      <ul>{items.map((item, index) => <li key={index}>
        <strong>{item.title}: {item.value}</strong> - {item.rationale}
        <button type="button" disabled={busy || scenario.status !== "draft" || version !== scenario.version}
          onClick={() => void save(items.filter((_, i) => i !== index))}>הסר הנחה</button>
      </li>)}</ul>
      <form onSubmit={add}>
        <label>נושא <input required maxLength={255} value={input.title} disabled={busy}
          onChange={event => setInput(v => ({ ...v, title: event.target.value }))} /></label>
        <label>ערך ההנחה <input required maxLength={1024} value={input.value} disabled={busy}
          onChange={event => setInput(v => ({ ...v, value: event.target.value }))} /></label>
        <label>נימוק מקצועי <input required maxLength={2048} value={input.rationale} disabled={busy}
          onChange={event => setInput(v => ({ ...v, rationale: event.target.value }))} /></label>
        <button type="submit" disabled={busy || scenario.status !== "draft" || version !== scenario.version}>
          שמור הנחה לחלופה
        </button>
      </form>
    </>)}
  </details>;
}
