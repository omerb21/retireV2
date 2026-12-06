import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { ApiTransportError, type ClientListItem, getClients } from "../api/clientsApi";
import { heLabel } from "../i18n/he";
import { formatIsoDate } from "../utils/dateFormat";
import "./ClientListScreen.css";

function getErrorMessage(error: unknown): string {
  if (error instanceof ApiTransportError) {
    return `הבקשה נכשלה: ${error.status} ${error.statusText}`.trim();
  }

  if (error instanceof Error) {
    return error.message;
  }

  return "לא ניתן לטעון את רשימת הלקוחות.";
}

export function ClientListScreen() {
  const [clients, setClients] = useState<ClientListItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    let isActive = true;

    async function loadClients() {
      try {
        const nextClients = await getClients();
        if (!isActive) {
          return;
        }
        setClients(nextClients);
        setErrorMessage(null);
      } catch (error) {
        if (!isActive) {
          return;
        }
        setErrorMessage(getErrorMessage(error));
      } finally {
        if (isActive) {
          setIsLoading(false);
        }
      }
    }

    void loadClients();

    return () => {
      isActive = false;
    };
  }, []);

  if (isLoading) {
    return <section><h2>רשימת לקוחות</h2><p>טוען לקוחות...</p></section>;
  }

  if (errorMessage !== null) {
    return (
      <section>
        <h2>רשימת לקוחות</h2>
        <p>לא ניתן לטעון את רשימת הלקוחות.</p>
        <p>{errorMessage}</p>
        <p>
          <Link to="/clients/new">יצירת לקוח</Link>
        </p>
      </section>
    );
  }

  if (clients.length === 0) {
    return (
      <section>
        <h2>רשימת לקוחות</h2>
        <p>טרם נוצרו לקוחות</p>
        <p>
          <Link to="/clients/new">יצירת לקוח</Link>
        </p>
      </section>
    );
  }

  const statuses = Array.from(new Set(clients.map(client => client.file_status)));
  const needle = query.trim().toLocaleLowerCase("he-IL");
  const visible = clients.filter(client => (
    (statusFilter === "all" || client.file_status === statusFilter)
    && (!needle || [client.full_name, client.id_number].some(value =>
      (value ?? "").toLocaleLowerCase("he-IL").includes(needle)))
  ));
  return (
    <section dir="rtl" className="client-directory">
      <header className="client-directory__header">
        <h2>רשימת לקוחות</h2>
        <Link className="client-directory__new" to="/clients/new">פתיחת תיק חדש</Link>
      </header>
      <div className="client-directory__filters">
        <label>חיפוש לפי שם או מספר זהות
          <input type="search" value={query} onChange={event => setQuery(event.target.value)}
            placeholder="שם לקוח או מספר זהות" />
        </label>
        <label>מצב תיק
          <select value={statusFilter} onChange={event => setStatusFilter(event.target.value)}>
            <option value="all">כל התיקים</option>
            {statuses.map(status => <option value={status} key={status}>{heLabel(status)}</option>)}
          </select>
        </label>
        <span role="status">{visible.length} מתוך {clients.length} לקוחות</span>
      </div>
      <div className="client-directory__scroll" role="region" tabIndex={0} aria-label="טבלת לקוחות">
        <table>
          <thead><tr><th scope="col">שם לקוח</th><th scope="col">מספר זהות</th>
            <th scope="col">תאריך לידה</th><th scope="col">מצב תיק</th>
            <th scope="col">זיהוי מקצועי</th><th scope="col">פעולה</th></tr></thead>
          <tbody>{visible.map(client => <tr key={client.client_id}>
            <th scope="row"><Link to={`/clients/${client.client_id}/workspace`}>{client.full_name}</Link></th>
            <td><bdi>{client.id_number || "לא נמסר"}</bdi></td>
            <td><bdi>{client.birth_date ? formatIsoDate(client.birth_date) : "לא נמסר"}</bdi></td>
            <td>{heLabel(client.file_status)}</td>
            <td>{heLabel(client.professional_identification_status)}</td>
            <td><Link className="client-directory__open" to={`/clients/${client.client_id}/workspace`}>פתח תיק</Link></td>
          </tr>)}
          {!visible.length && <tr><td colSpan={6}>לא נמצאו לקוחות התואמים לסינון.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
