"use client";
import { Badge, Card, Field } from "@/components/ui";
import { newId } from "@/lib/api";
import {
  ENTRY_KINDS,
  EVIDENCE,
  type Bullet,
  type Entry,
  type EntryKind,
  type EvidenceType,
  type ProfileData,
  type Skill,
} from "@/lib/types";

export function missingEvidence(p: ProfileData): string[] {
  const out: string[] = [];
  p.entries.forEach((e, i) => {
    if (!e.evidence_type) out.push(`entry ${i + 1} (${e.title ?? e.organization ?? e.kind})`);
    e.bullets.forEach((b, j) => {
      if (!b.evidence_type) out.push(`entry ${i + 1}, bullet ${j + 1}`);
    });
  });
  p.skills.forEach((s) => {
    if (!s.evidence_type) out.push(`skill ${s.name || "(unnamed)"}`);
  });
  return out;
}

function EvidenceSelect({ value, onChange }: { value: EvidenceType | null; onChange: (v: EvidenceType | null) => void }) {
  return (
    <select
      className={value ? "" : "invalid"}
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value === "" ? null : (e.target.value as EvidenceType))}
      aria-label="Evidence type"
    >
      <option value="">Choose evidence type…</option>
      {EVIDENCE.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </select>
  );
}

const text = (v: string) => (v === "" ? null : v);

export default function ProfileEditor({ value, onChange }: { value: ProfileData; onChange: (v: ProfileData) => void }) {
  const setEntry = (i: number, patch: Partial<Entry>) =>
    onChange({ ...value, entries: value.entries.map((e, k) => (k === i ? { ...e, ...patch } : e)) });
  const setBullet = (i: number, j: number, patch: Partial<Bullet>) =>
    setEntry(i, { bullets: value.entries[i].bullets.map((b, k) => (k === j ? { ...b, ...patch } : b)) });
  const setSkill = (i: number, patch: Partial<Skill>) =>
    onChange({ ...value, skills: value.skills.map((s, k) => (k === i ? { ...s, ...patch } : s)) });

  const missing = missingEvidence(value);

  return (
    <div className="stack">
      <div className="alert info small">
        <strong>Tag everything honestly.</strong> Every entry, bullet and skill needs an evidence type. Tailoring and
        exports use it to keep professional work, homelab projects and training separate.
        <div className="row" style={{ marginTop: ".4rem" }}>
          {EVIDENCE.map((o) => (
            <Badge key={o.value} tone="info">{o.label}: {o.help}</Badge>
          ))}
        </div>
      </div>
      {missing.length > 0 && <div className="alert warn small">Still needs an evidence type: {missing.join("; ")}</div>}

      <Card title="Contact and summary">
        <div className="grid2">
          <Field label="Name">
            <input value={value.contact.name ?? ""} onChange={(e) => onChange({ ...value, contact: { ...value.contact, name: text(e.target.value) } })} />
          </Field>
          <Field label="Email">
            <input value={value.contact.email ?? ""} onChange={(e) => onChange({ ...value, contact: { ...value.contact, email: text(e.target.value) } })} />
          </Field>
          <Field label="Phone">
            <input value={value.contact.phone ?? ""} onChange={(e) => onChange({ ...value, contact: { ...value.contact, phone: text(e.target.value) } })} />
          </Field>
          <Field label="Location">
            <input value={value.contact.location ?? ""} onChange={(e) => onChange({ ...value, contact: { ...value.contact, location: text(e.target.value) } })} />
          </Field>
        </div>
        <Field label="Links (comma separated)">
          <input
            value={value.contact.links.join(", ")}
            onChange={(e) =>
              onChange({ ...value, contact: { ...value.contact, links: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) } })
            }
          />
        </Field>
        <Field label="Summary">
          <textarea value={value.summary ?? ""} onChange={(e) => onChange({ ...value, summary: text(e.target.value) })} />
        </Field>
      </Card>

      {value.entries.map((entry, i) => (
        <Card
          key={entry.id}
          title={`${entry.kind}: ${entry.title ?? entry.organization ?? "untitled"}`}
          actions={
            <button className="danger small" onClick={() => onChange({ ...value, entries: value.entries.filter((_, k) => k !== i) })}>
              Remove entry
            </button>
          }
        >
          <div className="grid3">
            <Field label="Kind">
              <select value={entry.kind} onChange={(e) => setEntry(i, { kind: e.target.value as EntryKind })}>
                {ENTRY_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
              </select>
            </Field>
            <Field label="Title / role / degree">
              <input value={entry.title ?? ""} onChange={(e) => setEntry(i, { title: text(e.target.value) })} />
            </Field>
            <Field label="Organization">
              <input value={entry.organization ?? ""} onChange={(e) => setEntry(i, { organization: text(e.target.value) })} />
            </Field>
            <Field label="Location">
              <input value={entry.location ?? ""} onChange={(e) => setEntry(i, { location: text(e.target.value) })} />
            </Field>
            <Field label="Start (as written)">
              <input value={entry.start_date ?? ""} onChange={(e) => setEntry(i, { start_date: text(e.target.value) })} />
            </Field>
            <Field label="End (as written)">
              <input value={entry.end_date ?? ""} disabled={entry.is_current} onChange={(e) => setEntry(i, { end_date: text(e.target.value) })} />
            </Field>
            <Field label="Evidence type of this entry">
              <EvidenceSelect value={entry.evidence_type} onChange={(v) => setEntry(i, { evidence_type: v })} />
            </Field>
            <label className="inline">
              <input type="checkbox" checked={entry.is_current} onChange={(e) => setEntry(i, { is_current: e.target.checked })} />
              Current
            </label>
          </div>
          <h3 style={{ marginTop: ".75rem" }}>Bullets</h3>
          <div className="stack">
            {entry.bullets.map((b, j) => (
              <div key={b.id} className="card flat">
                <textarea value={b.text} onChange={(e) => setBullet(i, j, { text: e.target.value })} />
                <div className="row between" style={{ marginTop: ".4rem" }}>
                  <div style={{ minWidth: 220 }}>
                    <EvidenceSelect value={b.evidence_type} onChange={(v) => setBullet(i, j, { evidence_type: v })} />
                  </div>
                  <button className="danger small" onClick={() => setEntry(i, { bullets: entry.bullets.filter((_, k) => k !== j) })}>
                    Remove
                  </button>
                </div>
              </div>
            ))}
            <div>
              <button
                className="small"
                onClick={() => setEntry(i, { bullets: [...entry.bullets, { id: newId(), text: "", evidence_type: entry.evidence_type }] })}
              >
                Add bullet
              </button>
            </div>
          </div>
        </Card>
      ))}
      <div>
        <button
          onClick={() =>
            onChange({
              ...value,
              entries: [
                ...value.entries,
                { id: newId(), kind: "experience", title: null, organization: null, location: null, start_date: null, end_date: null, is_current: false, evidence_type: null, bullets: [] },
              ],
            })
          }
        >
          Add entry
        </button>
      </div>

      <Card title="Skills">
        <div className="stack">
          {value.skills.map((s, i) => (
            <div key={s.id} className="grid3">
              <Field label="Skill">
                <input value={s.name} onChange={(e) => setSkill(i, { name: e.target.value })} />
              </Field>
              <Field label="Evidence type">
                <EvidenceSelect value={s.evidence_type} onChange={(v) => setSkill(i, { evidence_type: v })} />
              </Field>
              <Field label="Years used (optional)">
                <input
                  type="number"
                  min={0}
                  step={0.5}
                  value={s.years_used ?? ""}
                  onChange={(e) => setSkill(i, { years_used: e.target.value === "" ? null : Number(e.target.value) })}
                />
              </Field>
              <div style={{ alignSelf: "end" }}>
                <button className="danger small" onClick={() => onChange({ ...value, skills: value.skills.filter((_, k) => k !== i) })}>
                  Remove
                </button>
              </div>
            </div>
          ))}
          <div>
            <button
              className="small"
              onClick={() =>
                onChange({ ...value, skills: [...value.skills, { id: newId(), name: "", category: null, evidence_type: null, years_used: null, last_used: null }] })
              }
            >
              Add skill
            </button>
          </div>
        </div>
      </Card>
    </div>
  );
}
