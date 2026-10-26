"use client";
import { useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import Shell from "@/components/Shell";
import { Loading } from "@/components/ui";
import { api } from "@/lib/api";
import type { User } from "@/lib/types";

export default function AppLayout({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    api<User>("/auth/me")
      .then(setUser)
      .catch(() => router.replace("/login"));
  }, [router]);

  if (!user) {
    return (
      <div className="auth">
        <Loading what="Checking your session" />
      </div>
    );
  }
  return <Shell user={user}>{children}</Shell>;
}
