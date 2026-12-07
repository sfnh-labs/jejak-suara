"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

/**
 * Points the address at what the page now shows, without moving the page.
 * The new-name drawer moves on to the next name after a decision; this makes
 * the address name it too, so the decision after that is reported against
 * the right name and a reload opens the same drawer.
 */
export function ReplaceUrl({ href }: { href: string }) {
  const router = useRouter();
  useEffect(() => {
    if (`${location.pathname}${location.search}` !== href) router.replace(href, { scroll: false });
  }, [href, router]);
  return null;
}
