import { afterEach, expect, it, vi } from "vitest";
import { downloadM12DraftPdf, loadM12Draft } from "./m12DraftReportApi";

const net=vi.hoisted(()=>({fetch:vi.fn(),url:vi.fn((path:string)=>path)}));
vi.mock("./apiBase",()=>({apiFetch:net.fetch,buildApiUrl:net.url}));
const hash="4".repeat(64);
const preview={
  document_kind:"M12_FIRST_STAGE_DRAFT", draft:true, client:{name:"בדיקה"},
  cashflow_results:null, calculation_traceability:"not_established", preview_fingerprint:hash,
};
afterEach(()=>vi.clearAllMocks());

it("uses the accepted no-month preview token for download and reports a changed preview",async()=>{
  net.fetch.mockResolvedValueOnce(new Response(JSON.stringify(preview)));
  const draft=await loadM12Draft(19);
  expect(draft.preview_fingerprint).toBe(hash);
  net.fetch.mockResolvedValueOnce(new Response(null,{status:409}));
  await expect(downloadM12DraftPdf(19,undefined,draft.preview_fingerprint)).rejects.toThrow("יש להפיק את הטיוטה מחדש");
  expect(net.url).toHaveBeenLastCalledWith("/clients/19/m12-draft/pdf?expected_fingerprint="+hash);
});

it("does not issue an unbound PDF download or accept a preview without token",async()=>{
  await expect(downloadM12DraftPdf(19)).rejects.toThrow("יש להפיק טיוטה");
  expect(net.fetch).not.toHaveBeenCalled();
  net.fetch.mockResolvedValueOnce(new Response(JSON.stringify({...preview,preview_fingerprint:null})));
  await expect(loadM12Draft(19)).rejects.toThrow("לא ניתן לאמת");
});

it("retains the month and checks it separately from the preview token",async()=>{
  net.fetch.mockResolvedValueOnce(new Response(JSON.stringify({...preview,gross_month:{month:"2027-11",state:"PARTIAL_MONTH",gross_ils:null}})));
  const draft=await loadM12Draft(19,undefined,"2027-11");
  net.fetch.mockResolvedValueOnce(new Response("x".repeat(620),{headers:{"Content-Type":"application/pdf"}}));
  expect((await downloadM12DraftPdf(19,"2027-11",draft.preview_fingerprint)).size).toBe(620);
  const path=net.url.mock.calls[net.url.mock.calls.length-1]?.[0]??"";
  const query=new URLSearchParams(path.split("?")[1]);
  expect(query.get("month")).toBe("2027-11");
  expect(query.get("expected_fingerprint")).toBe(hash);
});
