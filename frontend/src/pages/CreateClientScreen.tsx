import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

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
    return JSON.stringify(error.body, null, 2);
  }

  if (error instanceof Error) {
    return error.message;
  }

  return "לא ניתן ליצור את הלקוח.";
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
      const result = await importClientFromClearinghouse(files);
      navigate(`/clients/${result.client.client_id}/workspace?step=portfolio`, {
        state: { clientName: result.client.full_name },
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
    <section>
      <h2>פתיחת תיק לקוח</h2>
      <details open>
        <summary>פתיחת תיק מקובץ מסלקה</summary>
        <p>הקבצים ייבדקו לפני יצירת תיק. אם הזהות אינה חד-משמעית, לא ייווצר תיק ולא תיקלט יתרה.</p>
        <form onSubmit={handleImport}>
          <label>קובצי מסלקה (XML)
            <input type="file" accept=".xml,.dat" multiple required disabled={isSubmitting}
              onChange={event => setFiles(Array.from(event.target.files ?? []))}/>
          </label>
          <p>{files.length ? `נבחרו ${files.length} קבצים` : "לא נבחרו קבצים"}</p>
          <button type="submit" disabled={isSubmitting || !files.length}>{isSubmitting ? "בודק וקולט..." : "פתח תיק וקלוט את המוצרים"}</button>
        </form>
        {importMessage && <p role="alert">{importMessage}</p>}
      </details>
      <h3>פתיחה ידנית</h3>
      <p>
        <Link to="/clients">ביטול וחזרה לרשימה</Link>
      </p>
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
    </section>
  );
}
