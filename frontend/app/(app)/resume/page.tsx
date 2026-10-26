"use client";
import { useEffect, useRef, useState } from "react";
import ProfileEditor, { missingEvidence } from "@/components/ProfileEditor";
import ResumeView from "@/components/ResumeView";
import { Alert, Badge, Card, ErrorBox, Loading, fmtDate, statusTone } from "@/components/ui";
import { api, apiOrNull } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import type { ProfileData, UploadOut, VersionOut } from "@/lib/types";

export default function ResumePage() {
  const current = useLoad(() => apiOrNull<VersionOut>("/profile/current"), []);
  const uploads = useLoad(() => api<UploadOut[]>("/resumes"), []);
  const [activeId, setActiveId] = useState<string | null>(null);
  const active = useLoad<UploadOut | null>(
    () => (activeId ? api<UploadOut>(`/resumes/${activeId}`) : Promise.resolve(null)),
    [activeId],
    (u) => !!u && (u.status === "uploaded" || u.status === "parsing"),
  );
  const [draft, setDraft] = useState<ProfileData | null>(null);
  const [sourceId, setSourceId] = useState<string | null>(null);
  const [saved, setSaved] = useState<number | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const up = useAction();
  const save = useAction();
  const del = useAction();

  useEffect(() => {
    const u = active.data;
    if (u && u.status === "parsed" && u.parsed && u.id !== sourceId && draft === null) {
      setDraft(u.parsed);
      setSourceId(u.id);
      void uploads.reload();
    }
    if (u && u.status === "failed") void uploads.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active.data]);

  async function onUpload() {
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const r = await up.run(() => api<UploadOut>("/resumes", { method: "POST", body: form }));
    if (r) {
      setDraft(null);
      setSaved(null);
      setActiveId(r.id);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function confirm() {
    if (!draft) return;
    const v = await save.run(() => api<VersionOut>("/profile/versions", { method: "POST", json: { profile: draft, source_upload_id: sourceId } }));
    if (v) {
      setSaved(v.version);
      setDraft(null);
      setSourceId(null);
      setActiveId(null);
      void current.reload();
    }
  }

  const missing = draft ? missingEvidence(draft) : [];
  const parsing = active.data && (active.data.status === "uploaded" || active.data.status === "parsing");

  return (
    <div className="stack">
      <div>
        <h1>Resume</h1>
        <p className="muted">
          Your confirmed master profile is the only source of truth. Nothing is tailored, scored or exported from anything you have not reviewed here.
        </p>
      </div>

      {saved !== null && <Alert tone="ok">Master profile saved as version {saved}.</Alert>}

      {draft ? (
        <div className="stack">
          <Card
            title="Review and confirm"
            actions={
              <>
                <button onClick={() => { setDraft(null); setSourceId(null); }}>Discard</button>
                <button className="primary" disabled={save.busy || missing.length > 0} onClick={confirm}>
                  {save.busy ? "Saving…" : "Confirm as master profile"}
                </button>
              </>
            }
          >
            <p className="muted small">Check every field against your original resume. Fix parsing mistakes and set an evidence type everywhere.</p>
            <ErrorBox error={save.error} />
          </Card>
          <ProfileEditor value={draft} onChange={setDraft} />
        </div>
      ) : (
        <>
          <Card title="Upload a resume (PDF or DOCX)">
            <div className="row">
              <input ref={fileRef} type="file" accept=".pdf,.docx" style={{ maxWidth: 360 }} />
              <button className="primary" onClick={onUpload} disabled={up.busy}>{up.busy ? "Uploading…" : "Upload and parse"}</button>
            </div>
            <p className="muted small">Scanned (image-only) PDFs are not supported. Max 5 MB.</p>
            <ErrorBox error={up.error} />
            {parsing && <Alert tone="info">Parsing your resume…</Alert>}
            {active.data?.status === "failed" && <Alert tone="bad">{active.data.error ?? "Parsing failed"}</Alert>}
          </Card>

          <Card
            title="Current master profile"
            actions={
              current.data && (
                <button onClick={() => { setDraft(current.data!.profile); setSourceId(current.data!.source_upload_id); setSaved(null); }}>
                  Edit (creates a new version)
                </button>
              )
            }
          >
            {current.loading ? (
              <Loading />
            ) : current.data ? (
              <div className="stack">
                <p className="muted small">Version {current.data.version}, confirmed {fmtDate(current.data.confirmed_at)}</p>
                <div className="resume"><ResumeView profile={current.data.profile} /></div>
              </div>
            ) : (
              <p className="muted">No confirmed profile yet. Upload a resume to start.</p>
            )}
          </Card>

          <Card title="Uploaded files">
            <ErrorBox error={uploads.error || del.error} />
            {uploads.data?.length ? (
              <div className="stack">
                {uploads.data.map((u) => (
                  <div key={u.id} className="row between">
                    <div>
                      {u.filename} <Badge tone={statusTone(u.status)}>{u.status}</Badge>
                      <div className="small muted">{fmtDate(u.created_at)}</div>
                    </div>
                    <div className="row">
                      {u.status === "parsed" && u.parsed && (
                        <button className="small" onClick={() => { setDraft(u.parsed); setSourceId(u.id); setSaved(null); }}>Review</button>
                      )}
                      <button
                        className="danger small"
                        disabled={del.busy}
                        onClick={async () => {
                          if (!window.confirm("Delete this uploaded file? Your confirmed profile is kept.")) return;
                          await del.run(() => api(`/resumes/${u.id}`, { method: "DELETE" }));
                          void uploads.reload();
                        }}
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="muted">No uploads.</p>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
