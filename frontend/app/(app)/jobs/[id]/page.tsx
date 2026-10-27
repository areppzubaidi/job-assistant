"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import DocsCard from "@/components/DocsCard";
import MatchReport from "@/components/MatchReport";
import { Alert, Badge, Card, ErrorBox, Field, Loading, bandTone, fmtDate, label, statusTone } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import {
  CATEGORIES,
  STAGES,
  type ApplicationOut,
  type Category,
  type JobOut,
  type Kind,
  type MatchOut,
  type MatchSummary,
  type Stage,
  type Tailored,
  type TailoredSummary,
  type WorkArrangement,
} from "@/lib/types";

interface ReqDraft {
  id?: string;
  text: string;
  kind: Kind;
  category: Category;
  normalized_skill: string;
  min_years: string;
}
interface MetaDraft {
  title: string;
  company: string;
  location: string;
  country: string;
  work_arrangement: string;
  years_required: string;
}

export default function JobDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const job = useLoad<JobOut>(() => api<JobOut>(`/jobs/${id}`), [id], (j) => j.status === "uploaded" || j.status === "extracting");
  const matches = useLoad(() => api<MatchSummary[]>(`/jobs/${id}/matches`), [id]);
  const tailored = useLoad(() => api<TailoredSummary[]>(`/jobs/${id}/tailored`), [id]);
  const apps = useLoad(() => api<ApplicationOut[]>("/applications"), []);

  const [meta, setMeta] = useState<MetaDraft | null>(null);
  const [reqs, setReqs] = useState<ReqDraft[] | null>(null);
  const [shown, setShown] = useState<MatchOut | null>(null);
  const [verified, setVerified] = useState<string | null>(null);
  const saveMeta = useAction();
  const saveReqs = useAction();
  const match = useAction();
  const tailor = useAction();
  const track = useAction();

  const j = job.data;
  const extracted = j?.status === "extracted";
  const app = apps.data?.find((a) => a.job.id === id) ?? null;

  useEffect(() => {
    if (!j) return;
    setMeta((m) => m ?? {
      title: j.title ?? "", company: j.company ?? "", location: j.location ?? "", country: j.country ?? "",
      work_arrangement: j.work_arrangement ?? "", years_required: j.years_required?.toString() ?? "",
    });
    setReqs((r) => r ?? j.requirements.map((q) => ({
      id: q.id, text: q.text, kind: q.kind, category: q.category,
      normalized_skill: q.normalized_skill ?? "", min_years: q.min_years?.toString() ?? "",
    })));
  }, [j]);

  useEffect(() => {
    const first = matches.data?.[0];
    if (first && !shown) void api<MatchOut>(`/matches/${first.id}`).then(setShown).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [matches.data]);

  async function onSaveMeta() {
    if (!meta) return;
    const r = await saveMeta.run(() =>
      api<JobOut>(`/jobs/${id}`, {
        method: "PATCH",
        json: {
          title: meta.title || null, company: meta.company || null, location: meta.location || null,
          country: meta.country || null, work_arrangement: (meta.work_arrangement || null) as WorkArrangement | null,
          years_required: meta.years_required === "" ? null : Number(meta.years_required),
        },
      }),
    );
    if (r) job.setData(r);
  }

  async function onSaveReqs() {
    if (!reqs) return;
    const r = await saveReqs.run(() =>
      api<JobOut>(`/jobs/${id}/requirements`, {
        method: "PUT",
        json: {
          requirements: reqs.filter((q) => q.text.trim()).map((q) => ({
            id: q.id, text: q.text.trim(), kind: q.kind, category: q.category,
            normalized_skill: q.normalized_skill.trim() || null,
            min_years: q.min_years === "" ? null : Number(q.min_years),
          })),
        },
      }),
    );
    if (r) {
      job.setData(r);
      setReqs(r.requirements.map((q) => ({
        id: q.id, text: q.text, kind: q.kind, category: q.category,
        normalized_skill: q.normalized_skill ?? "", min_years: q.min_years?.toString() ?? "",
      })));
    }
  }

  async function runMatch() {
    const r = await match.run(() => api<MatchOut>(`/jobs/${id}/match`, { method: "POST" }));
    if (r) {
      setShown(r);
      setVerified(null);
      void matches.reload();
    }
  }

  async function startTailor() {
    const t = await tailor.run(() => api<Tailored>(`/jobs/${id}/tailor`, { method: "POST" }));
    if (t) router.push(`/tailored/${t.id}`);
  }

  async function verify(mid: string) {
    const r = await match.run(() => api<{ reproduced: boolean }>(`/matches/${mid}/verify`, { method: "POST" }));
    if (r) setVerified(r.reproduced ? "Recomputed from the stored snapshots: identical result." : "Result differs from the stored one.");
  }

  async function onTrack() {
    await track.run(() => api<ApplicationOut>("/applications", { method: "POST", json: { job_id: id } }));
    void apps.reload();
  }

  async function onStage(stage: Stage) {
    if (!app) return;
    const r = await track.run(() => api<ApplicationOut>(`/applications/${app.id}`, { method: "PATCH", json: { stage } }));
    if (r) void apps.reload();
  }

  if (job.error instanceof ApiError && job.error.status === 404) return <Alert tone="bad">Job not found. <Link href="/jobs">Back to jobs</Link></Alert>;
  if (job.loading || !j) return <Loading />;

  const needsProfile = match.error instanceof ApiError && match.error.status === 404;

  return (
    <div className="stack">
      <div>
        <p className="small"><Link href="/jobs">← All jobs</Link></p>
        <h1>{j.title ?? "Untitled job"}{j.company ? ` · ${j.company}` : ""}</h1>
        <div className="row">
          <Badge tone={statusTone(j.status)}>{j.status}</Badge>
          <span className="small muted">Imported {fmtDate(j.imported_at)} · {j.source_type.replace("_", " ")}</span>
          {j.source_url && <a className="small" href={j.source_url} target="_blank" rel="noreferrer noopener">Original posting ↗</a>}
        </div>
      </div>

      {(j.status === "uploaded" || j.status === "extracting") && <Alert tone="info">Analysing the job description…</Alert>}
      {j.status === "failed" && <Alert tone="bad">{j.error ?? "Analysis failed"}. Delete the job and add it again.</Alert>}

      {extracted && meta && reqs && (
        <>
          <Card title="Job details" actions={<button onClick={onSaveMeta} disabled={saveMeta.busy}>{saveMeta.busy ? "Saving…" : "Save details"}</button>}>
            <ErrorBox error={saveMeta.error} />
            <div className="grid3">
              <Field label="Title"><input value={meta.title} onChange={(e) => setMeta({ ...meta, title: e.target.value })} /></Field>
              <Field label="Company"><input value={meta.company} onChange={(e) => setMeta({ ...meta, company: e.target.value })} /></Field>
              <Field label="Location"><input value={meta.location} onChange={(e) => setMeta({ ...meta, location: e.target.value })} /></Field>
              <Field label="Country"><input value={meta.country} onChange={(e) => setMeta({ ...meta, country: e.target.value })} /></Field>
              <Field label="Work arrangement">
                <select value={meta.work_arrangement} onChange={(e) => setMeta({ ...meta, work_arrangement: e.target.value })}>
                  <option value="">unknown</option>
                  <option value="remote">remote</option>
                  <option value="hybrid">hybrid</option>
                  <option value="onsite">onsite</option>
                </select>
              </Field>
              <Field label="Years of experience required">
                <input type="number" min={0} step={0.5} value={meta.years_required} onChange={(e) => setMeta({ ...meta, years_required: e.target.value })} />
              </Field>
            </div>
          </Card>

          <Card
            title="Requirements (check these: the score is only as good as this list)"
            actions={
              <>
                <button onClick={() => setReqs([...reqs, { text: "", kind: "mandatory", category: "skill", normalized_skill: "", min_years: "" }])}>Add</button>
                <button className="primary" onClick={onSaveReqs} disabled={saveReqs.busy}>{saveReqs.busy ? "Saving…" : "Save requirements"}</button>
              </>
            }
          >
            <ErrorBox error={saveReqs.error} />
            <div className="stack">
              {reqs.map((q, i) => {
                const set = (patch: Partial<ReqDraft>) => setReqs(reqs.map((x, k) => (k === i ? { ...x, ...patch } : x)));
                return (
                  <div key={q.id ?? `new-${i}`} className="card flat">
                    <Field label="Requirement"><input value={q.text} onChange={(e) => set({ text: e.target.value })} /></Field>
                    <div className="grid3" style={{ marginTop: ".4rem" }}>
                      <Field label="Kind">
                        <select value={q.kind} onChange={(e) => set({ kind: e.target.value as Kind })}>
                          <option value="mandatory">mandatory</option>
                          <option value="preferred">preferred</option>
                        </select>
                      </Field>
                      <Field label="Category">
                        <select value={q.category} onChange={(e) => set({ category: e.target.value as Category })}>
                          {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
                        </select>
                      </Field>
                      <Field label="Skill name (for skills)"><input value={q.normalized_skill} onChange={(e) => set({ normalized_skill: e.target.value })} /></Field>
                      <Field label="Min. years"><input type="number" min={0} step={0.5} value={q.min_years} onChange={(e) => set({ min_years: e.target.value })} /></Field>
                      <div style={{ alignSelf: "end" }}>
                        <button className="danger small" onClick={() => setReqs(reqs.filter((_, k) => k !== i))}>Remove</button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          <Card
            title="Match against your master profile"
            actions={<button className="primary" onClick={runMatch} disabled={match.busy}>{match.busy ? "Scoring…" : shown ? "Re-run match" : "Run match"}</button>}
          >
            {needsProfile ? (
              <Alert tone="warn">Confirm a master profile first. <Link href="/resume">Go to Resume</Link></Alert>
            ) : (
              <ErrorBox error={match.error} />
            )}
            {matches.data && matches.data.length > 1 && (
              <p className="small muted">
                {matches.data.length} earlier reports:{" "}
                {matches.data.map((m) => (
                  <button key={m.id} className="small" style={{ marginRight: 4 }} onClick={() => api<MatchOut>(`/matches/${m.id}`).then(setShown)}>
                    {m.overall_score ?? "n/a"}% · v{m.profile_version}
                  </button>
                ))}
              </p>
            )}
            {verified && <Alert tone="ok">{verified}</Alert>}
            {shown ? (
              <div className="stack" style={{ marginTop: ".75rem" }}>
                <div className="row between small muted">
                  <span>Report from {fmtDate(shown.created_at)} against profile version {shown.profile_version}</span>
                  <button className="small" onClick={() => verify(shown.id)}>Verify it is reproducible</button>
                </div>
                <MatchReport result={shown.result} />
              </div>
            ) : (
              !needsProfile && <p className="muted">No match run yet.</p>
            )}
          </Card>

          <Card title="Tailored resumes">
            <div className="stack">
              <p className="muted small">
                Suggestions only reword and reorder what is already in your master profile. A truthfulness check blocks added numbers, tools and claims, and nothing is exported until you approve it.
              </p>
              <div>
                <button className="primary" onClick={startTailor} disabled={tailor.busy}>{tailor.busy ? "Starting…" : "Generate tailored resume"}</button>
              </div>
              <ErrorBox error={tailor.error} />
              {tailored.data?.map((t) => (
                <div key={t.id} className="row between">
                  <Link href={`/tailored/${t.id}`}>Tailored resume from {fmtDate(t.created_at)} (profile v{t.profile_version})</Link>
                  <Badge tone={statusTone(t.status)}>{label(t.status)}</Badge>
                </div>
              ))}
            </div>
          </Card>

          <DocsCard jobId={id} />

          <Card title="Interview preparation">
            <p className="muted small">Likely questions for this role, each with your own recorded evidence to draw on, and an honest script for the gaps.</p>
            <Link href={`/jobs/${id}/prep`}>Open interview preparation →</Link>
          </Card>

          <Card title="Application tracking">
            <ErrorBox error={track.error} />
            {app ? (
              <div className="stack">
                <div className="row">
                  <Field label="Stage">
                    <select value={app.stage} onChange={(e) => onStage(e.target.value as Stage)} disabled={track.busy}>
                      {STAGES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
                    </select>
                  </Field>
                  {app.latest_match && <Badge tone={bandTone(app.latest_match.band)}>latest score {app.latest_match.overall_score ?? "n/a"}%</Badge>}
                </div>
                <Link href="/applications">Open the tracking board</Link>
              </div>
            ) : (
              <button onClick={onTrack} disabled={track.busy}>Track this job</button>
            )}
            <p className="small muted" style={{ marginTop: ".5rem" }}>
              The app never submits applications or contacts anyone. Apply yourself using the original posting, then record it here.
            </p>
          </Card>
        </>
      )}
    </div>
  );
}
