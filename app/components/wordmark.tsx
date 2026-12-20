import { useI18n } from "./locale-provider";

/**
 * Temporary typographic wordmark. SOFRA's logo is deliberately not designed
 * yet, so this is the approved name plus a fine clay rule.
 */
export function Wordmark({ compact }: { compact?: boolean }) {
  const { t } = useI18n();
  return (
    <span className="cluster" style={{ gap: 10 }}>
      <span
        aria-hidden
        style={{
          display: "grid",
          placeItems: "center",
          width: 34,
          height: 34,
          borderRadius: 10,
          background: "var(--primary)",
          color: "var(--ink-inverse)",
          fontWeight: 700,
          fontFamily: "var(--font-display-family)",
        }}
      >
        س
      </span>
      <span className="stack stack-sm" style={{ gap: 0 }}>
        <span
          style={{
            fontFamily: "var(--font-display-family)",
            fontWeight: 700,
            fontSize: "1.05rem",
            lineHeight: 1.1,
          }}
        >
          {t("app.name")}
        </span>
        {!compact ? (
          <span
            style={{
              fontSize: "0.7rem",
              letterSpacing: "0.16em",
              textTransform: "uppercase",
              opacity: 0.75,
            }}
          >
            {t("app.partner")}
          </span>
        ) : null}
      </span>
    </span>
  );
}
