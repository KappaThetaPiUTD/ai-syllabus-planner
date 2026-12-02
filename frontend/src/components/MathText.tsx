"use client";

import katex from "katex";
import "katex/dist/katex.min.css";

function render(tex: string, display: boolean) {
  return katex.renderToString(tex, { displayMode: display, throwOnError: false, strict: "ignore", output: "html" });
}

/** Text with inline LaTeX between single dollar signs, e.g. "runs in $O(n \log n)$". Also handles **bold**. */
export function MathText({ text, className }: { text: string; className?: string }) {
  const parts = (text || "").split(/(\$[^$\n]+\$)/g);
  return (
    <span className={className}>
      {parts.map((p, i) =>
        p.length > 2 && p.startsWith("$") && p.endsWith("$") ? (
          <span key={i} dangerouslySetInnerHTML={{ __html: render(p.slice(1, -1), false) }} />
        ) : (
          p.split(/(\*\*[^*]+\*\*)/g).map((q, j) =>
            q.startsWith("**") && q.endsWith("**") ? <strong key={`${i}-${j}`}>{q.slice(2, -2)}</strong> : <span key={`${i}-${j}`}>{q}</span>,
          )
        ),
      )}
    </span>
  );
}

/** A display-style formula. */
export function Formula({ tex }: { tex: string }) {
  return <div className="overflow-x-auto py-1" dangerouslySetInnerHTML={{ __html: render(tex, true) }} />;
}
