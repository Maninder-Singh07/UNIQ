import { InsightPanel } from "@/components/ui/Panels";
import { cn } from "@/lib/utils";
import type { Roadmap } from "@/types/api";

const prioTone: Record<string, string> = {
  High: "tag-red",
  Medium: "tag-amber",
  Optional: "tag-neutral",
};

/** Backend may send a word priority or a numeric order (verified records). */
function priorityLabel(priority: string | number): string {
  return typeof priority === "number" ? `Step ${priority}` : priority;
}

export function RoadmapPanel({ roadmap }: { roadmap: Roadmap }) {
  return (
    <div className="mt-6 space-y-5">
      <span className="tag tag-blue text-sm">Action roadmap — no admission percentage</span>
      <p className="rounded-md border border-blue/25 bg-blue-wash p-4 text-sm leading-relaxed text-ink-soft">
        {roadmap.summary}
      </p>
      <div className="grid gap-4 md:grid-cols-2">
        <InsightPanel
          tone="green"
          title="Current strengths"
          points={roadmap.strengths}
          empty="No strengths returned. Add scores or check the official course page."
        />
        <InsightPanel
          tone="amber"
          title="Gaps to close"
          points={roadmap.gaps}
          empty="No gaps returned in UniQ data. That is not a guarantee you meet every requirement."
        />
      </div>
      <div>
        <p className="mb-2.5 font-serif text-base font-semibold">
          Your action roadmap, by priority
        </p>
        <ol className="space-y-2.5">
          {roadmap.items.map((item, i) => (
            <li key={i} className="flex items-start gap-3.5 well p-4">
              <span
                className={cn(
                  "tag mt-0.5 flex-none text-[10px] uppercase tracking-wider",
                  prioTone[String(item.priority)] ?? "tag-neutral"
                )}
              >
                {priorityLabel(item.priority)}
              </span>
              <div>
                <p className="text-sm font-bold">{item.area}</p>
                <p className="mt-0.5 text-sm leading-relaxed text-ink-soft">{item.action}</p>
                <p className="mt-1 text-xs italic text-ink-faint">Why it matters: {item.impact}</p>
              </div>
            </li>
          ))}
        </ol>
      </div>
      <p className="text-xs text-ink-faint">{roadmap.disclaimer}</p>
    </div>
  );
}
