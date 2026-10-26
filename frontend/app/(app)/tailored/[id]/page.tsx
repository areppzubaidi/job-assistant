"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import ResumeView from "@/components/ResumeView";
import { Alert, Badge, Card, ErrorBox, Field, Loading, fmtDate, label, statusTone } from "@/components/ui";
import { api, ApiError, download } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import type { Change, ExportOut, Issue, PreviewOut, Tailored, VersionOut } from "@/lib/types";

function ChangeCard({ tid, c, locked, onChanged }: { tid: string; c: Change; locked: boolean; onChanged: () => void }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(c.final_text ?? c.revised_text);
  const [evidence, setEvidence] = useState("");
  const [issues, setIssues] = useState<Issue[]>([]);
  const act = useAction();
  const blocked = c.validator_status === "rejected";

  async function decide(decision: "accepted" | "rejected" | "pending") {
    const r = await act.run(() => api(`/tailored/${tid}/changes/${c.id}`, { method: "PATCH", json: { decision } }));
    if (r !== undefined) onChanged();
  }

  async function saveEdit() {
    setIssues([]);
    const r = await act.run(async () => {
      try {
        return await api(`/tailored/${tid}/changes/${c.id}`, {
          method: "PATCH",
          json: { decision: "edited", edited_text: text, asserted_evidence: evidence.trim() || undefined },
        });
      } catch (e) {
        if (e instanceof ApiError && e.status === 422 && typeof e.detail === "object" && e.detail && "issues" in e.detail) {
          setIssues((e.detail as { issues: Issue[] }).issues);
        }
        throw e;
      }
    });
    if (r !== undefined) {
      setEditing(false);
      setEvidence("");
      onChanged();
    }
  }

  return (
    <Card
      actions={
        <>
          <Badge tone={statusTone(c.validator_status)}>{c.validator_status === "passed" ? "check passed" : "blocked by check"}</Badge>
          <Badge tone={statusTone(c.user_decision)}>{c.user_decision}</Badge>
          {c.user_asserted && <Badge tone="warn">your asserted evidence</Badge>}
        </>
      }
    >
      <div className={`diff ${blocked ? "blocked" : ""}`}>
        <div>
          <div className="small muted">Your original bullet</div>
          {c.original_text}
        </div>
        <div className="after">
          <div className="small muted">Suggested</div>
          {c.revised_text}
        </div>
      </div>
      <p className="small muted" style={{ marginTop: ".5rem" }}>Why: {c.reason}</p>
      {c.issues.length > 0 && (
        <Alert tone="bad">
          <strong>Blocked because it adds things not in your profile:</strong>
          <ul style={{ margin: ".25rem 0 0 1.1rem", padding: 0 }}>{c.issues.map((i) => <li key={i.code + i.message}>{i.message}</li>)}</ul>
        </Alert>
      )}
      {c.warnings.map((w) => <Alert key={w} tone="warn">{w}</Alert>)}
      {c.final_text && c.user_decision === "edited" && <p className="small">Your text: “{c.final_text}”</p>}
      {c.asserted_evidence && <p className="small muted">Evidence you provided: {c.asserted_evidence}</p>}

      {editing && (
        <div className="stack" style={{ marginTop: ".5rem" }}>
          <Field label="Your wording"><textarea value={text} onChange={(e) => setText(e.target.value)} /></Field>
          {issues.length > 0 && (
            <Alert tone="warn">
              This wording adds claims not in your master profile: {issues.map((i) => i.message).join("; ")}. If they are true, say what supports them below. It will be marked as your asserted evidence.
            </Alert>
          )}
          <Field label="Evidence for any new claims (only if needed)">
            <input value={evidence} onChange={(e) => setEvidence(e.target.value)} placeholder="e.g. documented in my homelab notes" />
          </Field>
          <div className="row">
            <button className="primary" onClick={saveEdit} disabled={act.busy}>Use my wording</button>
            <button onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </div>
      )}
      <ErrorBox error={act.error} />
      {!locked && !editing && (
        <div className="row" style={{ marginTop: ".5rem" }}>
          <button className="primary small" disabled={blocked || act.busy || c.user_decision === "accepted"} onClick={() => decide("accepted")}>Accept</button>
          <button className="small" disabled={act.busy || c.user_decision === "rejected"} onClick={() => decide("rejected")}>Keep my original</button>
          <button className="small" disabled={act.busy} onClick={() => setEditing(true)}>Edit</button>
          {!blocked && c.user_decision !== "pending" && <button className="small" disabled={act.busy} onClick={() => decide("pending")}>Undo</button>}
        </div>
      )}
    </Card>
  );
}

export default function TailoredPage() {
  const { id } = useParams<{ id: string }>();
  const t = useLoad<Tailored>(() => api<Tailored>(`/tailored/${id}`), [id], (x) => x.status === "generating");
  const [ordering, setOrdering] = useState(true);
  const sig = t.data ? t.data.changes.map((c) => c.user_decision + (c.final_text ?? "")).join("|") + t.data.status : "";
  const preview = useLoad<PreviewOut | null>(
    () => (t.data && t.data.status !== "generating" && t.data.status !== "failed" ? api<PreviewOut>(`/tailored/${id}/preview?apply_ordering=${ordering}`) : Promise.resolve(null)),
    [id, sig, ordering],
  );
  const master = useLoad<VersionOut | null>(
    () => (t.data ? api<VersionOut>(`/profile/versions/${t.data.profile_version}`) : Promise.resolve(null)),
    [t.data?.profile_version],
  );
  const exports = useLoad(() => api<ExportOut[]>(`/tailored/${id}/exports`), [id, t.data?.status]);
  const approve = useAction();
  const exp = useAction();

  if (t.error instanceof ApiError && t.error.status === 404) return <Alert tone="bad">Not found. <Link href="/jobs">Back to jobs</Link></Alert>;
  if (t.loading || !t.data) return <Loading />;
  const d = t.data;
  const approved = d.status === "approved";

  async function onApprove() {
    const r = await approve.run(() => api<Tailored>(`/tailored/${id}/approve`, { method: "POST", json: { apply_ordering: ordering } }));
    if (r) {
      t.setData(r);
      void exports.reload();
    }
  }

  async function onExport(format: "docx" | "pdf") {
    const r = await exp.run(() => api<ExportOut>(`/tailored/${id}/exports`, { method: "POST", json: { format } }));
    if (r) {
      void exports.reload();
      await exp.run(() => download(`/exports/${r.id}/download`, r.filename));
    }
  }

  return (
    <div className="stack">
      <div>
        <p className="small"><Link href={`/jobs/${d.job_id}`}>← Back to the job</Link></p>
        <h1>Tailored resume</h1>
        <div className="row">
          <Badge tone={statusTone(d.status)}>{label(d.status)}</Badge>
          <span className="small muted">Built from master profile v{d.profile_version} · {fmtDate(d.created_at)}</span>
        </div>
      </div>

      {d.status === "generating" && <Alert tone="info">Generating suggestions…</Alert>}
      {d.status === "failed" && <Alert tone="bad">{d.error ?? "Generation failed"}. Go back to the job and try again.</Alert>}

      {(d.status === "in_review" || approved) && (
        <>
          <Alert tone="info">
            Review every suggestion. Suggestions can only reword and reorder what is already in your master profile. Anything that adds a number, tool, title or claim is blocked. Nothing is exported until you approve.
          </Alert>

          <div className="stack">
            {d.changes.length === 0 && <p className="muted">No rewording suggestions. Your bullets are already a good fit, or nothing safe could be improved.</p>}
            {d.changes.map((c) => <ChangeCard key={c.id} tid={id} c={c} locked={approved} onChanged={() => void t.reload()} />)}
          </div>

          <Card title={approved ? "Approved" : "Approve"}>
            {approved ? (
              <p>Approved {fmtDate(d.approved_at)}. This version is now locked.</p>
            ) : (
              <div className="stack">
                <label className="inline">
                  <input type="checkbox" checked={ordering} onChange={(e) => setOrdering(e.target.checked)} />
                  Also apply the suggested ordering of bullets and skills (no wording changes)
                </label>
                {d.pending > 0 ? <Alert tone="warn">{d.pending} suggestion(s) still need a decision.</Alert> : null}
                <ErrorBox error={approve.error} />
                <div>
                  <button className="primary" disabled={d.pending > 0 || approve.busy} onClick={onApprove}>{approve.busy ? "Approving…" : "Approve this resume"}</button>
                </div>
              </div>
            )}
          </Card>

          {approved && (
            <Card title="Export">
              <div className="stack">
                <div className="row">
                  <button className="primary" disabled={exp.busy} onClick={() => onExport("docx")}>Download DOCX</button>
                  <button disabled={exp.busy} onClick={() => onExport("pdf")}>Download PDF</button>
                </div>
                <ErrorBox error={exp.error} />
                {exports.data?.map((x) => (
                  <div key={x.id} className="row between small">
                    <span>{x.filename} · {Math.round(x.size_bytes / 1024)} KB · {fmtDate(x.created_at)}</span>
                    <span className="row">
                      <button className="small" onClick={() => void exp.run(() => download(`/exports/${x.id}/download`, x.filename))}>Download</button>
                      <button
                        className="danger small"
                        onClick={async () => {
                          await exp.run(() => api(`/exports/${x.id}`, { method: "DELETE" }));
                          void exports.reload();
                        }}
                      >
                        Delete
                      </button>
                    </span>
                  </div>
                ))}
              </div>
            </Card>
          )}

          <Card title="Side by side">
            <div className="grid2">
              <div>
                <h3>Your master profile (v{d.profile_version})</h3>
                <div className="resume">{master.data ? <ResumeView profile={master.data.profile} /> : <Loading />}</div>
              </div>
              <div>
                <h3>{approved ? "Approved resume" : "As it would be if approved now"}</h3>
                <div className="resume">
                  {preview.data && master.data ? <ResumeView profile={preview.data.profile} compareTo={master.data.profile} /> : <Loading />}
                </div>
                <p className="small muted">Highlighted bullets differ from your master profile.</p>
              </div>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
