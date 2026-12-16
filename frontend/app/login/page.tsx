"use client";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Card, ErrorBox, Field } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction } from "@/lib/hooks";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await run(() =>
      api(mode === "login" ? "/auth/login" : "/auth/register", { method: "POST", json: { email, password } }),
    );
    if (ok !== undefined) router.replace("/");
  }

  return (
    <div className="auth stack">
      <div>
        <h1>Job Assistant</h1>
        <p className="muted">Match your resume to jobs and tailor it, without inventing anything.</p>
      </div>
      <Card title={mode === "login" ? "Log in" : "Create account"}>
        <form className="stack" onSubmit={submit}>
          <Field label="Email">
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoComplete="email" />
          </Field>
          <Field label={mode === "register" ? "Password (at least 12 characters)" : "Password"}>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={12}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
            />
          </Field>
          <ErrorBox error={error} />
          <div className="row between">
            <button type="submit" className="primary" disabled={busy}>
              {busy ? "Please wait…" : mode === "login" ? "Log in" : "Create account"}
            </button>
            <button type="button" onClick={() => setMode(mode === "login" ? "register" : "login")}>
              {mode === "login" ? "Need an account?" : "Have an account?"}
            </button>
          </div>
        </form>
      </Card>
    </div>
  );
}
