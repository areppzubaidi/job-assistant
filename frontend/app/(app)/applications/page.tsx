"use client";
import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Card, ErrorBox, Field, Loading, bandTone, fmtDate, label } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import { STAGES, type ApplicationOut, type Reminder, type Stage, type Summary } from "@/lib/types";

function AppCard({ a, onChanged }: { a: ApplicationOut; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    follow_up_at: a.follow_up_at ?? "", contact_name: a.contact_name ?? "", contact_email: a.contact_email ?? "",
    notes: a.notes ?? "", outcome: a.outcome ?? "", applied_at: a.applied_at ?? "",
  });
  const act = useAction();

  async function move(stage: Stage) {
    const r = await act.run(() => api(`/applications/${a.id}`, { method: "PATCH", json: { stage } }));
    if (r !== undefined) onChanged();
  }
  async function save() {
    const r = await act.run(() =>
      api(`/applications/${a.id}`, {
        method: "PATCH",
        json: {
          follow_up_at: form.follow_up_at || null, contact_name: form.contact_name || null,
          contact_email: form.contact_email || null, notes: form.notes || null,
          outcome: form.outcome || null, applied_at: form.applied_at || null,
        },
      }),
    );
    if (r !== undefined) {
      setOpen(false);
      onChanged();
    }
  }
  async function remove() {
    if (!window.confirm("Stop tracking this job? The job itself is kept.")) return;
    await act.run(() => api(`/applications/${a.id}`, { method: "DELETE" }));
    onChanged();
  }

  return (
    <div className="card">
      <Link href={`/jobs/${a.job.id}`}><strong>{a.job.title ?? "Untitled job"}</strong></Link>
      <div className="small muted">{a.job.company}</div>
      <div className="row" style={{ margin: ".3rem 0" }}>
        {a.latest_match && <Badge tone={bandTone(a.latest_match.band)}>{a.latest_match.overall_score ?? "n/a"}%</Badge>}
        {a.follow_up_at && <Badge tone="info">follow up {fmtDate(a.follow_up_at)}</Badge>}
        {a.applied_at && <Badge>applied {fmtDate(a.applied_at)}</Badge>}
      </div>
      <select value={a.stage} onChange={(e) => move(e.target.value as Stage)} disabled={act.busy} aria-label="Stage">
        {STAGES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
      </select>
      <ErrorBox error={act.error} />
      <div className="row" style={{ marginTop: ".4rem" }}>
        <button className="small" onClick={() => setOpen(!open)}>{open ? "Close" : "Details"}</button>
      </div>
      {open && (
        <div className="stack" style={{ marginTop: ".5rem" }}>
          <Field label="Applied on"><input type="date" value={form.applied_at} onChange={(e) => setForm({ ...form, applied_at: e.target.value })} /></Field>
          <Field label="Follow up on"><input type="date" value={form.follow_up_at} onChange={(e) => setForm({ ...form, follow_up_at: e.target.value })} /></Field>
          <Field label="Contact name"><input value={form.contact_name} onChange={(e) => setForm({ ...form, contact_name: e.target.value })} /></Field>
          <Field label="Contact email"><input type="email" value={form.contact_email} onChange={(e) => setForm({ ...form, contact_email: e.target.value })} /></Field>
          <Field label="Outcome"><input value={form.outcome} onChange={(e) => setForm({ ...form, outcome: e.target.value })} /></Field>
          <Field label="Notes"><textarea value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          <div className="row">
            <button className="primary small" onClick={save} disabled={act.busy}>Save</button>
            <button className="danger small" onClick={remove} disabled={act.busy}>Stop tracking</button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ApplicationsPage() {
  const apps = useLoad(() => api<ApplicationOut[]>("/applications"), []);
  const summary = useLoad(() => api<Summary>("/applications/summary"), []);
  const reminders = useLoad(() => api<Reminder[]>("/applications/reminders?within_days=14"), []);
  const [showEmpty, setShowEmpty] = useState(false);

  const reloadAll = () => {
    void apps.reload();
    void summary.reload();
    void reminders.reload();
  };

  return (
    <div className="stack">
      <div className="row between">
        <div>
          <h1>Applications</h1>
          <p className="muted">Track where each job stands. Moving to “ready to apply” needs an approved tailored resume.</p>
        </div>
        <label className="inline small">
          <input type="checkbox" checked={showEmpty} onChange={(e) => setShowEmpty(e.target.checked)} /> Show empty stages
        </label>
      </div>

      <ErrorBox error={apps.error} />
      {reminders.data && reminders.data.length > 0 && (
        <Alert tone="warn">
          <strong>Follow-ups due:</strong>{" "}
          {reminders.data.map((r) => (
            <span key={r.id} style={{ marginRight: 12 }}>
              {r.job_title ?? "Untitled"} ({r.overdue ? `${-r.days_until}d overdue` : r.days_until === 0 ? "today" : `in ${r.days_until}d`})
            </span>
          ))}
        </Alert>
      )}

      {apps.loading ? (
        <Loading />
      ) : apps.data && apps.data.length === 0 ? (
        <Card><p className="muted">Nothing tracked yet. Open a job and choose “Track this job”.</p></Card>
      ) : (
        <div className="board">
          {STAGES.filter((s) => showEmpty || (summary.data?.by_stage[s] ?? 0) > 0).map((s) => (
            <div key={s} className="col">
              <h3><span>{label(s)}</span><Badge>{summary.data?.by_stage[s] ?? 0}</Badge></h3>
              {apps.data?.filter((a) => a.stage === s).map((a) => <AppCard key={a.id} a={a} onChanged={reloadAll} />)}
            </div>
          ))}
        </div>
      )}
      <p className="small muted">The app never submits applications or contacts anyone. It only records what you do.</p>
    </div>
  );
}
