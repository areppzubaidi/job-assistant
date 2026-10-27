"use client";
import Link from "next/link";
import { useState } from "react";
import { Alert, Badge, Card, ErrorBox, Loading, fmtDate, label } from "@/components/ui";
import { api } from "@/lib/api";
import { useAction, useLoad } from "@/lib/hooks";
import type { NotificationOut, NotificationSettings } from "@/lib/types";

export default function NotificationsPage() {
  const notes = useLoad(() => api<NotificationOut[]>("/notifications?limit=100"), []);
  const prefs = useLoad(() => api<NotificationSettings>("/notification-settings"), []);
  const [open, setOpen] = useState<string | null>(null);
  const act = useAction();

  async function markRead(id: string) {
    await act.run(() => api(`/notifications/${id}/read`, { method: "POST" }));
    void notes.reload();
  }
  async function readAll() {
    await act.run(() => api("/notifications/read-all", { method: "POST" }));
    void notes.reload();
  }
  async function setEmail(on: boolean) {
    await act.run(() => api("/notification-settings", { method: "PUT", json: { email_alerts: on } }));
    void prefs.reload();
  }

  return (
    <div className="stack">
      <div>
        <h1>Notifications</h1>
        <p className="muted">New matches from your feeds, daily digests and follow-up reminders.</p>
      </div>

      <Card title="Email alerts">
        {prefs.data && (
          <div className="stack">
            <label className="inline">
              <input type="checkbox" checked={prefs.data.email_alerts} disabled={act.busy || !prefs.data.email_configured} onChange={(e) => setEmail(e.target.checked)} />
              Also email me my notifications
            </label>
            {!prefs.data.email_configured && (
              <Alert tone="info">Email is not set up on this server (SMTP_HOST and SMTP_FROM). In-app notifications still work.</Alert>
            )}
          </div>
        )}
      </Card>

      <Card title="Inbox" actions={<button onClick={readAll} disabled={act.busy || !notes.data?.some((n) => !n.read)}>Mark all read</button>}>
        <ErrorBox error={notes.error || act.error} />
        {notes.loading ? (
          <Loading />
        ) : notes.data?.length ? (
          <div className="stack">
            {notes.data.map((n) => (
              <div key={n.id} className="card flat">
                <div className="row between">
                  <div>
                    {!n.read && <Badge tone="info">new</Badge>} <Badge>{label(n.kind)}</Badge>{" "}
                    <strong>{n.title}</strong>
                    <div className="small muted">{fmtDate(n.created_at)}</div>
                  </div>
                  <div className="row">
                    {n.link && <Link href={n.link} onClick={() => !n.read && markRead(n.id)}>Open</Link>}
                    <button className="small" onClick={() => setOpen(open === n.id ? null : n.id)}>{open === n.id ? "Hide" : "Details"}</button>
                    {!n.read && <button className="small" onClick={() => markRead(n.id)}>Mark read</button>}
                  </div>
                </div>
                {open === n.id && <pre className="small" style={{ whiteSpace: "pre-wrap", margin: ".5rem 0 0" }}>{n.body}</pre>}
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">Nothing yet. Add a feed and a search profile under Discover.</p>
        )}
      </Card>
    </div>
  );
}
