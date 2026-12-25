"use client";
import { createPortal } from "react-dom";
import { ExternalLink, X } from "lucide-react";
import { Button, buttonClasses } from "@/components/ui/Button";
import { useDialogFocus } from "@/hooks/useDialogFocus";
import type { RankedResult, StudentPayload } from "@/types/api";

function Shell({title,sub,onClose,children}:{title:string;sub:string;onClose:()=>void;children:React.ReactNode}){
 const dialogRef=useDialogFocus<HTMLDivElement>(onClose);
 if(typeof document==="undefined")return null;
 return createPortal(<div ref={dialogRef} tabIndex={-1} className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 px-3 py-6 outline-none" role="dialog" aria-modal="true" aria-label={title} onClick={onClose}>
  <div className="panel relative w-full max-w-2xl rounded-3xl p-5 sm:p-7" onClick={e=>e.stopPropagation()}>
   <button onClick={onClose} aria-label="Close" className="absolute right-3 top-3 min-h-[44px] min-w-[44px] rounded-full p-2"><X className="mx-auto h-5 w-5"/></button>
   <p className="text-xs font-bold uppercase tracking-wide text-blue-deep">Try demo now · anonymised</p>
   <h2 className="mt-1 pr-10 font-serif text-2xl font-semibold">{title}</h2>
   <p className="mt-2 text-sm leading-relaxed text-ink-soft">{sub}</p>{children}
  </div></div>,document.body);
}
export function ApplyDemoDialog({result,profile,onClose}:{result:RankedResult;profile:StudentPayload;onClose:()=>void}){
 const u=result.university; const official=result.verified?.sourceUrl||u.officialUrl;
 const steps=["Check eligibility and deadlines on the official programme page","Prepare transcripts, English score, passport copy, and SOP outline","Ask referees early and confirm each document format","Complete the official application yourself and save the confirmation","Track fees, visa documents, and accommodation deadlines"];
 return <Shell title="Application packet demo" sub="Test the full packet flow with anonymised details. UniQ does not submit applications or take real documents in this beta. Final submission happens only on the official university portal." onClose={onClose}>
  <div className="mt-4 rounded-xl bg-paper p-4 text-sm"><b>{u.name}</b><br/>{u.courseName||profile.targetCourse} · {profile.intakeSession} · {u.city}, {u.country}</div>
  <ol className="mt-4 space-y-2">{steps.map((s,i)=><li key={s} className="flex gap-3 rounded-lg border border-line p-3 text-sm"><b>{i+1}.</b>{s}</li>)}</ol>
  <div className="mt-4 flex flex-wrap gap-2">{official&&<a href={official} target="_blank" rel="noreferrer" className={buttonClasses("primary")} aria-label="Official programme page (opens in a new tab)">Official programme page <ExternalLink className="h-4 w-4" aria-hidden/></a>}<Button variant="outline" onClick={onClose}>Back to shortlist</Button></div>
 </Shell>;
}
