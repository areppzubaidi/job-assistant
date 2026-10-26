"use client";
import { Alert, Badge, Card, bandTone, label, pct, statusTone } from "@/components/ui";
import { CATEGORIES, type MatchResult } from "@/lib/types";

export default function MatchReport({ result }: { result: MatchResult }) {
  const score = result.overall_score;
  return (
    <div className="stack">
      <Card>
        <div className="row between">
          <div>
            <div className="score">{score === null ? "n/a" : `${score}%`}</div>
            <div className="muted small">resume-to-job alignment estimate</div>
          </div>
          <div className="row">
            <Badge tone={bandTone(result.band)}>{result.band} match</Badge>
            {result.professional_years !== null && <Badge tone="info">{result.professional_years} yrs professional experience</Badge>}
          </div>
        </div>
        <p className="small muted" style={{ marginTop: ".75rem" }}>{result.disclaimer}</p>
      </Card>

      {result.flagged_gaps.length > 0 && (
        <Alert tone="bad">
          <strong>Mandatory requirements not fully met</strong> (shown regardless of the overall score):
          <ul style={{ margin: ".3rem 0 0 1.1rem", padding: 0 }}>
            {result.flagged_gaps.map((g) => (
              <li key={g.requirement_id}>
                {g.text} <Badge tone={statusTone(g.status)}>{g.status}</Badge>
              </li>
            ))}
          </ul>
        </Alert>
      )}

      <Card title="Breakdown by category">
        <div className="stack">
          {result.categories.map((c) => (
            <div key={c.category}>
              <div className="row between small">
                <span>{label(c.category)} <span className="muted">(weight {c.weight})</span></span>
                <span>{c.included ? pct(c.score) : "excluded"}</span>
              </div>
              <div className={`bar ${c.included ? "" : "excluded"}`}>
                <div style={{ width: c.included ? `${Math.round((c.score ?? 0) * 100)}%` : "0%" }} />
              </div>
              {!c.included && c.reason && <div className="small muted">{c.reason}</div>}
            </div>
          ))}
        </div>
      </Card>

      <Card title="Requirement by requirement">
        <div className="stack">
          {CATEGORIES.map((cat) => {
            const rows = result.results.filter((r) => r.category === cat);
            if (!rows.length) return null;
            return (
              <div key={cat}>
                <h3>{label(cat)}</h3>
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr><th>Requirement</th><th>Status</th><th>Credit</th><th>Why, and the evidence</th></tr>
                    </thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.requirement_id}>
                          <td>
                            {r.text} <Badge tone={r.kind === "mandatory" ? "info" : "muted"}>{r.kind}</Badge>
                          </td>
                          <td><Badge tone={statusTone(r.status)}>{label(r.status)}</Badge></td>
                          <td>{r.status === "not_applicable" ? "–" : pct(r.credit)}</td>
                          <td>
                            <div className="small">{r.explanation}</div>
                            {r.evidence.map((e) => (
                              <div key={e.id} className="small muted">
                                {e.kind}: “{e.label}” {e.evidence_type && <Badge>{label(e.evidence_type)}</Badge>}
                              </div>
                            ))}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      <div className="small muted">
        {result.notes.map((n) => <p key={n}>{n}</p>)}
        <p>Scoring algorithm {result.algorithm_version}.</p>
      </div>
    </div>
  );
}
