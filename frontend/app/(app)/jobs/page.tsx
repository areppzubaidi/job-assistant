"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Card, ErrorBox, Field, Loading, fmtDate, statusTone } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import type { JobOut } from "@/lib/types";

export default function JobsPage() {
  const router = useRouter();
  const jobs = useLoad(() => api<JobOut[]>("/jobs"), []);
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const add = useAction();
  const del = useAction();

  async function submit() {
    const job = await add.run(() =>
      api<JobOut>("/jobs", { method: "POST", json: { raw_text: text, source_url: url.trim() || null } }),
    );
    if (job) router.push(`/jobs/${job.id}`);
  }

  return (
    <div className="stack">
      <div>
        <h1>Jobs</h1>
        <p className="muted">Paste a job description. The app extracts the requirements, and you can correct them before matching.</p>
      </div>

      <Card title="Add a job description">
        <div className="stack">
          <Field label="Job description text (at least 100 characters)">
            <textarea style={{ minHeight: "10rem" }} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          <Field label="Original job link (optional, kept for your reference only; it is never fetched)">
            <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://…" />
          </Field>
          <ErrorBox error={add.error} />
          <div>
            <button className="primary" onClick={submit} disabled={add.busy || text.trim().length < 100}>
              {add.busy ? "Adding…" : "Add and analyse"}
            </button>
          </div>
        </div>
      </Card>

      <Card title="Your jobs">
        <ErrorBox error={jobs.error || del.error} />
        {jobs.loading ? (
          <Loading />
        ) : jobs.data?.length ? (
          <div className="stack">
            {jobs.data.map((j) => (
              <div key={j.id} className="row between">
                <div>
                  <Link href={`/jobs/${j.id}`}>{j.title ?? "Untitled job"}{j.company ? ` · ${j.company}` : ""}</Link>{" "}
                  <Badge tone={statusTone(j.status)}>{j.status}</Badge>
                  <div className="small muted">
                    {[j.location, j.work_arrangement, `${j.requirements.length} requirements`, fmtDate(j.imported_at)].filter(Boolean).join(" · ")}
                  </div>
                </div>
                <button
                  className="danger small"
                  disabled={del.busy}
                  onClick={async () => {
                    if (!window.confirm("Delete this job and everything attached to it (matches, tailored resumes, exports, tracking)?")) return;
                    await del.run(() => api(`/jobs/${j.id}`, { method: "DELETE" }));
                    void jobs.reload();
                  }}
                >
                  Delete
                </button>
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">No jobs yet.</p>
        )}
      </Card>
    </div>
  );
}
