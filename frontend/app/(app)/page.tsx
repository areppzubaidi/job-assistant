"use client";
import Link from "next/link";
import { Badge, Card, ErrorBox, Loading, fmtDate, label } from "@/components/ui";
import { api, apiOrNull } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import { STAGES, type JobOut, type Reminder, type Summary, type VersionOut } from "@/lib/types";

export default function Overview() {
  const summary = useLoad(() => api<Summary>("/applications/summary"), []);
  const reminders = useLoad(() => api<Reminder[]>("/applications/reminders?within_days=7"), []);
  const jobs = useLoad(() => api<JobOut[]>("/jobs"), []);
  const profile = useLoad(() => apiOrNull<VersionOut>("/profile/current"), []);

  const hasProfile = !!profile.data;
  const hasJobs = (jobs.data?.length ?? 0) > 0;

  return (
    <div className="stack">
      <div>
        <h1>Overview</h1>
        <p className="muted">Discover, match, review gaps, tailor, approve, apply, track.</p>
      </div>

      <Card title="Getting started">
        {profile.loading || jobs.loading ? (
          <Loading />
        ) : (
          <ol className="stack" style={{ paddingLeft: "1.2rem", margin: 0 }}>
            <li>
              {hasProfile ? <Badge tone="ok">done</Badge> : <Badge tone="warn">to do</Badge>}{" "}
              <Link href="/resume">Upload your resume and confirm your master profile</Link>
              {hasProfile && <span className="muted small"> (version {profile.data?.version})</span>}
            </li>
            <li>
              {hasJobs ? <Badge tone="ok">done</Badge> : <Badge tone="warn">to do</Badge>}{" "}
              <Link href="/jobs">Paste a job description</Link>
            </li>
            <li>Open the job, run the match, and read the gaps.</li>
            <li>Generate a tailored resume, review every change, then approve it.</li>
            <li>Export DOCX or PDF, apply yourself, and track it under Applications.</li>
          </ol>
        )}
      </Card>

      <div className="grid2">
        <Card title="Follow-ups (next 7 days)">
          <ErrorBox error={reminders.error} />
          {reminders.loading ? (
            <Loading />
          ) : reminders.data?.length ? (
            <div className="stack">
              {reminders.data.map((r) => (
                <div key={r.id} className="row between">
                  <div>
                    <Link href="/applications">{r.job_title ?? "Untitled job"}</Link>
                    <div className="small muted">{r.company} · {label(r.stage)}</div>
                  </div>
                  <Badge tone={r.overdue ? "bad" : "info"}>
                    {r.overdue ? `${-r.days_until}d overdue` : r.days_until === 0 ? "today" : `in ${r.days_until}d`}
                  </Badge>
                </div>
              ))}
            </div>
          ) : (
            <p className="muted">Nothing due.</p>
          )}
        </Card>

        <Card title="Applications">
          <ErrorBox error={summary.error} />
          {summary.loading ? (
            <Loading />
          ) : summary.data ? (
            <div className="stack">
              <p>
                <strong>{summary.data.total}</strong> tracked, <strong>{summary.data.active}</strong> active.
              </p>
              <div className="row">
                {STAGES.filter((s) => summary.data!.by_stage[s]).map((s) => (
                  <Badge key={s} tone="info">{label(s)}: {summary.data!.by_stage[s]}</Badge>
                ))}
              </div>
            </div>
          ) : null}
        </Card>
      </div>

      <Card title="Recent jobs" actions={<Link href="/jobs">All jobs</Link>}>
        <ErrorBox error={jobs.error} />
        {jobs.data?.slice(0, 5).map((j) => (
          <div key={j.id} className="row between" style={{ padding: ".25rem 0" }}>
            <Link href={`/jobs/${j.id}`}>{j.title ?? "Untitled job"}{j.company ? ` · ${j.company}` : ""}</Link>
            <span className="small muted">{fmtDate(j.imported_at)}</span>
          </div>
        ))}
        {!jobs.loading && !hasJobs && <p className="muted">No jobs yet.</p>}
      </Card>
    </div>
  );
}
