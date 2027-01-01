import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // `pg` is only used for local development against a plain Postgres (see
  // scripts/local-db.mjs). It resolves some of its internals with dynamic
  // requires, which break when bundled, so leave it as a runtime require.
  // Production uses the Neon HTTP driver and never loads this.
  serverExternalPackages: ["pg"],
  // "Apa kata mereka?" was at /suara before it became the home page. The query goes along.
  redirects: async () => [
    { source: "/suara", destination: "/", permanent: false },
    { source: "/suara/teks", destination: "/", permanent: false },
  ],
  // `next dev` opened from a phone on the same Wi-Fi: the Mac's LAN address
  // (any, as the router hands them out) or its Bonjour name. /kurasi asks for
  // KURASI_PASSWORD there (src/middleware.ts).
  allowedDevOrigins: ["192.168.*.*", "*.local"],
};

export default nextConfig;
