"use client";
import { useEffect, useState } from "react";
import { Alert, Badge, Card, ErrorBox, Field, Loading, fmtDate, label, statusTone } from "@/components/ui";
import { api, ApiError, download } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import type { DocIssue, DocOut } from "@/lib/types";

const NAMES = { cover_letter: "Cover letter", recruiter_message: "Recruiter message" } as const;

function Editor({ doc, onChanged }: { doc: DocOut; onChanged: () => void }) {
  const [text, setText] = useState(doc.text ?? "");
  const [evidence, setEvidence] = useState("");
  const [issues, setIssues] = useState<DocIssue[]>([]);
  const act = useAction();
  const locked = doc.status === "approved";

  useEffect(() => setText(doc.text ?? ""), [doc.id, doc.text]);

  async function save() {
    setIssues([]);
    const r = await act.run(async () => {
      try {
        return await api<DocOut>(`/documents/${doc.id}`, { method: "PUT", json: { text, asserted_evidence: evidence.trim() || undefined } });
      } catch (e) {
        if (e instanceof ApiError && e.status === 422 && typeof e.detail === "object" && e.detail && "issues" in e.detail) {
          setIssues((e.detail as { issues: DocIssue[] }).issues);
        }
        throw e;
      }
    });
    if (r) onChanged();
  }

  async function post(path: string) {
    const r = await act.run(() => api<DocOut>(`/documents/${doc.id}/${path}`, { method: "POST" }));
    if (r) onChanged();
  }

  return (
    <div className="stack">
      <div className="row">
        <strong>{NAMES[doc.kind]}</strong>
        <Badge tone={statusTone(doc.status)}>{label(doc.status)}</Badge>
        <span className="small muted">from master profile v{doc.profile_version} · {fmtDate(doc.created_at)}</span>
      </div>
      {doc.status === "generating" && <Alert tone="info">Writing a draft…</Alert>}
      {doc.status === "failed" && <Alert tone="bad">{doc.error ?? "Generation failed"}</Alert>}
      {doc.status !== "generating" && doc.status !== "failed" && (
        <>
          {doc.issues.length > 0 && (
            <Alert tone="bad">
              <strong>Claims that are not in your profile or the job posting:</strong>
              <ul style={{ margin: ".25rem 0 0 1.1rem", padding: 0 }}>{doc.issues.map((i) => <li key={i.code + i.message}>{i.message}</li>)}</ul>
              {doc.user_asserted ? <p className="small">You stated your evidence: {doc.asserted_evidence}</p> : <p className="small">Remove them, or say what supports them, before approving.</p>}
            </Alert>
          )}
          {doc.warnings.map((w) => <Alert key={w} tone="warn">{w}</Alert>)}
          <textarea value={text} disabled={locked} onChange={(e) => setText(e.target.value)} style={{ minHeight: "16rem" }} />
          {issues.length > 0 && (
            <Alert tone="warn">
              Your edit still adds: {issues.map((i) => i.message).join("; ")}. If it is true, say what supports it below.
            </Alert>
          )}
          {!locked && (
            <Field label="Evidence for any claim that is not in your profile (only if needed)">
              <input value={evidence} onChange={(e) => setEvidence(e.target.value)} placeholder="e.g. led the 2022 migration at my previous employer" />
            </Field>
          )}
          <ErrorBox error={act.error} />
          <div className="row">
            {!locked && <button onClick={save} disabled={act.busy || text.trim() === (doc.text ?? "").trim() && !evidence}>Save edits</button>}
            {!locked && <button className="primary" onClick={() => post("approve")} disabled={act.busy || (doc.issues.length > 0 && !doc.asserted_evidence)}>Approve</button>}
            {locked && <button onClick={() => post("reopen")} disabled={act.busy}>Reopen to edit</button>}
            {locked && <button className="primary" onClick={() => void act.run(() => download(`/documents/${doc.id}/download?format=docx`, `${doc.kind}.docx`))}>Download DOCX</button>}
            {locked && <button onClick={() => void act.run(() => download(`/documents/${doc.id}/download?format=pdf`, `${doc.kind}.pdf`))}>Download PDF</button>}
            <button className="danger small" onClick={async () => { if (window.confirm("Delete this draft?")) { await act.run(() => api(`/documents/${doc.id}`, { method: "DELETE" })); onChanged(); } }}>Delete</button>
          </div>
        </>
      )}
    </div>
  );
}

export default function DocsCard({ jobId }: { jobId: string }) {
  const docs = useLoad(() => api<DocOut[]>(`/jobs/${jobId}/documents`), [jobId], (list) => list.some((d) => d.status === "generating"));
  const [open, setOpen] = useState<string | null>(null);
  const gen = useAction();

  async function generate(kind: DocOut["kind"]) {
    const d = await gen.run(() => api<DocOut>(`/jobs/${jobId}/documents`, { method: "POST", json: { kind } }));
    if (d) {
      setOpen(d.id);
      await docs.reload();
      // keep polling while it generates
      const poll = async () => {
        const list = await docs.reload();
        if (list?.some((x) => x.status === "generating")) setTimeout(poll, 1500);
      };
      void poll();
    }
  }

  return (
    <Card title="Cover letter and recruiter message">
      <div className="stack">
        <p className="muted small">
          Drafts use only what is in your master profile and the job posting, and describe homelab or training work as exactly that. A check blocks invented numbers, tools, titles and leadership claims. You review and approve before you can download.
        </p>
        <div className="row">
          <button className="primary" disabled={gen.busy} onClick={() => generate("cover_letter")}>Draft a cover letter</button>
          <button disabled={gen.busy} onClick={() => generate("recruiter_message")}>Draft a recruiter message</button>
        </div>
        <ErrorBox error={gen.error} />
        {docs.loading ? <Loading /> : docs.data?.map((d) => (
          <div key={d.id} className="card flat">
            <div className="row between">
              <span>{NAMES[d.kind]} · {fmtDate(d.created_at)} <Badge tone={statusTone(d.status)}>{label(d.status)}</Badge></span>
              <button className="small" onClick={() => setOpen(open === d.id ? null : d.id)}>{open === d.id ? "Close" : "Open"}</button>
            </div>
            {open === d.id && <div style={{ marginTop: ".5rem" }}><Editor doc={d} onChanged={() => void docs.reload()} /></div>}
          </div>
        ))}
      </div>
    </Card>
  );
}
