"use client";
import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Card, ErrorBox, Loading, bandTone, label } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import type { LearningOut, Overview, Roadmap, RoadmapItem, TallyRow, WeekCount } from "@/lib/types";

function Bars({ data }: { data: WeekCount[] }) {
  const max = Math.max(1, ...data.map((d) => d.count));
  return (
    <div style={{ display: "flex", alignItems: "flex-end", gap: 4, height: 80 }} role="img" aria-label="Weekly counts">
      {data.map((d) => (
        <div key={d.week_start} title={`Week of ${d.week_start}: ${d.count}`} style={{ flex: 1, textAlign: "center" }}>
          <div style={{ height: Math.max(2, (d.count / max) * 60), background: d.count ? "var(--primary)" : "var(--border)", borderRadius: 3 }} />
          <div className="small muted">{d.count || ""}</div>
        </div>
      ))}
    </div>
  );
}

function Tally({ rows }: { rows: TallyRow[] }) {
  if (!rows.length) return <p className="muted small">No applications yet.</p>;
  return (
    <div className="tablewrap">
      <table>
        <thead><tr><th></th><th>Tracked</th><th>Applied</th><th>Interviews</th><th>Offers</th><th>Rejected</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.name}><td>{r.name}</td><td>{r.applications}</td><td>{r.applied}</td><td>{r.interviews}</td><td>{r.offers}</td><td>{r.rejected}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Item({ item, onChanged }: { item: RoadmapItem; onChanged: () => void }) {
  const [notes, setNotes] = useState(item.learning?.notes ?? "");
  const [reminder, setReminder] = useState<string | null>(null);
  const act = useAction();
  const status = item.learning?.status ?? "";

  async function set(next: string) {
    if (!next) {
      await act.run(() => api(`/learning/${encodeURIComponent(item.skill)}`, { method: "DELETE" }));
      setReminder(null);
    } else {
      const r = await act.run(() =>
        api<LearningOut>(`/learning/${encodeURIComponent(item.skill)}`, { method: "PUT", json: { status: next, notes: notes || null } }),
      );
      setReminder(r?.reminder ?? null);
    }
    onChanged();
  }

  return (
    <Card
      title={item.skill}
      actions={
        <>
          <Badge tone={item.status === "gap" ? "bad" : "warn"}>{item.status === "gap" ? "gap" : "partly shown"}</Badge>
          <Badge tone="info">in {item.demand.jobs} job(s), mandatory in {item.demand.mandatory_jobs}</Badge>
        </>
      }
    >
      <div className="stack">
        <p className="small muted" style={{ margin: 0 }}>
          {item.evidence_type ? `Current evidence: ${label(item.evidence_type)}${item.evidence.length ? ` (${item.evidence.join("; ")})` : ""}.` : "No evidence in your profile yet."}
          {" "}Rough effort: {item.effort_hours?.[0]}–{item.effort_hours?.[1]} hours.
        </p>
        <div className="grid2">
          <div><h3>Hands-on lab</h3><p className="small">{item.lab}</p></div>
          <div><h3>Project to show it</h3><p className="small">{item.project}</p></div>
        </div>
        {item.certifications && item.certifications.length > 0 && (
          <p className="small"><strong>Possible certifications</strong> (check the provider for current availability): {item.certifications.join(", ")}</p>
        )}
        <Alert tone="info">{item.next_step}</Alert>
        <div className="row">
          <select style={{ width: "auto" }} value={status} disabled={act.busy} onChange={(e) => set(e.target.value)} aria-label="Learning status">
            <option value="">not started</option>
            <option value="todo">planned</option>
            <option value="in_progress">in progress</option>
            <option value="done">done</option>
          </select>
          <input style={{ flex: 1, minWidth: 180 }} value={notes} placeholder="Notes (course, repo link…)" onChange={(e) => setNotes(e.target.value)} onBlur={() => status && set(status)} />
        </div>
        <ErrorBox error={act.error} />
        {reminder && <Alert tone="warn">{reminder} <Link href="/resume">Go to Resume</Link></Alert>}
      </div>
    </Card>
  );
}

export default function InsightsPage() {
  const overview = useLoad(() => api<Overview>("/insights/overview"), []);
  const roadmap = useLoad(() => api<Roadmap>("/insights/roadmap"), []);
  const o = overview.data;
  const r = roadmap.data;

  return (
    <div className="stack">
      <div>
        <h1>Insights</h1>
        <p className="muted">What your saved jobs ask for, where your profile falls short, and how your search is going.</p>
      </div>
      <ErrorBox error={overview.error || roadmap.error} />

      <Card title="Skill gaps and learning roadmap">
        {roadmap.loading ? <Loading /> : !r ? null : r.jobs_analysed === 0 ? (
          <p className="muted">Add and analyse a few job descriptions under Jobs, and the skills they ask for will show up here.</p>
        ) : r.profile_required ? (
          <Alert tone="warn">Confirm your master profile first so your skills can be compared. <Link href="/resume">Go to Resume</Link></Alert>
        ) : (
          <div className="stack">
            <div className="row">
              <div>
                <div className="score">{r.readiness_percent === null ? "n/a" : `${r.readiness_percent}%`}</div>
                <div className="muted small">of the skills your {r.jobs_analysed} saved job(s) ask for, weighted by how often and how strictly, are backed by evidence in your profile</div>
              </div>
            </div>
            <p className="small muted">{r.disclaimer}</p>
            {r.demonstrated.length > 0 && (
              <div>
                <h3>Already demonstrated</h3>
                <div className="row">
                  {r.demonstrated.map((d) => <Badge key={d.skill} tone="ok">{d.skill} · {d.demand.jobs} job(s)</Badge>)}
                </div>
              </div>
            )}
          </div>
        )}
      </Card>

      {r && !r.profile_required && r.items.map((item) => <Item key={item.skill} item={item} onChanged={() => void roadmap.reload()} />)}
      {r && !r.profile_required && r.jobs_analysed > 0 && r.items.length === 0 && <Alert tone="ok">No gaps: everything your saved jobs ask for is backed by evidence.</Alert>}

      {r && r.demand.length > 0 && (
        <Card title="Most requested skills in your saved jobs">
          <div className="tablewrap">
            <table>
              <thead><tr><th>Skill</th><th>Jobs</th><th>Mandatory in</th></tr></thead>
              <tbody>{(o?.top_skills ?? r.demand).slice(0, 15).map((s) => <tr key={s.skill}><td>{s.skill}</td><td>{s.jobs}</td><td>{s.mandatory_jobs}</td></tr>)}</tbody>
            </table>
          </div>
        </Card>
      )}

      <h2>Search analytics</h2>
      {overview.loading ? <Loading /> : o && (
        <div className="stack">
          <div className="grid3">
            <Card><div className="score">{o.jobs_total}</div><div className="muted small">jobs saved</div></Card>
            <Card><div className="score">{o.applications.applied}</div><div className="muted small">applications submitted</div></Card>
            <Card>
              <div className="score">{o.applications.interview_rate === null ? "n/a" : `${Math.round(o.applications.interview_rate * 100)}%`}</div>
              <div className="muted small">{o.applications.interviews} interview(s) from {o.applications.applied} application(s)</div>
            </Card>
            <Card><div className="score">{o.applications.offers}</div><div className="muted small">offers</div></Card>
          </div>
          <div className="grid2">
            <Card title="Jobs saved per week (12 weeks)"><Bars data={o.jobs_per_week} /></Card>
            <Card title="Applications submitted per week"><Bars data={o.applications.applied_per_week} /></Card>
          </div>
          <Card title="Match quality">
            {o.matches.jobs_scored === 0 ? <p className="muted">No matches run yet.</p> : (
              <div className="row">
                {Object.entries(o.matches.by_band).map(([band, n]) => <Badge key={band} tone={bandTone(band)}>{band}: {n}</Badge>)}
                <span className="small muted">latest match per job, {o.matches.jobs_scored} job(s)</span>
              </div>
            )}
          </Card>
          <Card title="Common missing qualifications">
            {o.missing_qualifications.length ? (
              <div className="stack">{o.missing_qualifications.map((q) => <div key={q.text} className="row between"><span>{q.text}</span><Badge tone="warn">{q.jobs} job(s)</Badge></div>)}</div>
            ) : <p className="muted">None found in your latest matches.</p>}
          </Card>
          <div className="grid2">
            <Card title="Outcomes by job title"><Tally rows={o.by_title} /></Card>
            <Card title="Outcomes by source"><Tally rows={o.by_source} /></Card>
          </div>
        </div>
      )}
    </div>
  );
}
