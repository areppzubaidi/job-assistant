import { EVIDENCE, type Entry, type ProfileData } from "@/lib/types";

function dates(e: Entry): string {
  const end = e.is_current ? "Present" : e.end_date ?? "";
  return [e.start_date, end].filter(Boolean).join(" – ");
}

/** Compact read-only resume. Bullets whose text differs from `compareTo` (by id) are highlighted. */
export default function ResumeView({ profile, compareTo }: { profile: ProfileData; compareTo?: ProfileData }) {
  const original = new Map<string, string>();
  compareTo?.entries.forEach((e) => e.bullets.forEach((b) => original.set(b.id, b.text)));
  const evLabel = (v: string | null) => EVIDENCE.find((x) => x.value === v)?.label ?? "untagged";
  const c = profile.contact;
  const contact = [c.location, c.phone, c.email, ...c.links].filter(Boolean).join(" | ");

  return (
    <div>
      {c.name && <div className="name">{c.name}</div>}
      {contact && <div className="contact small">{contact}</div>}
      {profile.summary && (
        <>
          <h4>SUMMARY</h4>
          <div>{profile.summary}</div>
        </>
      )}
      {profile.entries.length > 0 && <h4>ENTRIES</h4>}
      {profile.entries.map((e) => (
        <div key={e.id} style={{ marginBottom: ".4rem" }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: ".5rem" }}>
            <strong>{[e.organization ?? e.title, e.location].filter(Boolean).join(", ")}</strong>
            <span>{dates(e)}</span>
          </div>
          <div>
            <em>{e.organization && e.title ? e.title : ""}</em>{" "}
            <span className="small muted">[{e.kind} · {evLabel(e.evidence_type)}]</span>
          </div>
          <ul>
            {e.bullets.map((b) => (
              <li key={b.id} className={compareTo && original.get(b.id) !== b.text ? "changed" : ""}>
                {b.text}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {profile.skills.length > 0 && (
        <>
          <h4>SKILLS</h4>
          {EVIDENCE.map((o) => {
            const names = profile.skills.filter((s) => s.evidence_type === o.value).map((s) => s.name);
            return names.length ? (
              <div key={o.value}>
                <strong>{o.label}:</strong> {names.join(", ")}
              </div>
            ) : null;
          })}
        </>
      )}
    </div>
  );
}
