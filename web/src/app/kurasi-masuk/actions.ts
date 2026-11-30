"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { isCurationHost } from "@/lib/localDb";
import { PASSWORD_COOKIE, PASSWORD_MAX_AGE, passwordToken, safeNext, sameToken } from "@/lib/kurasiPassword";

/** Check the /kurasi password; right, a cookie for 90 days and on to where it was going. */
export async function masuk(form: FormData): Promise<void> {
  if (!isCurationHost()) return;
  const password = process.env.KURASI_PASSWORD;
  const next = safeNext(form.get("next"));
  if (!password) redirect(next);
  const want = await passwordToken(password);
  if (!sameToken(await passwordToken(String(form.get("password") ?? "")), want)) {
    // A second per wrong guess: slow enough that guessing on the LAN goes nowhere.
    await new Promise((r) => setTimeout(r, 1000));
    redirect(`/kurasi-masuk?salah=1&next=${encodeURIComponent(next)}`);
  }
  (await cookies()).set(PASSWORD_COOKIE, want, { httpOnly: true, sameSite: "lax", path: "/", maxAge: PASSWORD_MAX_AGE });
  redirect(next);
}
