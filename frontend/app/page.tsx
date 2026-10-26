"use client";
import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function Home() {
  const [status, setStatus] = useState("checking...");

  useEffect(() => {
    fetch(`${API}/ready`)
      .then((r) => (r.ok ? "API ready" : "API unavailable"))
      .catch(() => "API unreachable")
      .then(setStatus);
  }, []);

  return (
    <main>
      <h1>Job Search &amp; Resume Assistant</h1>
      <p>Slice 0 skeleton. Backend status: {status}</p>
    </main>
  );
}
