"use client";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { track } from "@/lib/analytics";

/** One-tap correction capture tied to a verified programme.
 * No name/document asked. Server validates + rate-limits (write tier). */
export function CorrectionReport({ programmeId, programmeName }: { programmeId: string; programmeName: string }) {
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState("fee");
  const [message, setMessage] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "done" | "error">("idle");
  async function submit() {
    if (message.trim().length < 10) return;
    setState("sending");
    try {
      const r = await fetch("/api/corrections", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ programmeId, category, message: message.trim(), website: "" }),
      });
      if (!r.ok) throw new Error(String(r.status));
      setState("done");
      track("correction_submitted", { category });
    } catch { setState("error"); }
  }
  if (!open) return <Button variant="link" className="mt-1 min-h-[44px] px-0 py-0 text-left text-xs" onClick={() => setOpen(true)}>Report a correction for {programmeName}</Button>;
  if (state === "done") return <p className="mt-2 text-xs font-semibold text-green">Thanks. Correction logged for recheck against the official page.</p>;
  return (
    <div className="well mt-3 space-y-2 p-3">
      <label className="block text-xs font-semibold">What looks wrong?
        <select aria-label="Correction category" value={category} onChange={(e) => setCategory(e.target.value)} className="mt-1 min-h-[44px] w-full rounded-lg border border-line bg-card px-2 py-2 text-base">
          <option value="fee">Fee or living cost</option><option value="ielts">IELTS / English rule</option>
          <option value="deadline">Deadline or intake</option><option value="eligibility">Eligibility / credits</option>
          <option value="link">Official link</option><option value="other">Other</option>
        </select></label>
      <textarea aria-label="Correction detail" value={message} onChange={(e) => setMessage(e.target.value)} maxLength={1000}
        placeholder="What does the official page say? Paste the line or link. No personal documents." className="w-full rounded-lg border border-line bg-card px-2 py-2 text-base" rows={3} />
      {state === "error" && <p className="text-xs font-medium text-red">Could not send. Try again in a minute.</p>}
      <div className="flex gap-2"><Button variant="primary" loading={state === "sending"} disabled={message.trim().length < 10} onClick={submit}>Send correction</Button>
      <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button></div>
    </div>
  );
}
