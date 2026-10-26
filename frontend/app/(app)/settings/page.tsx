"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Alert, Card, ErrorBox, Field, Loading, fmtDate, label } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import { CATEGORIES, type AuditEvent, type ScoringConfig } from "@/lib/types";

const ARRANGEMENTS = ["remote", "hybrid", "onsite"];

export default function SettingsPage() {
  const router = useRouter();
  const cfg = useLoad(() => api<ScoringConfig>("/scoring-config"), []);
  const audit = useLoad(() => api<AuditEvent[]>("/account/audit"), []);
  const [draft, setDraft] = useState<ScoringConfig | null>(null);
  const [countries, setCountries] = useState("");
  const [saved, setSaved] = useState(false);
  const [password, setPassword] = useState("");
  const save = useAction();
  const del = useAction();

  useEffect(() => {
    if (cfg.data && !draft) {
      setDraft(cfg.data);
      setCountries(cfg.data.preferences.countries.join(", "));
    }
  }, [cfg.data, draft]);

  async function onSave() {
    if (!draft) return;
    const body: ScoringConfig = {
      ...draft,
      preferences: { ...draft.preferences, countries: countries.split(",").map((s) => s.trim()).filter(Boolean) },
    };
    const r = await save.run(() => api<ScoringConfig>("/scoring-config", { method: "PUT", json: body }));
    if (r) {
      setDraft(r);
      setSaved(true);
    }
  }

  async function onDelete() {
    if (!window.confirm("Permanently delete your account and ALL your data (resumes, jobs, tailored resumes, exports, tracking)? This cannot be undone.")) return;
    const ok = await del.run(() => api("/account/delete", { method: "POST", json: { password } }).then(() => true));
    if (ok) router.replace("/login");
  }

  const total = draft ? Object.values(draft.weights).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="stack">
      <h1>Settings</h1>

      <Card
        title="Scoring and preferences"
        actions={<button className="primary" onClick={onSave} disabled={save.busy || !draft}>{save.busy ? "Saving…" : "Save"}</button>}
      >
        {!draft ? (
          <Loading />
        ) : (
          <div className="stack">
            <p className="muted small">
              The score is an estimate of how well your resume matches a job description, not a hiring probability. Weights are relative (they are normalised across the categories that apply to each job).
            </p>
            <div className="grid3">
              {CATEGORIES.map((c) => (
                <Field key={c} label={`${label(c)} weight`}>
                  <input
                    type="number"
                    min={0}
                    value={draft.weights[c] ?? 0}
                    onChange={(e) => { setSaved(false); setDraft({ ...draft, weights: { ...draft.weights, [c]: Number(e.target.value) } }); }}
                  />
                </Field>
              ))}
            </div>
            <p className="small muted">Weights total {total}.</p>
            <Field label="Preferred countries (comma separated, used for the practical-fit score)">
              <input value={countries} onChange={(e) => { setSaved(false); setCountries(e.target.value); }} placeholder="Malaysia, Singapore, Germany" />
            </Field>
            <div>
              <div className="small muted">Preferred work arrangements</div>
              <div className="row">
                {ARRANGEMENTS.map((a) => (
                  <label key={a} className="inline">
                    <input
                      type="checkbox"
                      checked={draft.preferences.arrangements.includes(a)}
                      onChange={(e) => {
                        setSaved(false);
                        const set = new Set(draft.preferences.arrangements);
                        if (e.target.checked) set.add(a); else set.delete(a);
                        setDraft({ ...draft, preferences: { ...draft.preferences, arrangements: Array.from(set) } });
                      }}
                    />
                    {a}
                  </label>
                ))}
              </div>
            </div>
            <ErrorBox error={save.error} />
            {saved && <Alert tone="ok">Saved. New match reports will use these settings. Existing reports keep the settings they were computed with.</Alert>}
          </div>
        )}
      </Card>

      <Card title="Activity log">
        <p className="muted small">Security-relevant actions on your account. No resume or job content is ever recorded here.</p>
        <ErrorBox error={audit.error} />
        {audit.loading ? <Loading /> : (
          <div className="tablewrap">
            <table>
              <thead><tr><th>When</th><th>Action</th><th>Details</th></tr></thead>
              <tbody>
                {audit.data?.map((e, i) => (
                  <tr key={i}>
                    <td>{fmtDate(e.at)}</td>
                    <td>{label(e.action)}</td>
                    <td className="small muted">{Object.keys(e.details).length ? JSON.stringify(e.details) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Delete my account">
        <div className="stack">
          <p>
            This permanently deletes your account and everything in it, including uploaded and exported files. It cannot be undone.
          </p>
          <Field label="Confirm with your password">
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          </Field>
          <ErrorBox error={del.error} />
          <div>
            <button className="danger" onClick={onDelete} disabled={!password || del.busy}>Delete my account</button>
          </div>
        </div>
      </Card>
    </div>
  );
}
