export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : "Request failed");
    this.status = status;
    this.detail = detail;
  }
}

type Options = Omit<RequestInit, "body"> & { json?: unknown; body?: BodyInit | null };

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const { json, headers, body, ...rest } = options;
  const extra: Record<string, string> = json !== undefined ? { "Content-Type": "application/json" } : {};
  const res = await fetch(`${API_URL}${path}`, {
    ...rest,
    credentials: "include",
    headers: { ...extra, ...((headers as Record<string, string> | undefined) ?? {}) },
    body: json !== undefined ? JSON.stringify(json) : body,
  });
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const detail =
      data && typeof data === "object" && "detail" in (data as Record<string, unknown>)
        ? (data as Record<string, unknown>).detail
        : data;
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

/** GET that treats 404 as "nothing there yet". */
export async function apiOrNull<T>(path: string): Promise<T | null> {
  try {
    return await api<T>(path);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  }
}

export async function download(path: string, filename: string): Promise<void> {
  const res = await fetch(`${API_URL}${path}`, { credentials: "include" });
  if (!res.ok) throw new ApiError(res.status, "Download failed");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

type Validation = { loc?: unknown[]; msg?: string };

export function errorMessage(e: unknown): string {
  if (!(e instanceof ApiError)) return e instanceof Error ? e.message : "Something went wrong";
  const d = e.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) {
    return (d as Validation[]).map((v) => `${(v.loc ?? []).slice(1).join(".")}: ${v.msg ?? "invalid"}`).join("; ");
  }
  if (d && typeof d === "object") {
    const o = d as { message?: string; issues?: { message: string }[]; missing?: string[]; problems?: string[] };
    const parts = [o.message ?? "Request failed"];
    if (o.issues) parts.push(o.issues.map((i) => i.message).join("; "));
    if (o.missing) parts.push("Missing evidence type: " + o.missing.join(", "));
    if (o.problems) parts.push(o.problems.join("; "));
    return parts.join(". ");
  }
  return "Request failed";
}

export function newId(): string {
  // Math.random() is not a random source for identifiers (SonarQube typescript:S2245).
  // `typeof x === "function"` instead of `"x" in c`: `in` narrows the object to never in the
  // branch where the property is absent, which turns the fallback into a type error.
  const c: Crypto | undefined = typeof crypto !== "undefined" ? crypto : undefined;
  if (c && typeof c.randomUUID === "function") return c.randomUUID().replace(/-/g, "");
  if (c && typeof c.getRandomValues === "function") {
    const bytes = new Uint8Array(16);
    c.getRandomValues(bytes);
    return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  }
  throw new Error("crypto.getRandomValues is required to create an id");
}
