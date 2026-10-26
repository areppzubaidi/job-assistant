"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { api } from "@/lib/api";
import type { User } from "@/lib/types";

const LINKS = [
  { href: "/", label: "Overview" },
  { href: "/resume", label: "Resume" },
  { href: "/jobs", label: "Jobs" },
  { href: "/applications", label: "Applications" },
  { href: "/settings", label: "Settings" },
];

export default function Shell({ user, children }: { user: User; children: ReactNode }) {
  const path = usePathname() ?? "";
  const router = useRouter();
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
