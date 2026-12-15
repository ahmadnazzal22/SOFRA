import Link from "next/link";
import "./wordmark.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("wm-");

/**
 * Temporary wordmark. SOFRA's logo is deliberately not designed yet, so this is
 * typography only: the approved name plus a fine clay rule.
 */
export function Wordmark({ href = "/" }: { href?: string }) {
  return (
    // Prefetching "/" from a chat page mounts a hidden twin of the whole
    // conversation tree (duplicate element ids), so navigate on click only.
    <Link href={href} prefetch={false} className={s.wordmark}>
      <span className={s.name}>سُفرة</span>
      <span className={s.rule} aria-hidden="true" />
      <span className={s.latin}>SOFRA</span>
    </Link>
  );
}
