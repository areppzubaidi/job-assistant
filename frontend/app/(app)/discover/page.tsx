"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Alert, Badge, Card, ErrorBox, Field, Loading, fmtDate, label } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import type { DiscoveredOut, PollOut, SearchProfileOut, SourceOut } from "@/lib/types";

const split = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

function Sources() {
  const sources = useLoad(() => api<SourceOut[]>("/sources"), []);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [result, setResult] = useState<PollOut | null>(null);
  const add = useAction();
  const act = useAction();

  async function onAdd() {
    const r = await add.run(() => api<SourceOut>("/sources", { method: "POST", json: { name, url } }));
    if (r) {
      setName("");
      setUrl("");
      void sources.reload();
    }
  }
  async function poll(id?: string) {
    const r = await act.run(() => api<PollOut>(id ? `/sources/${id}/poll` : "/discovery/poll", { method: "POST" }));
    if (r) setResult(r);
    void sources.reload();
  }

  return (
    <Card title="Job feeds (RSS / Atom)" actions={<button onClick={() => poll()} disabled={act.busy}>{act.busy ? "Checking…" : "Check all now"}</button>}>
      <div className="stack">
        <p className="muted small">
          Add feeds that job boards and company career pages publish for you. Only the public feed address is fetched, never a login-protected page, and private or internal addresses are refused.
        </p>
        <div className="grid2">
          <Field label="Name"><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Company careers" /></Field>
          <Field label="Feed URL"><input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://example.com/jobs.rss" /></Field>
        </div>
        <ErrorBox error={add.error || act.error} />
        <div><button className="primary" onClick={onAdd} disabled={add.busy || !name.trim() || !url.trim()}>Add feed</button></div>
        {result && (
          <Alert tone={result.errors.length ? "warn" : "ok"}>
            Checked {result.sources} feed(s): {result.new_items} new item(s), {result.matched} matching your search profiles.
            {result.errors.map((e) => <div key={e}>{e}</div>)}
          </Alert>
        )}
        {sources.loading ? <Loading /> : sources.data?.map((s) => (
          <div key={s.id} className="card flat">
            <div className="row between">
              <div>
                <strong>{s.name}</strong>{" "}
                {s.last_status === "ok" && <Badge tone="ok">ok</Badge>}
                {s.last_status === "error" && <Badge tone="bad">error</Badge>}
                {!s.enabled && <Badge>paused</Badge>}
                <div className="small muted" style={{ wordBreak: "break-all" }}>{s.url}</div>
                <div className="small muted">
                  {s.last_checked_at ? `Checked ${fmtDate(s.last_checked_at)}` : "Not checked yet"} · {s.new_count} new
                </div>
                {s.last_error && <div className="small" style={{ color: "var(--bad)" }}>{s.last_error}</div>}
              </div>
              <div className="row">
                <button className="small" onClick={() => poll(s.id)} disabled={act.busy}>Check</button>
                <button className="small" onClick={async () => { await act.run(() => api(`/sources/${s.id}`, { method: "PATCH", json: { enabled: !s.enabled } })); void sources.reload(); }}>
                  {s.enabled ? "Pause" : "Resume"}
                </button>
                <button
                  className="danger small"
                  onClick={async () => {
                    if (!window.confirm("Remove this feed and its discovered items? Jobs you already imported are kept.")) return;
                    await act.run(() => api(`/sources/${s.id}`, { method: "DELETE" }));
                    void sources.reload();
                  }}
                >
                  Remove
                </button>
              </div>
            </div>
          </div>
        ))}
        {!sources.loading && !sources.data?.length && <p className="muted">No feeds yet.</p>}
      </div>
    </Card>
  );
}

function Profiles() {
  const profiles = useLoad(() => api<SearchProfileOut[]>("/search-profiles"), []);
  const [f, setF] = useState({ name: "", include: "", exclude: "", maxAge: "14", notify: "instant", auto: false, minScore: "" });
  const add = useAction();
  const act = useAction();

  async function onAdd() {
    const r = await add.run(() =>
      api<SearchProfileOut>("/search-profiles", {
        method: "POST",
        json: {
          name: f.name, include_any: split(f.include), exclude_any: split(f.exclude), max_age_days: Number(f.maxAge) || 14,
          notify: f.notify, auto_analyse: f.auto, min_score: f.minScore === "" ? null : Number(f.minScore),
        },
      }),
    );
    if (r) {
      setF({ name: "", include: "", exclude: "", maxAge: "14", notify: "instant", auto: false, minScore: "" });
      void profiles.reload();
    }
  }

  return (
    <Card title="Search profiles">
      <div className="stack">
        <p className="muted small">
          A profile picks which discovered jobs matter to you, e.g. “Malaysia DevOps”. Keywords are matched against the title and description. With auto-score on, matches are analysed against your master profile and you are only notified above your threshold.
        </p>
        <div className="grid3">
          <Field label="Name"><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Malaysia DevOps" /></Field>
          <Field label="Include any of (comma separated)"><input value={f.include} onChange={(e) => setF({ ...f, include: e.target.value })} placeholder="devops, sre, platform engineer" /></Field>
          <Field label="Exclude any of"><input value={f.exclude} onChange={(e) => setF({ ...f, exclude: e.target.value })} placeholder="intern, sales" /></Field>
          <Field label="Max age (days)"><input type="number" min={1} max={90} value={f.maxAge} onChange={(e) => setF({ ...f, maxAge: e.target.value })} /></Field>
          <Field label="Notify">
            <select value={f.notify} onChange={(e) => setF({ ...f, notify: e.target.value })}>
              <option value="instant">instantly</option>
              <option value="daily">daily digest</option>
              <option value="off">don't notify</option>
            </select>
          </Field>
          <Field label="Auto-score min. % (optional)">
            <input type="number" min={0} max={100} value={f.minScore} onChange={(e) => setF({ ...f, minScore: e.target.value, auto: e.target.value !== "" })} />
          </Field>
        </div>
        <ErrorBox error={add.error || act.error} />
        <div><button className="primary" onClick={onAdd} disabled={add.busy || !f.name.trim()}>Add search profile</button></div>
        {profiles.data?.map((p) => (
          <div key={p.id} className="card flat row between">
            <div>
              <strong>{p.name}</strong> {!p.enabled && <Badge>paused</Badge>} <Badge tone="info">{label(p.notify)}</Badge>
              {p.auto_analyse && <Badge tone="ok">auto-score ≥ {p.min_score}%</Badge>}
              <div className="small muted">
                include: {p.include_any.join(", ") || "anything"} · exclude: {p.exclude_any.join(", ") || "nothing"} · up to {p.max_age_days} days old
              </div>
            </div>
            <div className="row">
              <button
                className="small"
                onClick={async () => {
                  await act.run(() => api(`/search-profiles/${p.id}`, { method: "PUT", json: { ...p, enabled: !p.enabled } }));
                  void profiles.reload();
                }}
              >
                {p.enabled ? "Pause" : "Resume"}
              </button>
              <button
                className="danger small"
                onClick={async () => {
                  await act.run(() => api(`/search-profiles/${p.id}`, { method: "DELETE" }));
                  void profiles.reload();
                }}
              >
                Delete
              </button>
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

function Inbox() {
  const router = useRouter();
  const [filter, setFilter] = useState<"new" | "dismissed" | "imported">("new");
  const [matchedOnly, setMatchedOnly] = useState(true);
  const items = useLoad(() => api<DiscoveredOut[]>(`/discovered?status_filter=${filter}&matched_only=${matchedOnly}`), [filter, matchedOnly]);
  const [pasteFor, setPasteFor] = useState<string | null>(null);
  const [pasted, setPasted] = useState("");
  const act = useAction();

  async function importItem(d: DiscoveredOut, raw?: string) {
    try {
      const r = await act.run(async () => {
        try {
          return await api<{ job_id: string }>(`/discovered/${d.id}/import`, { method: "POST", json: raw ? { raw_text: raw } : {} });
        } catch (e) {
          if (e instanceof ApiError && e.status === 422) setPasteFor(d.id);
          throw e;
        }
      });
      if (r) router.push(`/jobs/${r.job_id}`);
    } finally {
      void items.reload();
    }
  }

  return (
    <Card
      title="Discovered jobs"
      actions={
        <>
          <select value={filter} onChange={(e) => setFilter(e.target.value as typeof filter)} style={{ width: "auto" }}>
            <option value="new">new</option>
            <option value="imported">imported</option>
            <option value="dismissed">dismissed</option>
          </select>
          <label className="inline small"><input type="checkbox" checked={matchedOnly} onChange={(e) => setMatchedOnly(e.target.checked)} /> only matches</label>
        </>
      }
    >
      <ErrorBox error={items.error || act.error} />
      {items.loading ? <Loading /> : items.data?.length ? (
        <div className="stack">
          {items.data.map((d) => (
            <div key={d.id} className="card flat">
              <div className="row between">
                <div>
                  <strong>{d.title}</strong>{d.company ? ` · ${d.company}` : ""}{" "}
                  {d.matched_profile_ids.length > 0 && <Badge tone="ok">matches</Badge>}
                  {d.score !== null && <Badge tone="info">{d.score}%</Badge>}
                  <div className="small muted">First seen {fmtDate(d.first_seen_at)}{d.published_at ? ` · published ${fmtDate(d.published_at)}` : ""}</div>
                </div>
                <div className="row">
                  {d.link && <a className="small" href={d.link} target="_blank" rel="noreferrer noopener">Posting ↗</a>}
                  {d.job_id && <Link className="small" href={`/jobs/${d.job_id}`}>Open job</Link>}
                  {d.status === "new" && (
                    <>
                      <button className="primary small" disabled={act.busy} onClick={() => importItem(d)}>Import</button>
                      <button className="small" disabled={act.busy} onClick={async () => { await act.run(() => api(`/discovered/${d.id}/dismiss`, { method: "POST" })); void items.reload(); }}>Dismiss</button>
                    </>
                  )}
                </div>
              </div>
              <p className="small muted" style={{ margin: ".4rem 0 0" }}>{d.summary.slice(0, 280)}{d.summary.length > 280 ? "…" : ""}</p>
              {pasteFor === d.id && (
                <div className="stack" style={{ marginTop: ".5rem" }}>
                  <Alert tone="info">This feed entry is too short to analyse. Open the posting and paste the full job description.</Alert>
                  <textarea value={pasted} onChange={(e) => setPasted(e.target.value)} style={{ minHeight: "8rem" }} />
                  <div className="row">
                    <button className="primary small" disabled={act.busy || pasted.trim().length < 100} onClick={() => importItem(d, pasted)}>Import with this text</button>
                    <button className="small" onClick={() => setPasteFor(null)}>Cancel</button>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <p className="muted">Nothing here.</p>
      )}
    </Card>
  );
}

export default function DiscoverPage() {
  return (
    <div className="stack">
      <div>
        <h1>Discover</h1>
        <p className="muted">
          Pull in new jobs from permitted feeds, filter them with search profiles, and get notified. Anything you import goes through the same honest match and tailoring flow.
        </p>
      </div>
      <Sources />
      <Profiles />
      <Inbox />
    </div>
  );
}
