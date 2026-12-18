// Next.js config for the Job Assistant web tier.
//
// THE ONE STRUCTURAL DECISION IN THIS APP'S HOSTING: /api is proxied to the API
// Service INSIDE the cluster, so a browser only ever talks to ONE origin.
//
// WHY: the production deployment is published with a Cloudflare *quick* tunnel, and a quick
// tunnel forwards to exactly one service. Without this rewrite the browser would have to
// reach the API directly, which means a second public host, which a quick tunnel cannot
// provide. With it, the web tier serves the HTML *and* the API on the same origin:
//
//     browser -> https://<tunnel>  -> web:3000  -> /api/*  -> http://api:8000/*
//
// Consequences worth knowing before changing anything here:
//
//   * The Kubernetes Services must be named exactly `web` and `api`. Namespace DNS isolates
//     them, so the same two names are valid in `job-assistant` and `job-assistant-staging`.
//   * No ingress and no CORS are needed: every request is same-origin.
//   * NEXT_PUBLIC_API_URL=/api is baked in at image build time (it is a client-side variable),
//     so ONE image serves both environments -- nobody has to rebuild the frontend for staging.
//
// `http://api:8000` is not resolved at build time. It is written into .next/routes-manifest.json
// and resolved by the standalone Node server at request time, inside the pod, where the
// `api` Service name resolves through CoreDNS.
/** @type {import('next').NextConfig} */
module.exports = {
  output: "standalone",
  eslint: { ignoreDuringBuilds: true },

  // Security headers — the ZAP baseline scan (2026-12-18) reported six missing:
  // CSP, anti-clickjacking, COEP, COOP, CORP, Permissions-Policy, plus the
  // X-Powered-By leak and X-Content-Type-Options nosniff.
  //
  // CSP keeps 'unsafe-inline' because Next.js inlines the hydration payload and
  // styles; a nonce would need middleware. Everything this app loads is
  // same-origin (the /api rewrite below), so 'self' is enough everywhere else.
  // COEP require-corp is safe here for the same reason: no third-party assets.
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=()" },
          { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
          { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
          { key: "Cross-Origin-Embedder-Policy", value: "require-corp" },
          { key: "Content-Security-Policy", value: "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" },
        ],
      },
    ];
  },
  async rewrites() {
    return [
      // /api/health -> http://api:8000/health
      // The `/api` prefix is stripped; the FastAPI app mounts its routers at the root
      // (/auth/*, /jobs/*, ...) and its probes at /health and /ready.
      { source: "/api/:path*", destination: "http://api:8000/:path*" },
    ];
  },
};
