/**
 * Paige, the syllabus page: the app's assistant character.
 * A sheet of paper with a folded corner and one highlighted line, same as the logo.
 *
 * Every moving part has its own class (see "Paige" in globals.css) so the floating Buddy can blink,
 * bob, walk, wave and talk. Used still (animated=false) as an avatar elsewhere.
 */
export type BuddyMood = "happy" | "reading" | "sleepy" | "excited" | "thinking";

const INK = "#18203A";

export default function Mascot({
  className = "h-16 w-16",
  mood = "happy",
  look = { x: 0, y: 0 },
  animated = false,
  walking = false,
  talking = false,
}: {
  className?: string;
  mood?: BuddyMood;
  look?: { x: number; y: number };
  animated?: boolean;
  walking?: boolean;
  talking?: boolean;
}) {
  const lx = Math.max(-1, Math.min(1, look.x)) * 1.8;
  const ly = Math.max(-1, Math.min(1, look.y)) * 1.5 + (mood === "reading" ? 2.2 : 0);
  const a = animated;
  return (
    <svg viewBox="0 0 64 64" className={`overflow-visible ${className}`} role="img" aria-label="Paige, your syllabus buddy">
      <g className={a ? (walking ? "buddy-part buddy-waddle" : mood === "sleepy" ? "" : "buddy-part buddy-bob") : ""}>
        <g transform="rotate(-4 32 34)">
          {/* feet */}
          <ellipse cx="26" cy="59.5" rx="3.8" ry="2.2" fill={INK} className={a && walking ? "buddy-part buddy-step" : ""} />
          <ellipse cx="38" cy="59.5" rx="3.8" ry="2.2" fill={INK} className={a && walking ? "buddy-part buddy-step buddy-step-b" : ""} />

          {/* arms */}
          <path d="M15.5 36 L9.5 42" stroke={INK} strokeWidth="2.4" strokeLinecap="round" className={a && mood === "excited" ? "buddy-part buddy-wave-l" : ""} />
          <path
            d={mood === "thinking" ? "M48.5 36 L53 32 L49 29" : "M48.5 36 L55 30"}
            stroke={INK}
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
            className={a && (mood === "excited" || mood === "happy") ? `buddy-part ${mood === "excited" ? "buddy-wave-r-fast" : "buddy-wave-r"}` : ""}
          />

          {/* the page, with its top-right corner folded over */}
          <path d="M19 7h20l10 10v37a3 3 0 0 1-3 3H19a3 3 0 0 1-3-3V10a3 3 0 0 1 3-3z" fill="#fff" stroke={INK} strokeWidth="2" strokeLinejoin="round" />
          <path d="M39 7v7a3 3 0 0 0 3 3h7" fill="#DDE1EA" stroke={INK} strokeWidth="2" strokeLinejoin="round" />

          {/* a couple of lines of "syllabus" text */}
          <rect x="21" y="12" width="12" height="2" rx="1" fill="#8A92A6" />
          <rect x="21" y="16" width="8" height="2" rx="1" fill="#C3C8D4" />

          {/* the highlighted line, like the logo */}
          <rect x="20.5" y="42" width="23" height="4.5" rx="1.2" fill="#FFE14D" />
          <rect x="22" y="43.5" width="15" height="1.6" rx="0.8" fill="#8A6F00" opacity="0.45" />
          <rect x="21" y="50" width="18" height="2" rx="1" fill="#C3C8D4" />

          {/* cheeks */}
          {(mood === "happy" || mood === "excited") && (
            <>
              <circle cx="23" cy="34" r="2" fill="#F4A3A3" opacity="0.75" />
              <circle cx="41" cy="34" r="2" fill="#F4A3A3" opacity="0.75" />
            </>
          )}

          {/* eyes */}
          {mood === "sleepy" ? (
            <path d="M24 28q2.5 2 5 0M35 28q2.5 2 5 0" stroke={INK} strokeWidth="1.9" fill="none" strokeLinecap="round" />
          ) : mood === "excited" ? (
            <path d="M24 29q2.5-3 5 0M35 29q2.5-3 5 0" stroke={INK} strokeWidth="2" fill="none" strokeLinecap="round" />
          ) : (
            <g className={a ? "buddy-part buddy-blink" : ""}>
              <ellipse cx={26.5 + lx} cy={27.5 + ly} rx="2.4" ry="2.8" fill={INK} />
              <ellipse cx={37.5 + lx} cy={27.5 + ly} rx="2.4" ry="2.8" fill={INK} />
              <circle cx={27.3 + lx} cy={26.5 + ly} r="0.8" fill="#fff" />
              <circle cx={38.3 + lx} cy={26.5 + ly} r="0.8" fill="#fff" />
            </g>
          )}

          {/* mouth */}
          {talking ? (
            <ellipse cx="32" cy="35.5" rx="2.6" ry="2" fill={INK} className={a ? "buddy-part buddy-talk" : ""} />
          ) : mood === "excited" ? (
            <path d="M28 34h8q-0.5 4.5-4 4.5t-4-4.5z" fill={INK} />
          ) : mood === "happy" ? (
            <path d="M28.5 34q3.5 3.5 7 0" stroke={INK} strokeWidth="1.9" fill="none" strokeLinecap="round" />
          ) : mood === "sleepy" ? (
            <ellipse cx="32" cy="35.5" rx="1.6" ry="1.2" fill={INK} />
          ) : (
            <path d="M29.5 35.5h5" stroke={INK} strokeWidth="1.9" strokeLinecap="round" />
          )}
        </g>
      </g>

      {/* Zzz while napping */}
      {a && mood === "sleepy" && (
        <g fill="#5B6478" fontFamily="var(--font-display), sans-serif" fontWeight="800">
          <text x="50" y="8" fontSize="9" className="buddy-part buddy-z">
            z
          </text>
          <text x="55" y="2" fontSize="7" className="buddy-part buddy-z buddy-z-b">
            z
          </text>
        </g>
      )}
      {/* thinking dots */}
      {a && mood === "thinking" && (
        <g fill="#2440C9">
          {[0, 1, 2].map((i) => (
            <circle key={i} cx={50 + i * 5} cy="4" r="1.8" className="buddy-part buddy-dot" style={{ animationDelay: `${i * 0.15}s` }} />
          ))}
        </g>
      )}
    </svg>
  );
}
