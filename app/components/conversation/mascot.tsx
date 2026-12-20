"use client";

/**
 * The SOFRA host: one character, one silhouette.
 *
 * Everything is inline SVG — no model download, no canvas loop — so the
 * character ships with the page and animates on the compositor. The body is a
 * single ivory ceramic form standing on a brass-rimmed plate; the green apron
 * and the brass band are part of that same form, not separate figures.
 *
 * Moods come from the conversation state and only change posture and props:
 * idle, listening, thinking, happy, carrying (the bill) and sorry (a failed
 * turn). Only one face layer is visible at a time; see mascot.css.
 */
import "./mascot.css";

export type MascotMood =
  | "idle"
  | "listening"
  | "thinking"
  | "happy"
  | "carrying"
  | "sorry";

const BODY =
  "M130 34c-38 0-66 38-66 92 0 64 28 118 66 118s66-54 66-118c0-54-28-92-66-92Z";

export function Mascot({ mood = "idle" }: { mood?: MascotMood }) {
  return (
    <div className={`cnv-mascot cnv-mascot--${mood}`} data-mood={mood}>
      <svg
        className="cnv-mascot-svg"
        viewBox="0 0 260 300"
        aria-hidden="true"
        focusable="false"
      >
        <defs>
          <radialGradient id="cnvBody" cx="36%" cy="16%" r="88%">
            <stop offset="0%" stopColor="#fffdf8" />
            <stop offset="52%" stopColor="#f9f2e1" />
            <stop offset="100%" stopColor="#e4d6b7" />
          </radialGradient>
          <linearGradient id="cnvApron" x1="0.1" y1="0" x2="0.6" y2="1">
            <stop offset="0%" stopColor="#2c7059" />
            <stop offset="100%" stopColor="#174c3c" />
          </linearGradient>
          <linearGradient id="cnvBrass" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#f1d9ac" />
            <stop offset="55%" stopColor="#d6a85f" />
            <stop offset="100%" stopColor="#ad7f3c" />
          </linearGradient>
          <radialGradient id="cnvPlate" cx="50%" cy="28%" r="72%">
            <stop offset="0%" stopColor="#fffdf7" />
            <stop offset="100%" stopColor="#dfd0b0" />
          </radialGradient>
          <clipPath id="cnvBodyClip">
            <path d={BODY} />
          </clipPath>
        </defs>

        {/* plate the character stands on — stays put while the body floats */}
        <ellipse cx="130" cy="258" rx="72" ry="14" fill="#0e3529" opacity="0.14" />
        <ellipse
          cx="130"
          cy="252"
          rx="66"
          ry="13"
          fill="url(#cnvPlate)"
          stroke="url(#cnvBrass)"
          strokeWidth="2"
        />
        <ellipse cx="130" cy="251" rx="48" ry="8.5" fill="#f2ead6" opacity="0.85" />

        <g className="cnv-mascot-float">
          {/* headband + its little plate emblem */}
          <path
            d="M68 88q62-52 124 0"
            stroke="url(#cnvBrass)"
            strokeWidth="5.5"
            strokeLinecap="round"
            fill="none"
          />
          <ellipse
            cx="130"
            cy="62"
            rx="10"
            ry="6.5"
            fill="#fffdf7"
            stroke="url(#cnvBrass)"
            strokeWidth="2"
          />

          {/* arms */}
          <path
            className="cnv-mascot-arm"
            d="M72 182c-18 8-24 24-18 36"
            stroke="#1f5b48"
            strokeWidth="15"
            strokeLinecap="round"
            fill="none"
          />
          <path
            className="cnv-mascot-arm"
            d="M188 182c18 8 24 24 18 36"
            stroke="#1f5b48"
            strokeWidth="15"
            strokeLinecap="round"
            fill="none"
          />
          <circle className="cnv-mascot-hand" cx="52" cy="219" r="9.5" fill="#2c7059" />
          <circle className="cnv-mascot-hand" cx="208" cy="219" r="9.5" fill="#2c7059" />

          {/* one body form */}
          <path d={BODY} fill="url(#cnvBody)" stroke="rgba(23,76,60,0.16)" strokeWidth="1.5" />

          <g clipPath="url(#cnvBodyClip)">
            <path d="M74 206c0-30 26-46 56-46s56 16 56 46v42H74Z" fill="url(#cnvApron)" />
            <path
              d="M74 206c0-30 26-46 56-46s56 16 56 46"
              stroke="url(#cnvBrass)"
              strokeWidth="4"
              fill="none"
            />
            <path d="M130 162v92" stroke="rgba(247,243,233,0.16)" strokeWidth="1.5" />
            <ellipse cx="130" cy="212" rx="13" ry="13" fill="none" stroke="rgba(247,243,233,0.5)" strokeWidth="1.6" />
            <ellipse cx="130" cy="212" rx="6" ry="3" fill="url(#cnvBrass)" />
            <ellipse cx="96" cy="90" rx="12" ry="20" fill="#ffffff" opacity="0.4" transform="rotate(-14 96 90)" />
          </g>

          {/* face */}
          <g className="cnv-mascot-face">
            <g className="cnv-mascot-eye cnv-mascot-eye--left">
              <ellipse cx="108" cy="112" rx="9" ry="12" fill="#14231d" />
              <circle cx="105" cy="106" r="3.2" fill="#ffffff" />
            </g>
            <g className="cnv-mascot-eye cnv-mascot-eye--right">
              <ellipse cx="152" cy="112" rx="9" ry="12" fill="#14231d" />
              <circle cx="149" cy="106" r="3.2" fill="#ffffff" />
            </g>
            <circle cx="86" cy="133" r="9.5" fill="#d6a85f" opacity="0.38" />
            <circle cx="174" cy="133" r="9.5" fill="#d6a85f" opacity="0.38" />
            <path
              className="cnv-mascot-smile"
              d="M119 137q11 10 22 0"
              stroke="#6b4423"
              strokeWidth="4.2"
              strokeLinecap="round"
              fill="none"
            />
            <g className="cnv-mascot-happy-eyes" stroke="#14231d" strokeWidth="4.5" strokeLinecap="round" fill="none">
              <path d="M100 114q8-10 16 0" />
              <path d="M144 114q8-10 16 0" />
            </g>
            <g className="cnv-mascot-laugh">
              <path d="M114 132q16 26 32 0Z" fill="#7a3b2e" />
              <path d="M121 148q9-6 18 0" stroke="#f0a893" strokeWidth="4" strokeLinecap="round" fill="none" />
            </g>
            <g className="cnv-mascot-brows" stroke="#14231d" strokeWidth="4.2" strokeLinecap="round" fill="none">
              <path d="M96 100q11-4 22-6" />
              <path d="M142 94q11-4 22 6" />
            </g>
            <path
              className="cnv-mascot-frown"
              d="M119 146q11-9 22 0"
              stroke="#6b4423"
              strokeWidth="4.2"
              strokeLinecap="round"
              fill="none"
            />
          </g>

          {/* the bill — only when the assistant is carrying it */}
          <g className="cnv-mascot-bill" transform="rotate(7 214 198)">
            <rect
              x="194"
              y="170"
              width="42"
              height="58"
              rx="5"
              fill="#fffdf7"
              stroke="url(#cnvBrass)"
              strokeWidth="2"
            />
            <g stroke="#9aa79f" strokeWidth="2.6" strokeLinecap="round">
              <path d="M203 184h25" />
              <path d="M203 194h25" />
              <path d="M203 204h16" />
            </g>
            <path d="M203 215h25" stroke="#174c3c" strokeWidth="3" strokeLinecap="round" />
          </g>

          {/* mood extras */}
          <g className="cnv-mascot-listen" stroke="url(#cnvBrass)" strokeWidth="4" strokeLinecap="round" fill="none">
            <path d="M34 108a20 20 0 0 0 0 28" />
            <path d="M22 100a34 34 0 0 0 0 44" opacity="0.5" />
            <path d="M226 108a20 20 0 0 1 0 28" />
            <path d="M238 100a34 34 0 0 1 0 44" opacity="0.5" />
          </g>
          <g className="cnv-mascot-dots" fill="url(#cnvBrass)">
            <circle cx="101" cy="32" r="5" />
            <circle cx="130" cy="24" r="5" />
            <circle cx="159" cy="32" r="5" />
          </g>
          <g className="cnv-mascot-spark" fill="url(#cnvBrass)">
            <path d="M40 60l4 11 11 4-11 4-4 11-4-11-11-4 11-4Z" />
            <path d="M226 74l3 8 8 3-8 3-3 8-3-8-8-3 8-3Z" opacity="0.75" />
          </g>
        </g>
      </svg>
    </div>
  );
}
