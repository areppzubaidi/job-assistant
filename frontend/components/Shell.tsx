"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import type { User } from "@/lib/types";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/resume", label: "Resume" },
  { href: "/discover", label: "Discover" },
  { href: "/jobs", label: "Jobs" },
  { href: "/applications", label: "Applications" },
  { href: "/insights", label: "Insights" },
  { href: "/notifications", label: "Notifications" },
  { href: "/settings", label: "Settings" },
];

export default function Shell({ user, children }: { user: User; children: ReactNode }) {
  const path = usePathname() ?? "";
  const router = useRouter();
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    let alive = true;
    const load = () =>
      api<{ count: number }>("/notifications/unread-count")
        .then((r) => alive && setUnread(r.count))
        .catch(() => undefined);
    void load();
    const t = setInterval(load, 60000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [path]);
  const active = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  async function logout() {
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      router.replace("/login");
    }
  }
  return (
    <div className="shell">
      <nav className="nav">
        <div className="brand">Job Assistant</div>
        {LINKS.map((l) => (
          <Link key={l.href} href={l.href} className={active(l.href) ? "active" : ""}>
            {l.label}
            {l.href === "/notifications" && unread > 0 ? ` (${unread})` : ""}
          </Link>
        ))}
        <div className="spacer" />
        <div className="small muted" style={{ padding: "0 .5rem", wordBreak: "break-all" }}>{user.email}</div>
        <button onClick={logout}>Log out</button>
      </nav>
      <main className="content">{children}</main>
    </div>
  );
}
