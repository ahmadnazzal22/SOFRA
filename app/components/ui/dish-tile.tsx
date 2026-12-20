import { dishInitial, dishTone } from "@/app/lib/clean";
import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

/**
 * The catalogue has no photography, so dishes get a deterministic "plate"
 * instead of a stock image: a tinted disc with the dish's first letter and a
 * fine diagonal hatch. Same dish name → same colour, everywhere.
 */
// Tone colours live in ui.css as [data-tone] rules: a strict CSP blocks inline
// style attributes, and the deterministic bucket is already provided by
// dishTone(). Keep only the bucket here so styling stays in the stylesheet.

export function DishTile({
  name,
  large,
  className,
}: {
  name: string;
  large?: boolean;
  className?: string;
}) {
  return (
    <span
      className={[s.tile, large ? s.tileLg : "", className].filter(Boolean).join(" ")}
      data-tone={String(dishTone(name))}
      aria-hidden="true"
    >
      <span className={s.tileLetter}>{dishInitial(name)}</span>
    </span>
  );
}
