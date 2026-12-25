"use client";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { useProfile } from "@/hooks/useProfile";
import type { StudentPayload } from "@/types/api";
const KEY = "uniq-saved-profiles-v1";
type Slot = { label: string; profile: StudentPayload };
/** Named local profile slots for counsellor trials. Browser-only,
 * no name/document fields beyond the anonymous profile itself. */
export function SavedProfiles() {
  const { profile, setProfile } = useProfile();
  const [slots, setSlots] = useState<Slot[]>([]);
  const [label, setLabel] = useState("");
  useEffect(() => {
    try {
      const parsed: unknown = JSON.parse(localStorage.getItem(KEY) || "[]");
      // Corrupted/hand-edited slots must not crash rendering.
      setSlots(
        Array.isArray(parsed)
          ? parsed.filter(
              (s): s is Slot =>
                Boolean(s) && typeof s === "object" &&
                typeof (s as Slot).label === "string" &&
                Boolean((s as Slot).profile) && typeof (s as Slot).profile === "object"
            ).slice(0, 10)
          : []
      );
    } catch { /* corrupted storage — start empty */ }
  }, []);
  function save(next: Slot[]) { const capped = next.slice(0, 10); setSlots(capped); try { localStorage.setItem(KEY, JSON.stringify(capped)); } catch { /* quota/blocked — in-memory only */ } }
  return <section className="panel p-5" aria-label="Saved anonymous profiles">
    <h3 className="font-serif text-lg font-semibold">Saved profiles</h3>
    <p className="mt-1 text-xs text-ink-soft">For trials with more than one student. Stored only in this browser. Use labels like Student A, never names.</p>
    <div className="mt-3 flex gap-2"><input aria-label="Profile label" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Student A" maxLength={40} className="min-h-[44px] min-w-0 flex-1 rounded-lg border border-line bg-card px-3 py-2 text-base" />
    <Button variant="outline" disabled={!label.trim()} onClick={() => { save([...slots.filter((s) => s.label !== label.trim()), { label: label.trim(), profile }]); setLabel(""); }}>Save</Button></div>
    <ul className="mt-3 space-y-2">{slots.map((s) => <li key={s.label} className="flex items-center justify-between gap-2 text-sm"><span className="font-semibold">{s.label}</span>
      <span className="flex gap-2"><Button variant="link" className="min-h-[44px] px-2 py-0 text-xs" aria-label={`Load saved profile ${s.label}`} onClick={() => setProfile(s.profile)}>Load</Button>
      <Button variant="link" className="min-h-[44px] px-2 py-0 text-xs" aria-label={`Delete saved profile ${s.label}`} onClick={() => save(slots.filter((x) => x.label !== s.label))}>Delete</Button></span></li>)}</ul>
  </section>;
}
