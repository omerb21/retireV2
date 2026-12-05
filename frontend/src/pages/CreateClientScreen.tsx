import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import "./ClientListScreen.css";

import { ApiTransportError, createClient, importClientFromClearinghouse } from "../api/clientsApi";

interface FormState {
  fullName: string;
  idNumber: string;
}

const emptyFormState: FormState = {
  fullName: "",
  idNumber: ""
};

function getSubmitErrorMessage(error: unknown): string {
  if (error instanceof ApiTransportError) {
    const body = error.body as {detail?: unknown} | null;
    const detail = body?.detail;
    if (detail && typeof detail === "object" && "message" in detail
        && typeof detail.message === "string") return detail.message;
    if (Array.isArray(detail)) {
      const messages = detail.map(item =>
        item && typeof item.msg === "string" ? item.msg : "").filter(Boolean);
      if (messages.length) return messages.join(". ");
    }
    return "לא ניתן להשלים פתיחת תיק מקובץ. יש לבדוק את התאמת המסלקה ופרטי הלקוח.";
  }
  return error instanceof Error ? error.message : "לא ניתן ליצור את הלקוח.";
}

export function CreateClientScreen() {
  const navigate = useNavigate();
  const [formState, setFormState] = useState<FormState>(emptyFormState);
  const [validationMessage, setValidationMessage] = useState<string | null>(null);
  const [submitErrorMessage, setSubmitErrorMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [importMessage, setImportMessage] = useState<string | null>(null);

  async function handleImport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSubmitting || !files.length) return;
    setIsSubmitting(true);
    setImportMessage(null);
    try {
      const uploadStartedAt = performance.now();
      const result = await importClientFromClearinghouse(files);
      const responseAt = performance.now();
      const exceptions = result.import.diagnostics.flatMap(row =>
        row.diagnostics.filter(item => {
          if (!item || typeof item !== "object") return false;
          const diagnostic = item as { unresolved?: unknown; code?: unknown };
          return diagnostic.unresolved === true
            || ["unmapped_layer", "ambiguous_field"].includes(String(diagnostic.code ?? ""));
        }).map(() => row.filename));
      navigate(`/clients/${result.client.client_id}/workspace?step=portfolio`, {
        state: {
          importSummary: {
            fileCount: result.import.file_count, productCount: result.import.product_count,
            exceptionFiles: Array.from(new Set(exceptions)),
            timings: result.timings_ms,
            browserTransportMs: Math.round((responseAt - uploadStartedAt) * 100) / 100,
            navigationStartedAt: uploadStartedAt,
          },
        },
      });
    } catch (error) {
      setImportMessage(getSubmitErrorMessage(error));
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidationMessage(null);
    setSubmitErrorMessage(null);

    const fullName = formState.fullName.trim();
    const idNumber = formState.idNumber.trim();

    if (fullName.length === 0) {
      setValidationMessage("יש להזין שם לקוח.");
      return;
    }

    if (idNumber.length === 0) {
      setValidationMessage("יש להזין מספר זהות.");
      return;
    }

    setIsSubmitting(true);

    try {
      const createdClient = await createClient({
        full_name: fullName,
        id_number: idNumber,
        birth_date: null
      });

      navigate(`/clients/${createdClient.client_id}/workspace?step=client`, {
        state: { clientName: createdClient.full_name }
      });
    } catch (error) {
      setSubmitErrorMessage(getSubmitErrorMessage(error));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <section dir="rtl" className="client-create">
      <header className="client-create__header"><h2>פתיחת תיק חדש</h2><Link to="/clients">חזרה לרשימת הלקוחות</Link></header>
      <div className="client-create__options"><details open className="client-create__option">
        <summary>פתיחת תיק מקובצי מסלקה</summary>
        <summary>פתיחת תיק מקובץ מסלקה</summary>
        <p>הקבצים ייבדקו לפני יצירת תיק. אם הזהות אינה חד-משמעית, לא ייווצר תיק ולא תיקלט יתרה.</p>
        <form onSubmit={handleImport}>
          <label>בחירת קובצי מסלקה (XML)
            <input type="file" accept=".xml,.dat" multiple disabled={isSubmitting} aria-label="בחר קובצי מסלקה"
              onChange={event => setFiles(Array.from(event.target.files ?? []))}/>
          </label>
          <p>{files.length ? `נבחרו ${files.length} קבצים` : "לא נבחרו קבצים"}</p>
          <button type="submit" disabled={isSubmitting || !files.length}>{isSubmitting ? "בודק וקולט..." : "פתח תיק וקלוט את המוצרים"}</button>
        </form>
        {importMessage && <p role="alert">{importMessage}</p>}
      </details>
      <section className="client-create__option" aria-label="פתיחה ידנית">
      <h3>פתיחה ידנית</h3>
      <form onSubmit={handleSubmit}>
        <p>
          <label htmlFor="fullName">
            שם הלקוח
            <input
              id="fullName"
              name="fullName"
              type="text"
              value={formState.fullName}
              onChange={(event) => setFormState((current) => ({ ...current, fullName: event.target.value }))}
            />
          </label>
        </p>
        <p>
          <label htmlFor="idNumber">
            מספר זהות
            <input
              id="idNumber"
              name="idNumber"
              type="text"
              value={formState.idNumber}
              onChange={(event) => setFormState((current) => ({ ...current, idNumber: event.target.value }))}
            />
          </label>
        </p>
        {validationMessage ? <p>{validationMessage}</p> : null}
        {submitErrorMessage ? (
          <>
            <p>לא ניתן ליצור את הלקוח.</p>
            <pre>{submitErrorMessage}</pre>
          </>
        ) : null}
        <p>
          <button type="submit" disabled={isSubmitting}>
            {isSubmitting ? "שומר לקוח..." : "שמירת לקוח"}
          </button>
        </p>
      </form>
      </section></div>
    </section>
  );
}
