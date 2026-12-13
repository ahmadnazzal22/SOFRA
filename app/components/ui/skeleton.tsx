import "./ui.css";
import { cssNamespace } from "@/app/lib/css";

const s = cssNamespace("ui-");

// A strict CSP blocks inline style attributes. The primitive's callers use a
// small fixed set of dimensions, so those live as stylesheet classes and the
// public prop names remain for compatibility.
function widthClass(width: string | number | undefined): string {
  return width === "60%" ? s.skeletonW60 : s.skeletonWFull;
}

function heightClass(height: string | number | undefined): string {
  return height === 12 || height === "12px" ? s.skeletonH12 : s.skeletonH16;
}

export function Skeleton({
  width,
  height = 16,
  radius,
  className,
}: {
  width?: string | number;
  height?: string | number;
  radius?: string | number;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={[
        s.skeleton,
        widthClass(width),
        heightClass(height),
        radius ? s.skeletonRounded : "",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    />
  );
}

export function SkeletonText({ lines = 3 }: { lines?: number }) {
  return (
    <span className={s.skeletonText}>
      {Array.from({ length: lines }).map((_, index) => (
        <Skeleton
          key={index}
          height={12}
          width={index === lines - 1 ? "60%" : "100%"}
        />
      ))}
    </span>
  );
}
