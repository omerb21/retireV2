import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { UnifiedClientIntake } from "../components/UnifiedClientIntake";
import { WorkspaceClearinghouseImport } from "../components/WorkspaceClearinghouseImport";
import { ScenarioDraftPanel } from "../components/ScenarioDraftPanel";
import { M12DraftReportPanel } from "../components/M12DraftReportPanel";
import { AdvisoryMissingInformationSection } from "./AdvisoryMissingInformationSection";
import { PlannerAssumptionsSection } from "./PlannerAssumptionsSection";
import { RetirementPlanningFactsSection } from "./RetirementPlanningFactsSection";
import { ActualCapitalizationsSection } from "./ActualCapitalizationsSection";
import { PORTFOLIO_COMPONENT_COLUMNS } from "../components/portfolioComponentColumns";
import { getClient, getEmploymentRecords, getGrants, getActualCapitalizations, getCapitalAssets, getRecurringIncomes, getRecurringExpenses, updateEmploymentRecord, createEmploymentRecord, createHistoricalEmploymentSettlement, deleteEmploymentRecord, type ExemptGrantStatus, updateGrant, createGrantForEmployment, linkGrantToEmployment, deleteGrant, type GrantItem, type EmploymentRecordItem, type ClientDetailItem } from "../api/clientsApi";
import { listPensionProducts, savePensionProduct, type PensionProduct } from "../api/pensionProductsApi";
import { heLabel } from "../i18n/he";
import { HebrewDateInput } from "../components/HebrewDateInput";
import { formatIsoDate } from "../utils/dateFormat";
import "./RetirementWorkspaceScreen.css";

const FIXED_CODES = PORTFOLIO_COMPONENT_COLUMNS;
type Step = "client" | "portfolio" | "supplement" | "scenario" | "results";
type Selection = { productId: string; code: string };
type Draft = { productId: string; version: number; components: Record<string, string> };
type ReadState =
  | { state: "loading" }
  | { state: "error"; clientId: number; message: string }
  | { state: "ready"; client: ClientDetailItem; products: PensionProduct[] };

const STEPS: Array<{ key: Step; label: string }> = [
  { key: "client", label: "תיק לקוח" },
  { key: "portfolio", label: "תיק פנסיוני" },
  { key: "supplement", label: "נתונים משלימים" },
  { key: "scenario", label: "תכנון תרחישים" },
  { key: "results", label: "תוצאות והשוואה" },
];

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "לא ניתן להשלים את הפעולה";
}
function money(value: string | null | undefined): string {
  if (value == null || value === "") return "לא נמסר";
  const parts = /^(-?)([0-9]+)(?:\.([0-9]+))?$/.exec(value);
  if (!parts) return "נתון לא תקין";
  const integer = BigInt(parts[2]).toLocaleString("he-IL");
  const fraction = (parts[3] ?? "").replace(/0+$/, "");
  return parts[1] + integer + (fraction ? "." + fraction : "");
}
function completeAmount(value: string): boolean {
  return /^(0|[1-9][0-9]*)(\.[0-9]{1,2})?$/.test(value);
}
function uniqueProductSelection(items: Selection[]): string | null {
  if (!items.length) return null;
  return items.every(item => item.productId === items[0].productId)
    ? items[0].productId : null;
}

function productMappingUncertain(product: PensionProduct): boolean {
  return product.source_history?.some(source => source.diagnostics.some(diagnostic =>
    diagnostic.code === "unmapped_layer" || diagnostic.code === "unmapped_product_type"
    || diagnostic.code === "unmapped_fallback_role"
    || (diagnostic.unresolved === true && diagnostic.state === "SOURCE_PRESENT_NONZERO_UNMAPPED"),
  )) ?? false;
}

function mappingWarnings(product: PensionProduct): string[] {
  const labels: Record<string, string> = {
    unmapped_layer: "שכבת יתרה במקור לא מופתה לרכיב מקצועי",
    unmapped_product_type: "סוג המוצר במקור אינו ממופה",
    unmapped_fallback_role: "תפקיד הרכיב החלופי במקור אינו ממופה",
  };
  return [...new Set((product.source_history ?? []).flatMap(source => source.diagnostics)
    .filter(diagnostic => diagnostic.unresolved === true
      || diagnostic.state === "SOURCE_PRESENT_NONZERO_UNMAPPED")
    .map(diagnostic => labels[diagnostic.code] ?? "יתרה במקור טרם מופתה לרכיב מקצועי"))];
}

function componentBalance(product: PensionProduct): { value: string | null; state: "verified" | "unverified" | "missing" } {
  const value = product.reconciliation.product_component_sum;
  if (value == null || value === "") return { value: null, state: "missing" };
  return { value, state: productMappingUncertain(product) ? "unverified" : "verified" };
}

const WORKSPACE_STEPS: readonly Step[] = ["client", "portfolio", "supplement", "scenario", "results"];
function workspaceStep(search: string): Step {
  const requested = new URLSearchParams(search).get("step");
  return WORKSPACE_STEPS.find(step => step === requested) ?? "portfolio";
}

export function RetirementWorkspaceScreen() {
  const { clientId: rawClientId } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const clientId = rawClientId && /^[1-9][0-9]*$/.test(rawClientId) ? Number(rawClientId) : NaN;
  const validClient = Number.isSafeInteger(clientId);
  const activeClient = useRef(clientId);
  const employmentSaveGeneration = useRef(0);
  const grantSaveGeneration = useRef(0);
  activeClient.current = clientId;
  const [read, setRead] = useState<ReadState>({ state: "loading" });
  const [step, setStep] = useState<Step>(() => workspaceStep(location.search));
  const [chosenComponent, setChosenComponent] = useState<{ productId: string; componentCode: string } | null>(null);
  const ledgerScrollRef = useRef<HTMLDivElement>(null);
  const [scenarioChoice, setScenarioChoice] = useState<{ clientId: number; scenarioId: string } | null>(null);
  // Never reuse another client's scenario, including during A -> B async transitions.
  const chosenScenarioId = scenarioChoice?.clientId === clientId ? scenarioChoice.scenarioId : null;
  const [supplement, setSupplement] = useState<{ clientId: number; groups: Array<Array<{ client_id: number; title: string; detail: string }>> } | null>(null);
  const [supplementError, setSupplementError] = useState<string | null>(null);
  const [supplementLoading, setSupplementLoading] = useState(false);
  const [employmentRecords, setEmploymentRecords] = useState<EmploymentRecordItem[]>([]);
  const [employmentEdit, setEmploymentEdit] = useState<EmploymentRecordItem | null>(null);
  const [employmentCreating, setEmploymentCreating] = useState(false);
  const [historicalGrantStatus, setHistoricalGrantStatus] = useState<ExemptGrantStatus>("not_reviewed");
  const [historicalGrantFile, setHistoricalGrantFile] = useState("");
  const [historicalGrantDate, setHistoricalGrantDate] = useState("");
  const [historicalGrantAmount, setHistoricalGrantAmount] = useState("");
  const [employmentSaving, setEmploymentSaving] = useState(false);
  const [employmentError, setEmploymentError] = useState<string | null>(null);
  const [grantRecords, setGrantRecords] = useState<GrantItem[]>([]);
  const [grantEdit, setGrantEdit] = useState<GrantItem | null>(null);
  const [grantSaving, setGrantSaving] = useState(false);
  const [grantCreating, setGrantCreating] = useState(false);
  const [grantCreatingForPeriod, setGrantCreatingForPeriod] = useState<string | null>(null);
  const [grantError, setGrantError] = useState<string | null>(null);
  const [linkingGrantId, setLinkingGrantId] = useState<string | null>(null);
  const [linkError, setLinkError] = useState<string | null>(null);
  const [supplementCategory, setSupplementCategory] = useState<number | null>(null);
  const [supplementGeneration, setSupplementGeneration] = useState(0);
  const supplementDirty = useRef<Record<string, boolean>>({});
  const onSupplementDirty = useCallback((key: string, dirty: boolean) => {
    if (activeClient.current !== clientId) return;
    if (dirty) supplementDirty.current[key] = true;
    else delete supplementDirty.current[key];
  }, [clientId]);
  const onScenarioDirty = useCallback((dirty: boolean) => {
    if (activeClient.current !== clientId) return;
    if (dirty) supplementDirty.current["scenario-planning"] = true;
    else delete supplementDirty.current["scenario-planning"];
  }, [clientId]);
  const hasSupplementDraft = () => Object.values(supplementDirty.current).some(Boolean);
  const notifySupplementSaved = useCallback(() => { if (activeClient.current === clientId) setSupplementGeneration(n => n + 1); }, [clientId]);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (hasSupplementDraft()) { event.preventDefault(); event.returnValue = ""; }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [clientId]);
  const [search, setSearch] = useState("");
  const [hideEmptyColumns, setHideEmptyColumns] = useState(false);
  const [discrepancyOnly, setDiscrepancyOnly] = useState(false);
  const [selection, setSelection] = useState<Selection[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saveState, setSaveState] = useState<"idle" | "saving">("idle");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    employmentSaveGeneration.current += 1;
    grantSaveGeneration.current += 1;
    setRead({ state: "loading" });
    setStep(workspaceStep(location.search));
    setChosenComponent(null);
    setScenarioChoice(null);
    setSupplement(null);
    setSupplementError(null);
    setSupplementLoading(false);
    setEmploymentRecords([]);
    setGrantRecords([]);
    setGrantEdit(null);
    setGrantCreating(false);
    setGrantCreatingForPeriod(null);
    setGrantError(null);
    setGrantSaving(false);
    setLinkingGrantId(null);
    setLinkError(null);
    setEmploymentEdit(null);
    setEmploymentCreating(false);
    setHistoricalGrantStatus("not_reviewed");
    setHistoricalGrantFile("");
    setHistoricalGrantDate("");
    setHistoricalGrantAmount("");
    setEmploymentError(null);
    setEmploymentSaving(false);
    setSupplementCategory(null);
    supplementDirty.current = {};
    setSearch("");
    setHideEmptyColumns(false);
    setDiscrepancyOnly(false);
    setSelection([]);
    setDraft(null);
    setError(null);
    setSaveState("idle");
    if (!validClient) {
      setRead({ state: "error", clientId, message: "מזהה לקוח לא תקין" });
      return;
    }
    let active = true;
    void Promise.all([getClient(clientId), listPensionProducts(clientId)]).then(([client, products]) => {
      if (!active) return;
      if (client.client_id !== clientId || products.some(product => product.client_id !== clientId)) {
        setRead({ state: "error", clientId, message: "זוהתה אי־התאמה בהקשר הלקוח; הנתונים לא יוצגו" });
        return;
      }
      setRead({ state: "ready", client, products });
    }).catch(reason => {
      if (active) setRead({ state: "error", clientId, message: errorText(reason) });
    });
    return () => { active = false; };
  }, [clientId, validClient]);

  useEffect(() => {
    if (step !== "supplement" || !validClient || read.state !== "ready" || read.client.client_id !== clientId) return;
    let active = true;
    setSupplement(null);
    setSupplementError(null);
    setEmploymentRecords([]);
    setEmploymentEdit(null);
    setSupplementLoading(true);
    void Promise.all([
      getEmploymentRecords(clientId), getGrants(clientId), getActualCapitalizations(clientId),
      getCapitalAssets(clientId), getRecurringIncomes(clientId), getRecurringExpenses(clientId),
    ]).then(groups => {
      if (!active || activeClient.current !== clientId) return;
      if (groups.some(items => items.some(item => item.client_id !== clientId))) {
        setSupplementError("נתונים משלימים אינם תואמים ללקוח הנוכחי.");
        return;
      }
      const entries = [
        groups[0].map(item => ({ client_id: item.client_id, title: item.employer_name, detail: formatIsoDate(item.work_start_date) + " עד " + (formatIsoDate(item.work_end_date) || "כיום") })),
        groups[1].map(item => ({ client_id: item.client_id, title: item.employer_name ?? "מענק ללא שם מעסיק", detail: "מועד קבלה: " + formatIsoDate(item.grant_receipt_date) + " · מענק פטור מדווח: " + (item.exempt_grant_amount ?? "לא נמסר") })),
        groups[2].map(item => ({ client_id: item.client_id, title: item.source_label ?? "היוון בפועל", detail: "מועד: " + item.capitalization_date + " · סכום: " + item.amount })),
        groups[3].map(item => ({ client_id: item.client_id, title: item.asset_description, detail: "שווי ידוע: " + (item.known_value_amount ?? "לא נמסר") + " · מצב: " + heLabel(item.verification_state) })),
        groups[4].map(item => ({ client_id: item.client_id, title: item.description, detail: "סכום מדווח: " + item.amount + " · " + heLabel(item.frequency) + " · " + heLabel(item.amount_basis) })),
        groups[5].map(item => ({ client_id: item.client_id, title: item.description, detail: "סכום מדווח: " + item.amount + " · " + heLabel(item.frequency) })),
      ];
      setEmploymentRecords(groups[0]);
      setGrantRecords(groups[1]);
      setSupplement({ clientId, groups: entries });
    }).catch(reason => {
      if (active && activeClient.current === clientId) setSupplementError(errorText(reason));
    }).finally(() => {
      if (active && activeClient.current === clientId) setSupplementLoading(false);
    });
    return () => { active = false; };
  }, [step, clientId, validClient, read.state === "ready" ? read.client.client_id : null, supplementGeneration]);

  async function saveEmployment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!employmentEdit || employmentSaving || activeClient.current !== clientId) return;
    const record = employmentEdit;
    if (!record.employer_name.trim() || !/^\d{4}-\d{2}-\d{2}$/.test(record.work_start_date)
      || (!record.is_current && (!record.work_end_date || !/^\d{4}-\d{2}-\d{2}$/.test(record.work_end_date)
        || record.work_end_date < record.work_start_date))) {
      setEmploymentError("יש להזין שם מעסיק ותאריכי העסקה תקינים; תאריך הסיום אינו יכול להקדים את תאריך ההתחלה.");
      return;
    }
    if (employmentCreating && !record.is_current && historicalGrantStatus === "recorded"
      && (!historicalGrantFile.trim() || !/^\d{4}-\d{2}-\d{2}$/.test(historicalGrantDate)
        || !completeAmount(historicalGrantAmount) || Number(historicalGrantAmount) <= 0)) {
      setEmploymentError("להזנת מענק פטור נדרשים תיק ניכויים, תאריך קבלה וסכום חיובי תקין.");
      return;
    }
    const generation = ++employmentSaveGeneration.current;
    setEmploymentSaving(true);
    setEmploymentError(null);
    try {
      const payload = {
        employer_name: record.employer_name.trim(), work_start_date: record.work_start_date,
        work_end_date: record.is_current ? null : record.work_end_date,
        is_current: record.is_current, notes: record.notes,
      };
      const settlement = employmentCreating && !record.is_current
        ? await createHistoricalEmploymentSettlement(clientId, {
            employment: payload, exempt_grant_status: historicalGrantStatus,
            ...(historicalGrantStatus === "recorded" ? {
              employer_withholding_file_number: historicalGrantFile.trim(),
              grant_receipt_date: historicalGrantDate,
              exempt_grant_amount: historicalGrantAmount,
            } : {}),
          }) : null;
      const saved = settlement
        ? { employment_record_id: settlement.employment_record_id, client_id: settlement.client_id }
        : employmentCreating
          ? await createEmploymentRecord(clientId, payload)
          : await updateEmploymentRecord(clientId, record.employment_record_id, {
              ...payload, ...(!record.is_current && grantRecords.every(grant => grant.employment_record_id !== record.employment_record_id)
                ? { exempt_grant_status: historicalGrantStatus } : {}),
            });
      if (activeClient.current !== clientId || employmentSaveGeneration.current !== generation) return;
      if (saved.client_id !== clientId || (!employmentCreating && saved.employment_record_id !== record.employment_record_id)) {
        setEmploymentError("תשובת שמירה אינה תואמת לתיק הנוכחי.");
        return;
      }
      const refreshed = await getEmploymentRecords(clientId);
      if (activeClient.current !== clientId || employmentSaveGeneration.current !== generation) return;
      if (refreshed.some(item => item.client_id !== clientId)) { setEmploymentError("התקבלו רשומות של לקוח אחר."); return; }
      if (settlement?.grant_id) {
        const updatedGrants = await getGrants(clientId);
        if (activeClient.current !== clientId || employmentSaveGeneration.current !== generation) return;
        if (updatedGrants.some(item => item.client_id !== clientId)) {
          setEmploymentError("התקבלו מענקים השייכים ללקוח אחר.");
          return;
        }
        setGrantRecords(updatedGrants);
        setSupplement(previous => previous?.clientId === clientId ? {
          ...previous, groups: previous.groups.map((group, index) => index === 1
            ? updatedGrants.map(item => ({
              client_id: item.client_id, title: item.employer_name ?? "מענק ללא שם מעסיק",
              detail: "מועד קבלה: " + item.grant_receipt_date + " · מענק פטור מדווח: " + (item.exempt_grant_amount ?? "לא נמסר"),
            })) : group),
        } : previous);
      }
      setEmploymentRecords(refreshed);
      setSupplement(previous => previous?.clientId === clientId ? {
        ...previous, groups: previous.groups.map((group, index) => index === 0
          ? refreshed.map(item => ({ client_id: item.client_id, title: item.employer_name,
            detail: item.work_start_date + " עד " + (item.work_end_date ?? "כיום") })) : group),
      } : previous);
      setEmploymentEdit(null);
      setEmploymentCreating(false);
    } catch (reason) {
      if (activeClient.current === clientId && employmentSaveGeneration.current === generation) setEmploymentError(errorText(reason));
    } finally {
      if (activeClient.current === clientId && employmentSaveGeneration.current === generation) setEmploymentSaving(false);
    }
  }

  async function saveGrant(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!grantEdit || grantSaving || activeClient.current !== clientId) return;
    const record = grantEdit;
    const date = /^\d{4}-\d{2}-\d{2}$/;
    const amount = /^(0|[1-9][0-9]*)(\.[0-9]{1,2})?$/;
    if (!record.employer_name?.trim() || !record.employer_withholding_file_number?.trim()
      || !date.test(record.employment_start_date) || !date.test(record.employment_end_date)
      || !date.test(record.grant_receipt_date)
      || record.employment_end_date < record.employment_start_date
      || record.exempt_grant_amount == null || !amount.test(String(record.exempt_grant_amount))) {
      setGrantError("נדרשים מעסיק, תיק ניכויים, תאריכים תקינים וסכום מענק פטור לא שלילי. יש לוודא שסיום העסקה אינו קודם לתחילתה.");
      return;
    }
    const generation = ++grantSaveGeneration.current;
    setGrantSaving(true);
    setGrantError(null);
    try {
      const payload = {
        employer_name: record.employer_name.trim(),
        employer_withholding_file_number: record.employer_withholding_file_number.trim(),
        employment_start_date: record.employment_start_date,
        employment_end_date: record.employment_end_date,
        grant_receipt_date: record.grant_receipt_date,
        exempt_grant_amount: String(record.exempt_grant_amount),
      };
      const saved = grantCreating && grantCreatingForPeriod
        ? await createGrantForEmployment(clientId, grantCreatingForPeriod, payload)
        : await updateGrant(clientId, record.grant_id, payload);
      if (activeClient.current !== clientId || grantSaveGeneration.current !== generation) return;
      if (saved.client_id !== clientId || (grantCreating && saved.employment_record_id !== grantCreatingForPeriod)
        || (!grantCreating && saved.grant_id !== record.grant_id)) {
        setGrantError("תשובת מענק אינה תואמת לרשומה וללקוח.");
        return;
      }
      const refreshed = await getGrants(clientId);
      if (activeClient.current !== clientId || grantSaveGeneration.current !== generation) return;
      if (refreshed.some(item => item.client_id !== clientId)) {
        setGrantError("התקבלו מענקים השייכים ללקוח אחר.");
        return;
      }
      setGrantRecords(refreshed);
      setSupplement(previous => previous?.clientId === clientId ? {
        ...previous, groups: previous.groups.map((group, index) => index === 1
          ? refreshed.map(item => ({ client_id: item.client_id,
            title: item.employer_name ?? "מענק ללא שם מעסיק",
            detail: "מועד קבלה: " + item.grant_receipt_date + " · מענק פטור מדווח: " + (item.exempt_grant_amount ?? "לא נמסר") }))
          : group),
      } : previous);
      setGrantEdit(null);
      setGrantCreating(false);
      setGrantCreatingForPeriod(null);
    } catch (reason) {
      if (activeClient.current === clientId && grantSaveGeneration.current === generation) setGrantError(errorText(reason));
    } finally {
      if (activeClient.current === clientId && grantSaveGeneration.current === generation) setGrantSaving(false);
    }
  }

  async function removeEmployment(record: EmploymentRecordItem) {
    if (employmentSaving || grantSaving || activeClient.current !== clientId) return;
    if (!window.confirm(`להסיר את תקופת ההעסקה אצל ${record.employer_name}?`)) return;
    const generation = ++employmentSaveGeneration.current;
    setEmploymentSaving(true);
    setEmploymentError(null);
    try {
      await deleteEmploymentRecord(clientId, record.employment_record_id);
      if (activeClient.current !== clientId || employmentSaveGeneration.current !== generation) return;
      setSupplementGeneration(value => value + 1);
    } catch (reason) {
      if (activeClient.current === clientId && employmentSaveGeneration.current === generation) {
        setEmploymentError(errorText(reason));
      }
    } finally {
      if (activeClient.current === clientId && employmentSaveGeneration.current === generation) setEmploymentSaving(false);
    }
  }

  async function removeGrant(record: GrantItem) {
    if (employmentSaving || grantSaving || activeClient.current !== clientId) return;
    if (!window.confirm(`להסיר את המענק של ${record.employer_name ?? "המעסיק"}?`)) return;
    const generation = ++grantSaveGeneration.current;
    setGrantSaving(true);
    setGrantError(null);
    try {
      await deleteGrant(clientId, record.grant_id);
      if (activeClient.current !== clientId || grantSaveGeneration.current !== generation) return;
      setSupplementGeneration(value => value + 1);
    } catch (reason) {
      if (activeClient.current === clientId && grantSaveGeneration.current === generation) setGrantError(errorText(reason));
    } finally {
      if (activeClient.current === clientId && grantSaveGeneration.current === generation) setGrantSaving(false);
    }
  }

  const products = read.state === "ready" ? read.products : [];
  const columns = useMemo(() => {
    const present = new Set(products.flatMap(product => Object.keys(product.components)));
    const known = FIXED_CODES.filter(([code]) => present.has(code));
    const extra = [...present].filter(code => !FIXED_CODES.some(([knownCode]) => knownCode === code));
    return [...known, ...extra.map(code => [code, code.replace(/_/g, " "), "תגמולים"] as const)]
      .filter(([code]) => !hideEmptyColumns || products.some(product => {
        const value = product.components[code];
        return value != null && Number(value) !== 0;
      }));
  }, [products, hideEmptyColumns]);
  const shownProducts = useMemo(() => {
    const q = search.trim().toLocaleLowerCase("he");
    return products.filter(product => {
      if (q && ![product.product_name, product.provider_name ?? "", product.account_reference ?? ""]
        .join(" ").toLocaleLowerCase("he").includes(q)) return false;
      const unmapped = product.source_history?.some(source => source.diagnostics.some(
        diagnostic => diagnostic.state === "SOURCE_PRESENT_NONZERO_UNMAPPED" && diagnostic.unresolved === true,
      )) ?? false;
      if (discrepancyOnly && !unmapped && (!product.reconciliation.product_discrepancy
        || Number(product.reconciliation.product_discrepancy) === 0)) return false;
      return true;
    });
  }, [products, search, discrepancyOnly]);

  function chooseSupplementCategory(next: number | null) {
    if (next === supplementCategory) return;
    if (employmentEdit || grantEdit || employmentSaving || grantSaving || hasSupplementDraft()) {
      setError("יש לשמור או לבטל את תיקון הנתונים לפני מעבר לקטגוריה אחרת.");
      return;
    }
    setError(null);
    setSupplementCategory(next);
  }

  async function confirmGrantLink(grant: GrantItem, period: EmploymentRecordItem) {
    if (activeClient.current !== clientId || linkingGrantId || grantSaving || employmentSaving || employmentEdit || grantEdit) return;
    if (grantRecords.some(item => item.employment_record_id === period.employment_record_id)) {
      setLinkError("כבר רשום מענק פטור לתקופת העסקה זו. יש לתקן את ההתחשבנות הקיימת ולא להוסיף מענק נוסף.");
      return;
    }
    if (grant.client_id !== clientId || period.client_id !== clientId || grant.employment_record_id
      || period.is_current || !period.work_end_date
      || grant.employment_start_date !== period.work_start_date
      || grant.employment_end_date !== period.work_end_date) {
      setLinkError("אפשר לשייך רק מענק לא מקושר לתקופת העסקה שהסתיימה, עם תאריכים תואמים.");
      return;
    }
    const approved = window.confirm("לשייך את המענק המדווח של " + (grant.employer_name ?? "מעסיק לא מזוהה")
      + " לתקופת ההעסקה " + period.employer_name + " (" + period.work_start_date + "–" + period.work_end_date + ")?");
    if (!approved) return;
    const capturedClient = clientId;
    setLinkingGrantId(grant.grant_id);
    setLinkError(null);
    try {
      const linked = await linkGrantToEmployment(clientId, grant.grant_id, period.employment_record_id);
      if (activeClient.current !== capturedClient) return;
      if (linked.client_id !== capturedClient || linked.grant_id !== grant.grant_id
        || linked.employment_record_id !== period.employment_record_id) {
        setLinkError("תשובת השיוך אינה תואמת למענק ולתקופת ההעסקה.");
        return;
      }
      const refreshed = await getGrants(clientId);
      if (activeClient.current !== capturedClient) return;
      if (refreshed.some(item => item.client_id !== capturedClient)) {
        setLinkError("התקבלו מענקים השייכים ללקוח אחר.");
        return;
      }
      setGrantRecords(refreshed);
      setSupplement(previous => previous?.clientId === clientId ? {
        ...previous, groups: previous.groups.map((group, index) => index === 1
          ? refreshed.map(item => ({ client_id: item.client_id,
            title: item.employer_name ?? "מענק ללא שם מעסיק",
            detail: "מועד קבלה: " + item.grant_receipt_date + " · מענק פטור מדווח: " + (item.exempt_grant_amount ?? "לא נמסר") }))
          : group),
      } : previous);
    } catch (reason) {
      if (activeClient.current === capturedClient) setLinkError(errorText(reason));
    } finally {
      if (activeClient.current === capturedClient) setLinkingGrantId(null);
    }
  }

  function openSupplementEditor(kind: "employment" | "grant", index: number) {
    if (employmentSaving || grantSaving || employmentEdit !== null || grantEdit !== null) {
      setError("יש לשמור או לבטל את תיקון הנתונים לפני מעבר לעריכת רשומה אחרת.");
      return;
    }
    setError(null);
    if (kind === "employment") {
      const record = employmentRecords[index];
      if (!record || record.client_id !== clientId) return;
      setEmploymentError(null);
      setEmploymentCreating(false);
      setEmploymentEdit({ ...record });
      setHistoricalGrantStatus(record.exempt_grant_status === "none" ? "none" : record.exempt_grant_status === "recorded" ? "recorded" : "not_reviewed");
    } else {
      const record = grantRecords[index];
      if (!record || record.client_id !== clientId) return;
      setGrantError(null);
      setGrantCreating(false);
      setGrantCreatingForPeriod(null);
      setGrantEdit({ ...record });
    }
  }

  async function refreshCase() {
    const captured = clientId;
    const updated = await getClient(captured);
    if (activeClient.current !== captured || updated.client_id !== captured) {
      throw new Error("תשובת תיק הלקוח אינה תואמת ללקוח הנוכחי");
    }
    setRead(previous => previous.state === "ready" && previous.client.client_id === captured
      ? { ...previous, client: updated } : previous);
  }

  async function refreshImportedProducts(_imported: PensionProduct[]) {
    const captured = clientId;
    const updated = await listPensionProducts(captured);
    if (activeClient.current !== captured || updated.some(product => product.client_id !== captured)) {
      throw new Error("תשובת מוצרי המסלקה אינה תואמת ללקוח הנוכחי");
    }
    setRead(previous => previous.state === "ready" && previous.client.client_id === captured
      ? { ...previous, products: updated } : previous);
    setSelection([]);
    setDraft(null);
    setChosenComponent(null);
  }

  // Handles return links from specialist tools without remounting the client.
  // Never discard an unsaved draft on a query-only navigation.
  useEffect(() => {
    const next = new URLSearchParams(location.search).get("step");
    if (!next || !WORKSPACE_STEPS.some(item => item === next)) return;
    if (draft !== null || saveState === "saving" || employmentEdit !== null
        || employmentSaving || grantEdit !== null || grantSaving || hasSupplementDraft()) {
      setError("יש לשמור או לבטל את תיקון הנתונים לפני מעבר לשלב אחר.");
      const restored = new URLSearchParams(location.search);
      restored.set("step", step);
      navigate({ search: `?${restored.toString()}` }, { replace: true });
      return;
    }
    setStep(next as Step);
  }, [location.search, clientId]);

  function switchStep(next: Step) {
    if (draft !== null || saveState === "saving" || employmentEdit !== null || employmentSaving || grantEdit !== null || grantSaving || hasSupplementDraft()) {
      setError("יש לשמור או לבטל את תיקון הנתונים לפני מעבר לשלב אחר.");
      return;
    }
    setSelection([]);
    setError(null);
    setStep(next);
    const params = new URLSearchParams(location.search);
    params.set("step", next);
    navigate({search: "?" + params.toString()}, {replace: true});
  }
  function openSavedScenarioFromSelection() {
    if (selection.length !== 1 || draft !== null || saveState === "saving") return;
    const item = selection[0];
    const product = products.find(row => row.product_id === item.productId);
    const source = product?.components[item.code];
    const component = product?.conversion_components?.find(row => row.component_code === item.code);
    if (!source || !/^(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?$/.test(source)
        || !/[1-9]/.test(source) || !component || component.balance !== source) {
      setError("הרכיב אינו זמין לתכנון חלופה שמורה. יש לרענן את נתוני המוצר.");
      return;
    }
    setChosenComponent({ productId: item.productId, componentCode: item.code });
    switchStep("scenario");
  }
  function toggleCell(productId: string, code: string) {
    if (draft || saveState === "saving") return;
    setSelection(prev => prev.some(item => item.productId === productId && item.code === code)
      ? prev.filter(item => !(item.productId === productId && item.code === code))
      : [...prev, { productId, code }]);
    setError(null);
  }
  function startCorrection() {
    const productId = uniqueProductSelection(selection);
    const product = products.find(item => item.product_id === productId);
    if (!product) {
      setError("לתיקון נתונים יש לבחור רכיב אחד או כמה רכיבים מאותו מוצר.");
      return;
    }
    setDraft({ productId: product.product_id, version: product.version, components: { ...product.components } });
    setError(null);
  }
  async function saveCorrection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft || read.state !== "ready" || saveState === "saving") return;
    const product = read.products.find(item => item.product_id === draft.productId);
    if (!product || product.version !== draft.version) {
      setError("גרסת המוצר השתנתה. יש לסגור את העריכה ולרענן את הנתונים.");
      return;
    }
    if (Object.values(draft.components).some(value => !completeAmount(value))) {
      setError("סכומים חייבים להיות לא שליליים, עם עד שתי ספרות אחרי הנקודה.");
      return;
    }
    if (Object.keys(product.components).every(code => product.components[code] === draft.components[code])) {
      setDraft(null);
      setSelection([]);
      return;
    }
    setSaveState("saving");
    setError(null);
    const capturedClient = clientId;
    try {
      const saved = await savePensionProduct(clientId, product.product_id, {
        product_name: product.product_name,
        product_type: product.product_type,
        provider_name: product.provider_name,
        provider_identifier: product.provider_identifier,
        account_reference: product.account_reference,
        start_date: product.start_date,
        statement_date: product.statement_date,
        historical_employers: product.historical_employers,
        reported_product_total: product.reported_product_total,
        reported_rewards_total: product.reported_rewards_total,
        reported_severance_total: product.reported_severance_total,
        expected_version: draft.version,
        components: { ...draft.components },
      });
      if (activeClient.current !== capturedClient) return;
      if (saved.client_id !== capturedClient || saved.product_id !== product.product_id) {
        setError("השרת החזיר נתונים שאינם תואמים את המוצר המבוקש.");
        return;
      }
      setRead(current => current.state === "ready" && current.client.client_id === capturedClient
        ? { ...current, products: current.products.map(item => item.product_id === saved.product_id ? saved : item) }
        : current);
      setDraft(null);
      setSelection([]);
    } catch (reason) {
      if (activeClient.current === capturedClient) setError(errorText(reason));
    } finally {
      if (activeClient.current === capturedClient) setSaveState("idle");
    }
  }

  if (!validClient) return <main dir="rtl"><h1>מזהה לקוח לא תקין</h1><Link to="/clients">בחזרה ללקוחות</Link></main>;
  if (read.state === "loading" || (read.state === "ready" && read.client.client_id !== clientId) || (read.state === "error" && read.clientId !== clientId)) {
    return <main dir="rtl"><p>טוען סביבת עבודה...</p></main>;
  }
  if (read.state === "error") return <main dir="rtl"><h1>לא ניתן להציג את התיק</h1><p role="alert">{read.message}</p><Link to="/clients">בחזרה ללקוחות</Link></main>;

  const client = read.client;
  return <main dir="rtl" className="professional-workspace">
    <header className="professional-workspace__header">
      <div>
        <strong>בן־צבי · סביבת תכנון פרישה</strong>
        <p>תיק פעיל: {client.full_name} · מזהה תיק {client.client_id}</p>
      </div>
      <Link to="/clients" onClick={event => { if (hasSupplementDraft() && !window.confirm("קיימת טיוטה שלא נשמרה. לעבור ללקוח אחר ולבטל את הטיוטה?")) event.preventDefault(); }}>החלפת לקוח</Link>
    </header>
    <nav aria-label="שלבי תכנון פרישה" className="professional-workspace__steps">
      {STEPS.map(({ key, label }, index) => <button type="button" key={key}
        className={step === key ? "is-active" : ""}
        aria-current={step === key ? "step" : undefined}
        onClick={() => switchStep(key)}>{index + 1}. {label}</button>)}
    </nav>
    <div className="professional-workspace__body">
      {error && <p role="alert" className="professional-workspace__error">{error}</p>}
      {step === "client" && <section aria-label="פרטי תיק">
        <h1>תיק לקוח</h1>
        <p className="professional-workspace__sub">פרטים הדרושים להתמצאות בעבודה. מידע בקרה מפורט נשאר במסכים הייעודיים.</p>
        <dl className="professional-workspace__identity">
          <div><dt>שם</dt><dd>{client.full_name}</dd></div>
          <div><dt>תאריך לידה</dt><dd>{formatIsoDate(client.birth_date) || "לא נמסר"}</dd></div>
          <div><dt>מספר מוצרים בתיק</dt><dd>{products.length}</dd></div>
        </dl>
        <div className="professional-workspace__actions">
          <button type="button" onClick={() => switchStep("portfolio")}>פתח את התיק הפנסיוני</button>
          <button type="button" onClick={() => switchStep("portfolio")}>המשך לנתוני המסלקה</button>
        </div>
        <UnifiedClientIntake client={client} onUpdated={refreshCase}/>
        <details className="professional-workspace__advanced">
          <summary>מסמכים, אימות מקורות וניהול נתונים מתקדם</summary>
          <p>פעולות מקצועיות נוספות שלא שולבו עדיין במסך המרכזי.</p>
          <Link to={"/clients/" + clientId}>ניהול מסמכי לקוח וראיות</Link>
        </details>
      </section>}
      {step === "portfolio" && <section aria-label="טבלת התיק הפנסיוני">
        <h1>התיק הפנסיוני</h1>
        {(() => {
          const summary = (location.state as {importSummary?: {
            fileCount?: number; productCount?: number; exceptionFiles?: string[];
            browserTransportMs?: number; navigationStartedAt?: number;
            timings?: {server_file_read_ms?: number; identity_ms?: number;
              parse_ms?: number; map_prepare_ms?: number; database_phase_ms?: number;
              server_total_ms?: number};
          }} | null)?.importSummary;
          if (!summary || !Number.isSafeInteger(summary.fileCount)
              || !Number.isSafeInteger(summary.productCount)
              || !Array.isArray(summary.exceptionFiles)) return null;
          return <div role="status" className="professional-workspace__boundary">
            <p>התקבלה תוצאת קליטה: {summary.fileCount} קבצים, {summary.productCount} מוצרים.</p>
            {summary.exceptionFiles.length > 0 && <p role="alert">
              בקבצים הבאים קיימים פרטים שלא מופו באופן מלא, ויש לבדוק אותם מול המקור:
              {" "}{summary.exceptionFiles.join(", ")}.
            </p>}
            <p>נתוני המקור הם עובדתיים. הצלחת הקליטה אינה אישור לתכנון או לביצוע.</p>
            {summary.timings && <details><summary>מדידת שלבי הקליטה (אלפיות שנייה)</summary>
              <dl>
                <dt>קריאת קבצים בשרת</dt><dd>{summary.timings.server_file_read_ms ?? "לא נמדד"}</dd>
                <dt>זיהוי לקוח</dt><dd>{summary.timings.identity_ms ?? "לא נמדד"}</dd>
                <dt>פענוח XML</dt><dd>{summary.timings.parse_ms ?? "לא נמדד"}</dd>
                <dt>מיפוי והכנת אצווה</dt><dd>{summary.timings.map_prepare_ms ?? "לא נמדד"}</dd>
                <dt>שלב מסד הנתונים</dt><dd>{summary.timings.database_phase_ms ?? "לא נמדד"}</dd>
                <dt>סה"כ שרת כולל Commit</dt><dd>{summary.timings.server_total_ms ?? "לא נמדד"}</dd>
                <dt>זמן בקשה בדפדפן כולל תקשורת ושרת</dt><dd>{summary.browserTransportMs ?? "לא נמדד"}</dd>
                <dt>מפתיחת הקליטה ועד להצגת תיק הלקוח</dt>
                <dd>{typeof summary.navigationStartedAt === "number" ? Math.round(performance.now() - summary.navigationStartedAt) : "לא נמדד"}</dd>
              </dl>
              <p>זמן בקשת הדפדפן כולל העלאה, תקשורת ועיבוד. זמן העלאת הרשת לבדו לא הופרד.</p>
            </details>}
          </div>;
        })()}
        <p className="professional-workspace__sub">טבלת עבודה אחת: בחירת רכיבים, בדיקת התאמות ותיקון נתוני אמת.</p>
        <p className="professional-workspace__boundary">
          <strong>מצב נתוני אמת.</strong> תיקון יתרה או סיווג משנה את הנתון העובד לאחר שמירה מפורשת.
          זו אינה המרה לקצבה או לנכס הון. בחירות תרחיש אינן מבוצעות כאן.
        </p>
        <WorkspaceClearinghouseImport clientId={clientId} onImported={refreshImportedProducts}/>
        <div className="professional-workspace__toolbar">
          <label>חיפוש <input type="search" value={search} onChange={event => {
            setSearch(event.target.value); setSelection([]);
          }} placeholder="תוכנית, גוף מנהל או חשבון" disabled={draft !== null || saveState === "saving"} /></label>
          <label><input type="checkbox" checked={hideEmptyColumns} disabled={draft !== null || saveState === "saving"} onChange={event => { setHideEmptyColumns(event.target.checked); setSelection([]); }}/> הסתר טורים ללא יתרה</label>
          <label><input type="checkbox" checked={discrepancyOnly} disabled={draft !== null || saveState === "saving"} onChange={event => { setDiscrepancyOnly(event.target.checked); setSelection([]); }}/> הצג רק פערי התאמה</label>
          <span>{shownProducts.length} מתוך {products.length} מוצרים</span>
        </div>
        <div className="scenario-conversion__scroll-tools" role="group" aria-label="ניווט אופקי בתיק הפנסיוני">
          <button type="button" onClick={() => ledgerScrollRef.current?.scrollBy({ left: -480, behavior: "smooth" })}>גלול שמאלה</button>
          <button type="button" onClick={() => ledgerScrollRef.current?.scrollBy({ left: 480, behavior: "smooth" })}>גלול ימינה</button>
        </div>
        <div ref={ledgerScrollRef} dir="rtl" className="professional-workspace__ledger" role="region" aria-label="טבלת רכיבים נגללת" tabIndex={0}>
          <table>
            <thead>
              <tr><th scope="col">תוכנית / פוליסה</th><th scope="col">גוף מנהל</th>
                <th scope="col">תאריך התחלה</th><th scope="col">סוג מוצר</th><th scope="col">מעסיקים היסטוריים</th>
                <th scope="col">יתרה</th>
                {columns.map(([code, label]) => <th key={code} scope="col" title={label}>{label}</th>)}
                <th scope="col">יתרה מדווחת</th><th scope="col">פער</th>
              </tr>
            </thead>
            <tbody>
              {shownProducts.map(product => {
                return <tr key={product.product_id}>
                <th scope="row"><strong>{product.product_name}</strong><small>חשבון {product.account_reference ?? "לא נמסר"}</small>
                </th>
                <td>{product.provider_name ?? "לא נמסר"}</td>
                <td>{formatIsoDate(product.start_date) || "לא נמסר"}</td>
                <td>{product.product_type || "לא נמסר"}</td>
                <td>{product.historical_employers.length ? product.historical_employers.join(", ") : "לא נמסר"}</td>
                {(() => {
                  const balance = componentBalance(product);
                  const warnings = mappingWarnings(product);
                  return <td className={`professional-workspace__balance is-${balance.state}`}>
                    <bdi>{money(balance.value)}</bdi>
                    <small>{balance.state === "verified" ? "סכום רכיבי הכספים"
                      : balance.state === "unverified" ? "טרם אומתה — קיימת אי־ודאות בסיווג"
                      : "נתון חסר — אין להציג כאפס"}</small>
                    {warnings.length > 0 && <ul aria-label="התרעות מיפוי למוצר">
                      {warnings.map(warning => <li key={warning}>{warning}</li>)}
                    </ul>}
                  </td>;
                })()}
                {columns.map(([code, label]) => {
                  const value = product.components[code];
                  const selected = selection.some(item => item.productId === product.product_id && item.code === code);
                  return <td key={code}>{value == null ? "—" : <button type="button"
                    disabled={draft !== null || saveState === "saving"}
                    aria-pressed={selected}
                    className={"professional-workspace__cell" + (selected ? " is-selected" : "")}
                    title={label} aria-label={label + " — " + product.product_name}
                    onClick={() => toggleCell(product.product_id, code)}>
                    <bdi>{money(value)}</bdi>
                  </button>}</td>;
                })}
                <td><bdi>{money(product.reported_product_total)}</bdi></td>
                <td><bdi>{money(product.reconciliation.product_discrepancy)}</bdi>
                  <small>{product.reconciliation.product_discrepancy == null ? "לא ניתן לחשב פער"
                    : Number(product.reconciliation.product_discrepancy) === 0 ? "ללא פער כספי" : "פער כספי"}</small>
                </td>
              </tr>})}
              {shownProducts.length === 0 && <tr><td colSpan={columns.length + 9}>אין מוצרים התואמים לסינון.</td></tr>}
            </tbody>
          </table>
        </div>
        <section className="professional-workspace__source-reconciliation" aria-label="פערי מיפוי ונתוני מקור">
          <h2>פערי מיפוי ואבחנות מקור</h2>
          <p>פערי מקור מוצגים גם אם יתרות הרכיבים תואמות לסך המדווח. יתרה חסרה אינה אפס.</p>
          {products.map(product => {
            const diagnostics = product.source_history?.flatMap(source => source.diagnostics || []) || [];
            const unresolved = diagnostics.filter(d => d.code === "unmapped_layer"
              || d.code === "unmapped_product_type" || d.code === "reported_total_mismatch"
              || d.code === "unmapped_fallback_role"
              || (d.unresolved === true && d.state === "SOURCE_PRESENT_NONZERO_UNMAPPED"));
            const missing = product.reported_product_total == null;
            const zero = product.reported_product_total === "0.00" || product.reported_product_total === "0";
            if (!unresolved.length && !missing && !zero) return null;
            return <details key={product.product_id} className="professional-workspace__source-item">
              <summary><strong>{product.product_name}</strong> (חשבון {product.account_reference ?? "לא נמסר"}) -
                {missing ? " לא נמסרה יתרה" : zero ? " יתרה מדווחת אפס" : " יתרה מדווחת " + money(product.reported_product_total)}
                {unresolved.length > 0 ? " | נדרשת בדיקת מיפוי" : ""}
              </summary>
              {missing && <p>לא קיימת יתרת חשבון מדווחת במקור. אין להסיק מכך שהיתרה אפס.</p>}
              {zero && <p>המקור מדווח במפורש על יתרה אפס.</p>}
              {unresolved.map((d, index) => <p key={index}>
                {d.code === "unmapped_layer" ? "שכבת יתרה ללא סיווג מקצועי"
                  : d.code === "unmapped_product_type" ? "סוג מוצר ללא מיפוי"
                  : d.code === "unmapped_fallback_role" ? "שורת יתרה ללא סיווג תגמולים"
                  : d.code === "reported_total_mismatch" ? "פער בין חיסכון מצטבר לערך פדיון"
                  : "יתרה מדווחת שלא מופתה"}
                {d.value != null ? ": " + String(d.value) + " ₪" : ""}
                {d.code === "unmapped_layer" ? " | רכיב " + String(d.role ?? "לא נמסר") + ", תקופה " + String(d.period ?? "לא נמסרה") : ""}
              </p>)}
              {product.source_history?.length ? <details><summary>מקורות ואבחנות מפורטות</summary>
                {product.source_history.map(source => <details key={source.checksum}>
                  <summary>{source.filename ?? "קובץ מקור"}</summary>
                  <pre>{JSON.stringify(source.diagnostics.filter(item => item.code !== "source_fields"), null, 2)}</pre>
                </details>)}
              </details> : null}
            </details>;
          })}
        </section>
        <section className="professional-workspace__selection-panel" aria-label="פעולות על רכיבים שנבחרו">
          <strong>{selection.length ? selection.length + " רכיבים נבחרו" : "בחר יתרה או מספר יתרות בטבלה"}</strong>
          <p>תיקון כמה רכיבים באותו מוצר נשמר בפעולה אחת עם בקרת גרסה. שינוי הסיווג אינו המרה.</p>
          <div className="professional-workspace__actions">
            <button type="button" disabled={!selection.length || draft !== null || saveState === "saving"} onClick={startCorrection}>תיקון יתרות נבחרות</button>
            <button type="button" disabled={selection.length !== 1 || draft !== null || saveState === "saving"} onClick={openSavedScenarioFromSelection}>העבר רכיב לחלופה שמורה</button>
            <button type="button" disabled={!selection.length || draft !== null || saveState === "saving"} onClick={() => setSelection([])}>בטל בחירה</button>

          </div>
        </section>
        <details className="professional-workspace__advanced">
          <summary>פרטי מוצר מתקדמים ונתוני מקור</summary>
          <p>עריכת שדות מקור, היסטוריית המרות ואבחון חריגות. לא נדרש לעבודה השוטפת בטבלת צבעי הכסף.</p>
          <Link to={"/clients/" + clientId + "/pension-products"}>פתיחת כלי אבחון ועריכה מתקדמים</Link>
        </details>
        {draft && <form className="professional-workspace__editor" onSubmit={event => void saveCorrection(event)}>
          <h2>תיקון נתוני אמת — {products.find(p => p.product_id === draft.productId)?.product_name}</h2>
          <p>רק רכיבים שנבחרו פתוחים לעריכה. רכיבים אחרים יישמרו ללא שינוי.</p>
          <div className="professional-workspace__edit-grid">
            {selection.filter(item => item.productId === draft.productId).map(item => {
              const label = FIXED_CODES.find(([code]) => code === item.code)?.[1] ?? item.code;
              return <label key={item.code}>{label}
                <input dir="ltr" inputMode="decimal" required disabled={saveState === "saving"}
                  value={draft.components[item.code] ?? ""}
                  onChange={event => setDraft({ ...draft, components: { ...draft.components, [item.code]: event.target.value } })} />
              </label>;
            })}
          </div>
          <div className="professional-workspace__actions">
            <button type="submit" disabled={saveState === "saving"}>{saveState === "saving" ? "שומר..." : "שמור תיקון נתונים"}</button>
            <button type="button" disabled={saveState === "saving"} onClick={() => { setDraft(null); setError(null); }}>ביטול ללא שמירה</button>
          </div>
        </form>}
      </section>}
      {step === "supplement" && <section>
        <h1>נתונים משלימים</h1>
        <p>בחר קטגוריה להוספה או לעריכה. הוצאות שוטפות נפתחות רק לפי הצורך ואינן תנאי לתכנון שאינו מנתח הוצאות.</p>
        <p className="professional-workspace__sub">נתוני הלקוח מוצגים ממסד הנתונים. ניתן לערוך כאן מידע חסר, הנחות, תעסוקה, מענקים, היוונים, נכסי הון, הכנסות והוצאות. ממשקים מקצועיים ייעודיים נשארים זמינים.</p>
        <details className="professional-workspace__advanced"><summary>מידע חסר והנחות תכנון כלליות</summary>
          <AdvisoryMissingInformationSection key={`missing:${clientId}`} clientId={clientId} />
          <PlannerAssumptionsSection key={`assumptions:${clientId}`} clientId={clientId} />
        </details>
        <section aria-label="עורכי נתונים משלימים PKG-02">
          <p role="note">שמירת נתונים מוגנת מפני דריסת שינויים. אם המידע השתנה מאז פתיחתו, תתבקש לרענן ולבדוק אותו לפני שמירה.</p>
          {(supplementCategory === 2) && <ActualCapitalizationsSection
            key={`actual-capitalizations:${clientId}`} parsedClientId={clientId}
            onDirtyChange={dirty => onSupplementDirty("actual-capitalizations", dirty)}
            onSaved={notifySupplementSaved} />}
          {(supplementCategory === 3 || supplementCategory === 4 || supplementCategory === 5) &&
          <RetirementPlanningFactsSection key={`facts:${clientId}:${supplementCategory ?? "all"}`}
            clientId={clientId} onFactSaved={notifySupplementSaved} onDirtyChange={onSupplementDirty}
            includeKeys={supplementCategory === 3 ? ["capital-assets"]
              : supplementCategory === 4 ? ["recurring-incomes"]
              : supplementCategory === 5 ? ["recurring-expenses"]
              : ["capital-assets", "recurring-incomes", "recurring-expenses"]} />}
        </section>
        {supplementLoading && <p role="status">טוען נתונים משלימים...</p>}
        {supplementError && <p role="alert">{supplementError}</p>}
        {linkError && <p role="alert">{linkError}</p>}
        {supplement?.clientId === clientId && !supplementError && <>
          <label className="professional-workspace__category-picker">קטגוריית נתונים משלימים
            <select value={supplementCategory === null ? "all" : String(supplementCategory)}
              onChange={event => chooseSupplementCategory(event.target.value === "all" ? null : Number(event.target.value))}>
              <option value="all">כל שש הקטגוריות</option>
              {(["רשומות תעסוקה", "מענקים", "היוונים בפועל", "נכסי הון", "הכנסות נוספות", "הוצאות שוטפות"] as const).map((label, index) =>
                <option key={label} value={index}>{label} ({supplement.groups[index].length})</option>)}
            </select>
          </label>
          <div className="professional-workspace__identity">
          {(["רשומות תעסוקה", "מענקים", "היוונים בפועל", "נכסי הון", "הכנסות נוספות", "הוצאות שוטפות"] as const).map((label, index) =>
            (supplementCategory === null || supplementCategory === index) && <section key={label} className={supplement.groups[index].length ? "has-records" : "is-empty"}>
              <h2>{label} ({supplement.groups[index].length})</h2>
              {index === 0 && <p>אפשר להוסיף, לתקן ולהסיר רשומת תעסוקה כאן. תקופה שאליה מקושר מענק מוגנת מהסרה.
                <button type="button" disabled={employmentSaving || grantSaving} onClick={() => {
                  if (employmentEdit || grantEdit) {
                    setError("יש לשמור או לבטל את העריכה הפתוחה לפני הוספת רשומה.");
                    return;
                  }
                  setError(null);
                  setEmploymentError(null);
                  setEmploymentCreating(true);
                  setEmploymentEdit({
                    employment_record_id: "", client_id: clientId, employer_name: "",
                    work_start_date: "", work_end_date: null, is_current: true, notes: null,
                  });
                  setSupplementCategory(0);
                }}>הוסף רשומת תעסוקה</button></p>}
              {index === 1 && <p>ריכוז מענקים מדווחים לתצוגה ובקרה. יצירת מענק חדש מתבצעת מתוך תקופת העסקה היסטורית; מענקים ישנים שלא שויכו נשארים גלויים עד לשיוך מפורש.
                <button type="button" disabled={employmentSaving || grantSaving} onClick={() => {
                  if (employmentEdit || grantEdit) {
                    setError("יש לשמור או לבטל את העריכה הפתוחה לפני הוספת רשומה.");
                    return;
                  }
                  setError(null);
                  setEmploymentError(null);
                  setEmploymentCreating(true);
                  setEmploymentEdit({
                    employment_record_id: "", client_id: clientId, employer_name: "",
                    work_start_date: "", work_end_date: null, is_current: false, notes: null,
                  });
                  setSupplementCategory(0);
                }}>הוסף מענק דרך תקופת העסקה</button></p>}
              {index === 0 ? <p>עריכת תקופות תעסוקה והתחשבנות מתבצעת כאן, באמצעות כפתור "תקן רשומת תעסוקה" בכל תקופה.</p>
                : index === 1 ? <p>תיקון מענקים מתוך הרשימה. מענק חדש נוצר מתקופת העסקה מתאימה.</p>
                : <p>הוספה ועריכה של נתונים בקטגוריה זו זמינות כאן, ללא מעבר למסך אחר.</p>}
              {supplement.groups[index].length === 0 ? <p>לא קיימות רשומות</p> : <ul>
                {supplement.groups[index].map((item, itemIndex) => <li key={itemIndex}>
                  <strong>{item.title}</strong> <span>{item.detail}</span>
                  {index === 1 && grantRecords[itemIndex] && <button type="button" disabled={grantSaving} onClick={() => openSupplementEditor("grant", itemIndex)}>תקן מענק</button>}
                  {index === 1 && grantRecords[itemIndex] && <button type="button" disabled={grantSaving || employmentSaving} onClick={() => void removeGrant(grantRecords[itemIndex])}>הסר מענק</button>}
                  {index === 0 && employmentRecords[itemIndex] && <button type="button" disabled={employmentSaving} onClick={() => openSupplementEditor("employment", itemIndex)}>תקן רשומת תעסוקה</button>}
                  {index === 0 && employmentRecords[itemIndex] && <button type="button" disabled={employmentSaving || grantSaving} onClick={() => void removeEmployment(employmentRecords[itemIndex])}>הסר רשומת תעסוקה</button>}
                  {index === 0 && employmentRecords[itemIndex] && !employmentRecords[itemIndex].is_current && <p>
                    מצב מענק פטור: {({
                      not_reviewed: "טרם נבדק", none: "לא התקבל מענק פטור",
                      recorded: "דווח מענק פטור", requires_reconciliation: "נדרשת בדיקת כפילות",
                    } as Record<string, string>)[employmentRecords[itemIndex].exempt_grant_status ?? "not_reviewed"]}
                  </p>}
                  {index === 0 && employmentRecords[itemIndex] && !employmentRecords[itemIndex].is_current && <>
                    <button type="button" disabled={grantRecords.some(grant => grant.employment_record_id === employmentRecords[itemIndex].employment_record_id) || !!linkingGrantId || grantSaving || employmentSaving || !!employmentEdit || !!grantEdit}
                      onClick={() => {
                        const period = employmentRecords[itemIndex];
                        if (!period || !period.work_end_date) return;
                        setGrantCreating(true);
                        setGrantCreatingForPeriod(period.employment_record_id);
                        setGrantError(null);
                        setError(null);
                        setGrantEdit({
                          grant_id: "", client_id: clientId, employer_name: period.employer_name,
                          employer_withholding_file_number: "", employment_start_date: period.work_start_date,
                          employment_end_date: period.work_end_date, grant_receipt_date: "",
                          exempt_grant_amount: "",
                        });
                        setSupplementCategory(0);
                      }}>הוסף מענק לתקופת העסקה</button>
                    {grantRecords.filter(grant => grant.employment_record_id === employmentRecords[itemIndex].employment_record_id).length > 1 && <p role="alert">קיימת כפילות מענקים פטורים לתקופת העסקה זו. נדרש בירור ותיקון נתונים, ללא מחיקה אוטומטית.</p>}
                    {grantRecords.filter(grant => grant.employment_record_id === employmentRecords[itemIndex].employment_record_id).map(grant =>
                      <p key={grant.grant_id}>מענק משויך: {grant.employer_name} — {grant.exempt_grant_amount} ₪ (מדווח)</p>)}
                    {grantRecords.filter(grant => !grant.employment_record_id
                      && grant.employment_start_date === employmentRecords[itemIndex].work_start_date
                      && grant.employment_end_date === employmentRecords[itemIndex].work_end_date).map(grant =>
                      <button type="button" key={grant.grant_id} disabled={grantRecords.some(row => row.employment_record_id === employmentRecords[itemIndex].employment_record_id) || !!linkingGrantId || grantSaving || employmentSaving || !!employmentEdit || !!grantEdit}
                        onClick={() => void confirmGrantLink(grant, employmentRecords[itemIndex])}>
                        שייך מענק לא מקושר: {grant.employer_name} — {grant.exempt_grant_amount} ₪
                      </button>)}
                  </>}
                  {index === 1 && grantRecords[itemIndex] && <small>{grantRecords[itemIndex].employment_record_id ? "משויך לתקופת העסקה" : "טרם שויך לתקופת העסקה"}</small>}
                </li>)}
              </ul>}
            </section>)}
        </div></>}
        {employmentEdit && supplement?.clientId === clientId && <form onSubmit={saveEmployment}>
          <h3>{employmentCreating ? "הוספת רשומת תעסוקה" : "תיקון רשומת תעסוקה"}</h3>
          <label>שם מעסיק <input required value={employmentEdit.employer_name} onChange={event => setEmploymentEdit(prev => prev && ({ ...prev, employer_name: event.target.value }))} /></label>
          <label>תאריך תחילה <HebrewDateInput required value={employmentEdit.work_start_date} onChange={value => setEmploymentEdit(prev => prev && ({ ...prev, work_start_date: value }))} /></label>
          <label>מועסק כיום <input type="checkbox" checked={employmentEdit.is_current} onChange={event => setEmploymentEdit(prev => prev && ({ ...prev, is_current: event.target.checked, work_end_date: event.target.checked ? null : prev.work_end_date }))} /></label>
          {!employmentEdit.is_current && <fieldset>
            <legend>התחשבנות פיצויים בסיום העסקה</legend>
            {!employmentCreating && grantRecords.some(grant => grant.employment_record_id === employmentEdit.employment_record_id) ? (
              <p>מצב מענק: {employmentEdit.exempt_grant_status === "requires_reconciliation" ? "נדרשת בדיקת כפילות מענקים — אין לשנות סטטוס עד לבירור" : "קיים מענק פטור משויך — יש לתקן את הנתון במענק הקיים"}</p>
            ) : <label>מצב מענק הפיצויים הפטור
              <select value={historicalGrantStatus} onChange={event => setHistoricalGrantStatus(event.target.value as ExemptGrantStatus)}>
                <option value="not_reviewed">טרם נבדק</option>
                <option value="none">לא התקבל מענק פטור</option>
                {employmentCreating && <option value="recorded">התקבל מענק פטור</option>}
              </select>
            </label>}
            {(employmentCreating && historicalGrantStatus === "recorded") && <>
              <label>מספר תיק ניכויים <input required value={historicalGrantFile} onChange={event => setHistoricalGrantFile(event.target.value)} /></label>
              <label>מועד קבלת מענק <HebrewDateInput required value={historicalGrantDate} onChange={setHistoricalGrantDate} /></label>
              <label>מענק פיצויים פטור מדווח <input required inputMode="decimal" value={historicalGrantAmount} onChange={event => setHistoricalGrantAmount(event.target.value)} /></label>
            </>}
            <p>זהו רישום עובדתי בלבד. שדות רצפים, מענקים חייבים ואסמכתאות יתווספו לאחר אישור חוזה הנתונים המקצועי.</p>
          </fieldset>}
          {!employmentEdit.is_current && <label>תאריך סיום <HebrewDateInput value={employmentEdit.work_end_date ?? ""} onChange={value => setEmploymentEdit(prev => prev && ({ ...prev, work_end_date: value || null }))} /></label>}
          <label>הערות <textarea value={employmentEdit.notes ?? ""} onChange={event => setEmploymentEdit(prev => prev && ({ ...prev, notes: event.target.value || null }))} /></label>
          {employmentError && <p role="alert">{employmentError}</p>}
          <button type="submit" disabled={employmentSaving || !employmentEdit.employer_name.trim() || (!employmentEdit.is_current && !employmentEdit.work_end_date)}>{employmentCreating ? "שמור רשומת תעסוקה חדשה" : "שמור תיקון תעסוקה"}</button>
          <button type="button" disabled={employmentSaving} onClick={() => { setEmploymentEdit(null); setEmploymentCreating(false); setEmploymentError(null); setError(null); }}>ביטול</button>
        </form>}
        {grantEdit && supplement?.clientId === clientId && <form onSubmit={saveGrant}>
          <h3>{grantCreating ? "הוספת מענק לתקופת העסקה" : "תיקון מענק היסטורי"}</h3>
          <label>שם מעסיק <input required value={grantEdit.employer_name ?? ""} onChange={e => setGrantEdit(prev => prev && ({ ...prev, employer_name: e.target.value }))} /></label>
          <label>מספר תיק ניכויים <input required value={grantEdit.employer_withholding_file_number ?? ""} onChange={e => setGrantEdit(prev => prev && ({ ...prev, employer_withholding_file_number: e.target.value }))} /></label>
          <label>תחילת העסקה <HebrewDateInput required value={grantEdit.employment_start_date} onChange={value => setGrantEdit(prev => prev && ({ ...prev, employment_start_date: value }))} /></label>
          <label>סיום העסקה <HebrewDateInput required value={grantEdit.employment_end_date} onChange={value => setGrantEdit(prev => prev && ({ ...prev, employment_end_date: value }))} /></label>
          <label>מועד קבלת מענק <HebrewDateInput required value={grantEdit.grant_receipt_date} onChange={value => setGrantEdit(prev => prev && ({ ...prev, grant_receipt_date: value }))} /></label>
          <label>סכום מענק פטור מדווח <input required inputMode="decimal" value={grantEdit.exempt_grant_amount ?? ""} onChange={e => setGrantEdit(prev => prev && ({ ...prev, exempt_grant_amount: e.target.value }))} /></label>
          {grantError && <p role="alert">{grantError}</p>}
          <button type="submit" disabled={grantSaving}>{grantCreating ? "שמור מענק חדש" : "שמור תיקון מענק"}</button>
          <button type="button" disabled={grantSaving} onClick={() => { setGrantEdit(null); setGrantCreating(false); setGrantCreatingForPeriod(null); setGrantError(null); setError(null); }}>ביטול</button>
        </form>}
      </section>}
      {step === "scenario" && <section>
        <h1>תכנון תרחישים</h1>
        <ScenarioDraftPanel clientId={clientId} products={products} initialSource={chosenComponent}
          onDirtyChange={onScenarioDirty}
          preferredScenarioId={chosenScenarioId}
          onScenarioSelected={scenarioId => {
            if (activeClient.current === clientId) setScenarioChoice({ clientId, scenarioId });
          }} />
      </section>}
      {step === "results" && <section>
        <h1>תוצאות והשוואה</h1>
        <ScenarioDraftPanel clientId={clientId} products={products} view="results"
          retirementAge={client.m01_case?.planned_retirement_age ?? null}
          preferredScenarioId={chosenScenarioId}
          onScenarioSelected={scenarioId => {
            if (activeClient.current === clientId) setScenarioChoice({ clientId, scenarioId });
          }} />
        <M12DraftReportPanel key={clientId} clientId={clientId} />
      </section>}
    </div>
  </main>;
}
