"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Alert, Badge, Card, ErrorBox, Loading, label, statusTone } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useLoad } from "@/lib/hooks";
import type { Prep } from "@/lib/types";

export default function PrepPage() {
  const { id } = useParams<{ id: string }>();
  const prep = useLoad(() => api<Prep>(`/jobs/${id}/interview-prep`), [id]);
  const p = prep.data;

  if (prep.error instanceof ApiError && prep.error.status === 404) {
    return <Alert tone="warn">Confirm your master profile first. <Link href="/resume">Go to Resume</Link></Alert>;
  }
  if (prep.loading || !p) return <><ErrorBox error={prep.error} /><Loading /></>;

  return (
    <div className="stack">
      <div>
        <p className="small"><Link href={`/jobs/${id}`}>← Back to the job</Link></p>
        <h1>Interview preparation</h1>
        <p className="muted">{p.job.title}{p.job.company ? ` · ${p.job.company}` : ""} · built from your master profile v{p.profile_version}</p>
      </div>
      <Alert tone="info">{p.disclaimer}</Alert>

      <h2>Likely questions, with your own evidence</h2>
      {p.questions.map((q) => (
        <Card key={q.requirement + q.question} actions={<><Badge tone={statusTone(q.strength)}>{label(q.strength)}</Badge><Badge>{q.kind}</Badge></>}>
          <div className="stack">
            <strong>{q.question}</strong>
            {q.talking_points.length > 0 ? (
              <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
                {q.talking_points.map((t) => (
                  <li key={t.text}>
                    {t.text} {t.evidence_type && <Badge>{label(t.evidence_type)}</Badge>}
                    {t.context && <span className="small muted"> · {t.context}</span>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="small muted">Nothing in your profile supports this yet.</p>
            )}
            <Alert tone={q.strength === "met" ? "ok" : q.strength === "partial" ? "warn" : "info"}>{q.guidance}</Alert>
          </div>
        </Card>
      ))}

      <div className="grid2">
        <Card title="Questions you should be ready for"><ul style={{ margin: 0, paddingLeft: "1.1rem" }}>{p.general.map((g) => <li key={g}>{g}</li>)}</ul></Card>
        <Card title="Questions to ask them"><ul style={{ margin: 0, paddingLeft: "1.1rem" }}>{p.ask_them.map((g) => <li key={g}>{g}</li>)}</ul></Card>
      </div>
    </div>
  );
}
