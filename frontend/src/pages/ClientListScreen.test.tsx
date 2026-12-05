import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ClientListScreen } from "./ClientListScreen";

function mockJsonResponse(body: unknown) {
  return {
    ok: true,
    status: 200,
    statusText: "OK",
    headers: {
      get: () => "application/json",
    },
    json: async () => body,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ClientListScreen", () => {
  it("shows יצירת לקוח in the empty state", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(mockJsonResponse([])));

    render(
      <MemoryRouter>
        <ClientListScreen />
      </MemoryRouter>,
    );

    expect(await screen.findByText("טרם נוצרו לקוחות")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "יצירת לקוח" })).toHaveAttribute("href", "/clients/new");
  });

  it("shows יצירת לקוח when clients exist", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        mockJsonResponse([
          {
            client_id: 1,
            full_name: "Jane Doe",
            id_number: "001234567",
            birth_date: "1970-01-01",
            file_status: "file_created",
            professional_identification_status: "professionally_identified",
          },
        ]),
      ),
    );

    render(
      <MemoryRouter>
        <ClientListScreen />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Jane Doe")).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "מצב תיק" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "זיהוי מקצועי" })).toBeInTheDocument();
    const clientRow = screen.getByText("Jane Doe").closest("tr");
    expect(clientRow).not.toBeNull();
    expect(within(clientRow!).getByText("התיק נוצר")).toBeInTheDocument();
    expect(within(clientRow!).getByText("זוהה מקצועית")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "פתיחת תיק חדש" })).toHaveAttribute("href", "/clients/new");
  });

  it("filters compact rows by name and status without changing customer identity", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(mockJsonResponse([
      {client_id: 1, full_name: "לקוח ראשון", id_number: "001234567",
       birth_date: "1960-01-02", file_status: "file_created",
       professional_identification_status: "professionally_identified"},
      {client_id: 2, full_name: "לקוח שני", id_number: "111222333",
       birth_date: null, file_status: "draft",
       professional_identification_status: "identification_incomplete"},
    ])));
    render(<MemoryRouter><ClientListScreen /></MemoryRouter>);
    expect(await screen.findByText("לקוח ראשון")).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(3);
    fireEvent.change(screen.getByRole("searchbox", {name: "חיפוש לפי שם או מספר זהות"}),
      {target: {value: "111222333"}});
    expect(screen.getAllByRole("row")).toHaveLength(2);
    expect(screen.queryByText("לקוח ראשון")).toBeNull();
    expect(screen.getByText("לקוח שני")).toBeInTheDocument();
  });

  it("shows an error instead of crashing when the client list response is not an array", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(mockJsonResponse({ clients: [] })));

    render(
      <MemoryRouter>
        <ClientListScreen />
      </MemoryRouter>,
    );

    expect(await screen.findByText("לא ניתן לטעון את רשימת הלקוחות.")).toBeInTheDocument();
    expect(await screen.findByText("Unexpected clients response shape.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "יצירת לקוח" })).toHaveAttribute("href", "/clients/new");
  });
});
