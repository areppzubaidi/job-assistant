"use client";
import type { ReactNode } from "react";
import { errorMessage } from "@/lib/api";

export function Card({ title, actions, children }: { title?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      {(title || actions) && (
        <div className="card-head">
          {title ? <h2>{title}</h2> : <span />}
          {actions && <div className="row">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export type Tone = "ok" | "warn" | "bad" | "info" | "muted";
export function Badge({ tone = "muted", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge ${tone === "muted" ? "" : tone}`}>{children}</span>;
}

export function Alert({ tone, children }: { tone: "ok" | "warn" | "bad" | "info"; children: ReactNode }) {
  return <div className={`alert ${tone}`}>{children}</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  return <Alert tone="bad">{errorMessage(error)}</Alert>;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
    </label>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return <p className="muted">{what}…</p>;
}

export function pct(n: number | null | undefined): string {
  return n === null || n === undefined ? "n/a" : `${Math.round(n * 100)}%`;
}

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function statusTone(s: string): Tone {
  if (["met", "extracted", "parsed", "approved", "accepted", "passed"].includes(s)) return "ok";
  if (["partial", "pending", "in_review", "generating", "parsing", "extracting", "uploaded", "edited"].includes(s)) return "warn";
  if (["missing", "failed", "rejected"].includes(s)) return "bad";
  return "muted";
}

export function bandTone(b: string): Tone {
  return b === "strong" || b === "good" ? "ok" : b === "partial" ? "warn" : b === "low" ? "bad" : "muted";
}

export function label(s: string): string {
  return s.replace(/_/g, " ");
}
