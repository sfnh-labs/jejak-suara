/**
 * The /kurasi password for `next dev` reached over the LAN (a phone on the
 * same Wi-Fi), where Cloudflare Access is not in front of it. Set
 * KURASI_PASSWORD in web/.env.local; unset, /kurasi stays open as before.
 *
 * Signing in sets a cookie holding a hash of the password, which the
 * middleware recomputes: changing the password signs every device out.
 * Runs in the middleware (edge) and in a server action (node): Web Crypto only.
 */

export const PASSWORD_COOKIE = "kurasi_pass";
export const PASSWORD_MAX_AGE = 60 * 60 * 24 * 90;

export async function passwordToken(password: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`jejak-suara/kurasi\n${password}`));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Equal strings, compared in time that does not depend on where they differ. */
export function sameToken(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

/** Where to go after signing in: a /kurasi path, never another site. */
export function safeNext(next: unknown): string {
  const s = typeof next === "string" ? next : "";
  return /^\/kurasi(\/|\?|$)/.test(s) ? s : "/kurasi";
}
