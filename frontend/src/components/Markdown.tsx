/** Renders the small subset of Markdown the AI uses: headings, bullet/numbered lists and **bold**. */
function inline(text: string) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : <span key={i}>{part}</span>,
  );
}

export default function Markdown({ text, size = "sm" }: { text: string; size?: "sm" | "md" }) {
  const blocks: React.ReactNode[] = [];
  let list: string[] = [];
  const flush = () => {
    if (list.length) {
      blocks.push(
        <ul key={blocks.length} className="my-1.5 list-disc space-y-1 pl-5 marker:text-ink-faint">
          {list.map((li, i) => (
            <li key={i}>{inline(li)}</li>
          ))}
        </ul>,
      );
      list = [];
    }
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const bullet = line.match(/^(?:[*•-]|\d+\.)\s+(.*)$/);
    if (bullet) {
      list.push(bullet[1]);
      continue;
    }
    flush();
    if (!line) continue;
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    blocks.push(
      heading ? (
        <h3 key={blocks.length} className={size === "md" ? "mb-1 mt-6 font-display text-2xl font-extrabold first:mt-0" : "mt-3 font-bold"}>
          {inline(heading[1].replace(/\*\*/g, ""))}
        </h3>
      ) : (
        <p key={blocks.length} className="my-1.5">
          {inline(line)}
        </p>
      ),
    );
  }
  flush();
  return <div className={size === "md" ? "text-[15px] leading-relaxed" : ""}>{blocks}</div>;
}
