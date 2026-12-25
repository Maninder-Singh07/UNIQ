"use client";
import { useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Check, Copy, Download, ExternalLink, X } from "lucide-react";
import { Button } from "@/components/ui/Button";
import type { RankedResult, StudentPayload } from "@/types/api";

function Shell({title,sub,onClose,children}:{title:string;sub:string;onClose:()=>void;children:React.ReactNode}){
 if(typeof document==="undefined")return null;
 return createPortal(<div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/70 px-3 py-6" role="dialog" aria-modal="true" aria-label={title} onClick={onClose}>
  <div className="panel relative w-full max-w-2xl rounded-3xl p-5 sm:p-7" onClick={e=>e.stopPropagation()}>
   <button onClick={onClose} aria-label="Close" className="absolute right-3 top-3 min-h-[44px] min-w-[44px] rounded-full p-2"><X className="mx-auto h-5 w-5"/></button>
   <p className="text-xs font-bold uppercase tracking-wide text-blue-deep">Try demo now · anonymised</p>
   <h2 className="mt-1 pr-10 font-serif text-2xl font-semibold">{title}</h2>
   <p className="mt-2 text-sm leading-relaxed text-ink-soft">{sub}</p>{children}
  </div></div>,document.body);
}
export function SopDemoDialog({result,profile,onClose}:{result:RankedResult;profile:StudentPayload;onClose:()=>void}){
 const u=result.university;
 const [goal,setGoal]=useState("Build practical skills and work on real projects");
 const [strength,setStrength]=useState("A final-year project, internship, or strong subject");
 const [copied,setCopied]=useState(false);
 const outline=useMemo(()=>[
  `SOP outline demo — ${u.courseName||profile.targetCourse} at ${u.name}`,
  `Fictional/anonymised test only. Replace every bracket with your own true evidence. Do not copy as a final SOP.`,
  ``,`1. Opening (70–90 words): One specific moment that led you to ${profile.targetCourse}. No childhood dream, no famous quote.`,
  `2. Academic base (140–180 words): Degree, strongest relevant subjects, and evidence: [${strength}].`,
  `3. Experience (140–180 words): What you built or did, your exact role, tools used, and one measurable result.`,
  `4. Why this programme (140–180 words): Name 2–3 modules, labs, or faculty areas from the official page and connect each to a gap you need to fill.`,
  `5. Why ${u.country} and ${u.city} (70–100 words): Course structure, industry links, or research fit. Avoid generic country praise.`,
  `6. Career plan (90–120 words): ${goal}. Name the first role after graduation and the longer-term direction.`,
  `7. Close (50–70 words): What you will contribute to the class and why you are ready for ${profile.intakeSession}.`,
  ``,`Check before use: every claim has evidence, no invented awards, word limit followed, official programme page checked.`
 ].join("\n"),[u,profile,goal,strength]);
 const copy=async()=>{await navigator.clipboard.writeText(outline);setCopied(true);};
 const download=()=>{const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([outline],{type:"text/plain"}));a.download="uniq-sop-outline-demo.txt";a.click();URL.revokeObjectURL(a.href);};
 return <Shell title="SOP outline builder" sub="Test it now with fictional details. No name, documents, or personal data needed. Real SOP submission stays locked until sign-in, consent, and private storage are ready." onClose={onClose}>
  <div className="mt-4 grid gap-3 sm:grid-cols-2">
   <label className="text-sm font-semibold">Career goal (fictional is fine)<input className="mt-1 min-h-[44px] w-full rounded-lg border border-line bg-card px-3 text-base" value={goal} onChange={e=>setGoal(e.target.value)}/></label>
   <label className="text-sm font-semibold">Strongest evidence<input className="mt-1 min-h-[44px] w-full rounded-lg border border-line bg-card px-3 text-base" value={strength} onChange={e=>setStrength(e.target.value)}/></label>
  </div>
  <pre className="mt-4 max-h-[42vh] overflow-auto whitespace-pre-wrap rounded-xl bg-paper p-4 text-sm leading-relaxed">{outline}</pre>
  <div className="mt-4 flex flex-wrap gap-2"><Button variant="primary" onClick={copy}>{copied?<Check className="h-4 w-4"/>:<Copy className="h-4 w-4"/>} {copied?"Copied":"Copy outline"}</Button><Button variant="outline" onClick={download}><Download className="h-4 w-4"/> Download</Button></div>
 </Shell>;
}
export function ApplyDemoDialog({result,profile,onClose}:{result:RankedResult;profile:StudentPayload;onClose:()=>void}){
 const u=result.university; const official=result.verified?.sourceUrl||u.officialUrl;
 const steps=["Check eligibility and deadlines on the official programme page","Prepare transcripts, English score, passport copy, and SOP outline","Ask referees early and confirm each document format","Complete the official application yourself and save the confirmation","Track fees, visa documents, and accommodation deadlines"];
 return <Shell title="Application packet demo" sub="Test the full packet flow with anonymised details. UniQ does not submit applications or take real documents in this beta. Final submission happens only on the official university portal." onClose={onClose}>
  <div className="mt-4 rounded-xl bg-paper p-4 text-sm"><b>{u.name}</b><br/>{u.courseName||profile.targetCourse} · {profile.intakeSession} · {u.city}, {u.country}</div>
  <ol className="mt-4 space-y-2">{steps.map((s,i)=><li key={s} className="flex gap-3 rounded-lg border border-line p-3 text-sm"><b>{i+1}.</b>{s}</li>)}</ol>
  <div className="mt-4 flex flex-wrap gap-2">{official&&<a href={official} target="_blank" rel="noreferrer"><Button variant="primary">Official programme page <ExternalLink className="h-4 w-4"/></Button></a>}<Button variant="outline" onClick={onClose}>Back to shortlist</Button></div>
 </Shell>;
}
