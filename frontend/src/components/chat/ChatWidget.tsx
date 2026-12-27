"use client";

import { ExternalLink, FlaskConical, Loader2, MessageCircle, RotateCcw, Send, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { useProfile } from "@/hooks/useProfile";
import { api } from "@/lib/api";
import { chatProfileFromProfile, formatMoney } from "@/lib/phase3";
import { cn } from "@/lib/utils";
import type { ChatCitation } from "@/types/api";

/**
 * Ask UniQ: the smart student chatbot pilot.
 *
 * One panel, two homes: a floating widget on every page and the full
 * /ask page. Answers are profile-aware when a profile exists (IELTS,
 * budget with its currency, target course only). Citations and the
 * checked date are shown with every answer that has them. If the
 * pilot cannot be reached, the student gets a plain fallback message
 * and a retry, never an error page.
 */

interface ChatMessage {
  id: number;
  role: "student" | "uniq";
  text: string;
  citations?: ChatCitation[];
  confidence?: string | number | null;
  freshness?: string | null;
  followUps?: string[];
  failed?: boolean;
}

const FALLBACK =
  "I could not reach the UniQ pilot just now. Nothing is lost: your profile stays in this browser. Try again in a moment, or check the official programme page for the fee or deadline you need.";

const EMPTY_ANSWER =
  "UniQ does not have a checked answer for that yet, so I will not guess. Try asking about a course, a country, fees or English requirements, and confirm anything important on the official programme page.";

function citationLabel(citation: ChatCitation): string {
  if (citation.title) return citation.title;
  try {
    return new URL(citation.url).hostname.replace(/^www\./, "");
  } catch {
    return citation.url;
  }
}

function confidenceLabel(confidence: string | number | null | undefined): string | null {
  if (confidence === null || confidence === undefined || confidence === "") return null;
  if (typeof confidence === "number") {
    const pct = confidence <= 1 ? Math.round(confidence * 100) : Math.round(confidence);
    return `Confidence ${pct}%`;
  }
  return `Confidence: ${confidence}`;
}

export function ChatPanel({
  variant = "page",
  onClose,
}: {
  variant?: "page" | "widget";
  onClose?: () => void;
}) {
  const { profile, hydrated } = useProfile();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const idRef = useRef(0);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const chatProfile = hydrated ? chatProfileFromProfile(profile) : undefined;
  const profileFacts: string[] = [];
  if (chatProfile?.target_course) profileFacts.push(chatProfile.target_course);
  if (chatProfile?.ielts) profileFacts.push(`IELTS ${chatProfile.ielts}`);
  if (chatProfile?.budget) {
    profileFacts.push(`budget ${formatMoney(chatProfile.budget, chatProfile.currency)}`);
  }

  const starters = [
    profile.targetCourse.trim()
      ? `What should I check first for ${profile.targetCourse.trim()} programmes?`
      : "How do I pick a course and country that fit my budget?",
    "Which costs should I plan for beyond tuition?",
    "What English score do most programmes ask for?",
    "How do I check a fee on the official programme page?",
  ];

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, sending]);

  useEffect(() => {
    if (variant === "widget") inputRef.current?.focus();
  }, [variant]);

  const send = useCallback(
    async (raw: string) => {
      const text = raw.trim().slice(0, 1000);
      if (!text || sending) return;
      setDraft("");
      setSending(true);
      const studentId = ++idRef.current;
      setMessages((prev) => [...prev, { id: studentId, role: "student", text }]);
      try {
        const res = await api.chat(text, chatProfile);
        setMessages((prev) => [
          ...prev,
          {
            id: ++idRef.current,
            role: "uniq",
            text: res.answer || EMPTY_ANSWER,
            citations: res.citations,
            confidence: res.confidence,
            freshness: res.freshness,
            followUps: res.follow_ups,
          },
        ]);
      } catch {
        setMessages((prev) => [
          ...prev,
          { id: ++idRef.current, role: "uniq", text: FALLBACK, failed: true },
        ]);
      } finally {
        setSending(false);
        inputRef.current?.focus();
      }
    },
    // chatProfile is rebuilt each render; its fields are what matter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [sending, profile]
  );

  const lastStudentText = [...messages].reverse().find((m) => m.role === "student")?.text;

  return (
    <section
      aria-label="Ask UniQ chat pilot"
      className={cn(
        "flex min-w-0 flex-col overflow-hidden",
        variant === "page"
          ? "panel"
          : "rounded-lg border border-line bg-card shadow-raised"
      )}
    >
      <header className="hero-ink relative flex items-start justify-between gap-3 px-5 py-4 text-[#F7F3EC]">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2">
            <span className="font-serif text-xl font-semibold">
              Ask Uni<span className="text-[#B9975B]">Q</span>
            </span>
            <span className="tag border-[#B9975B]/60 bg-transparent text-[#EDE6D6]">
              <FlaskConical className="h-3 w-3" aria-hidden /> Pilot
            </span>
          </p>
          <p className="mt-1 text-[13px] leading-relaxed text-[#D8D0C2]">
            Answers come from UniQ checked data where possible, with sources shown. If UniQ does
            not know, it should say so. This pilot never promises admission. Do not share
            documents or personal details in chat.
          </p>
          <p className="mt-2 text-xs font-medium text-[#CFC6B4]" aria-live="polite">
            {profileFacts.length
              ? `Using your profile: ${profileFacts.join(" · ")}. Only these details are sent.`
              : "No profile yet, so answers stay general. Add your profile for answers shaped around your course, English score and budget."}
          </p>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Ask UniQ"
            className="flex min-h-[44px] min-w-[44px] flex-none items-center justify-center rounded-md text-[#F7F3EC] transition-colors hover:bg-white/10"
          >
            <X className="h-5 w-5" aria-hidden />
          </button>
        )}
      </header>

      <div
        ref={scrollRef}
        className={cn(
          "min-w-0 flex-1 space-y-4 overflow-y-auto px-4 py-4 sm:px-5",
          variant === "page" ? "max-h-[62vh] min-h-[320px]" : "max-h-[52vh] min-h-[260px]"
        )}
        aria-live="polite"
      >
        {messages.length === 0 && (
          <div>
            <p className="text-sm leading-relaxed text-ink-soft">
              Ask about courses, countries, fees, English requirements or deadlines. Start with
              one of these, or write your own question.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              {starters.map((starter) => (
                <button
                  key={starter}
                  type="button"
                  onClick={() => void send(starter)}
                  disabled={sending}
                  className="min-h-[44px] rounded-full border border-line-strong bg-paper px-3.5 py-2 text-left text-[13px] font-semibold text-ink-soft transition-colors hover:border-blue/60 hover:text-blue-deep disabled:opacity-50"
                >
                  {starter}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((message) =>
          message.role === "student" ? (
            <div key={message.id} className="flex justify-end">
              <p className="max-w-[88%] whitespace-pre-wrap break-words rounded-lg bg-blue-wash px-4 py-3 text-sm leading-relaxed text-ink sm:max-w-[80%]">
                {message.text}
              </p>
            </div>
          ) : (
            <div key={message.id} className="flex justify-start">
              <div className="max-w-[94%] min-w-0 rounded-lg border border-line bg-paper px-4 py-3 sm:max-w-[88%]">
                <p className="text-[11px] font-bold uppercase tracking-[0.14em] text-blue-deep">
                  UniQ pilot
                  {confidenceLabel(message.confidence) && (
                    <span className="ml-2 font-semibold normal-case tracking-normal text-ink-faint">
                      {confidenceLabel(message.confidence)}
                    </span>
                  )}
                  {message.freshness === "stale-recheck-due" && (
                    <span className="ml-2 font-semibold normal-case tracking-normal text-ink-faint">
                      Source recheck due: confirm on the official page
                    </span>
                  )}
                </p>
                <p className="mt-1.5 whitespace-pre-wrap break-words text-sm leading-[1.75] text-ink-soft">
                  {message.text}
                </p>
                {message.citations && message.citations.length > 0 && (
                  <div className="mt-3 border-t border-line pt-2.5">
                    <p className="text-[11px] font-bold uppercase tracking-wide text-ink-faint">
                      Sources
                    </p>
                    <ul className="mt-1.5 space-y-1.5">
                      {message.citations.map((citation) => (
                        <li key={citation.url} className="text-[13px] leading-relaxed">
                          <a
                            href={citation.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex min-h-[32px] items-center gap-1 font-semibold text-blue-deep underline underline-offset-2 hover:no-underline"
                          >
                            {citationLabel(citation)}
                            <ExternalLink className="h-3 w-3 flex-none" aria-hidden />
                          </a>
                          {citation.checked_date && (
                            <span className="text-ink-faint">
                              {" "}
                              · checked {citation.checked_date}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {message.failed && lastStudentText && (
                  <button
                    type="button"
                    onClick={() => void send(lastStudentText)}
                    disabled={sending}
                    className="mt-3 inline-flex min-h-[44px] items-center gap-1.5 rounded-md border border-line-strong bg-card px-3.5 py-2 text-sm font-semibold text-ink transition-colors hover:border-blue/60 hover:text-blue-deep disabled:opacity-50"
                  >
                    <RotateCcw className="h-4 w-4" aria-hidden /> Try that question again
                  </button>
                )}
                {message.followUps && message.followUps.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-line pt-3">
                    {message.followUps.map((followUp) => (
                      <button
                        key={followUp}
                        type="button"
                        onClick={() => void send(followUp)}
                        disabled={sending}
                        className="min-h-[44px] rounded-full border border-line-strong bg-card px-3.5 py-2 text-left text-[13px] font-semibold text-ink-soft transition-colors hover:border-blue/60 hover:text-blue-deep disabled:opacity-50"
                      >
                        {followUp}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )
        )}

        {sending && (
          <p className="flex items-center gap-2 text-sm font-medium text-ink-faint" role="status">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
            Checking UniQ data for an answer with sources…
          </p>
        )}
      </div>

      <form
        className="border-t border-line bg-card px-4 py-3 sm:px-5"
        onSubmit={(event) => {
          event.preventDefault();
          void send(draft);
        }}
      >
        <label htmlFor={variant === "widget" ? "ask-uniq-widget" : "ask-uniq-page"} className="sr-only">
          Ask UniQ a question
        </label>
        <div className="flex items-end gap-2">
          <textarea
            id={variant === "widget" ? "ask-uniq-widget" : "ask-uniq-page"}
            ref={inputRef}
            value={draft}
            onChange={(event) => setDraft(event.target.value.slice(0, 1000))}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send(draft);
              }
            }}
            rows={2}
            placeholder="Ask about a course, country, fee or deadline…"
            className="min-h-[44px] min-w-0 flex-1 resize-none rounded-md border border-line-strong bg-card px-3.5 py-2.5 text-base text-ink placeholder:text-ink-faint focus:border-blue focus:outline-none focus:ring-2 focus:ring-blue/25"
          />
          <button
            type="submit"
            disabled={sending || !draft.trim()}
            aria-label="Send question to UniQ pilot"
            className="grad-primary flex min-h-[44px] min-w-[44px] flex-none items-center justify-center gap-1.5 rounded-md px-4 text-sm font-semibold text-white disabled:opacity-50"
          >
            {sending ? (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
            ) : (
              <Send className="h-4 w-4" aria-hidden />
            )}
            <span className="hidden sm:inline">Ask</span>
          </button>
        </div>
        <p className="mt-2 text-xs leading-relaxed text-ink-faint">
          Pilot answers can be wrong. Confirm fees, requirements and deadlines on the official
          programme page. Do not paste documents or personal details here.{" "}
          {variant === "widget" && (
            <Link href="/ask" className="font-semibold text-blue-deep underline underline-offset-2">
              Open the full Ask UniQ page
            </Link>
          )}
        </p>
      </form>
    </section>
  );
}

/**
 * Compact draggable launcher. A 52px circle stays out of the way,
 * can be dragged anywhere with touch or mouse, snaps to the nearest
 * side edge, and remembers its place on this device. A plain tap
 * opens chat; a drag never does. Arrow keys move it when focused.
 */
const LAUNCHER_SIZE = 52;
const LAUNCHER_MARGIN = 12;
const LAUNCHER_KEY = "uniq-ask-launcher-pos-v1";

type LauncherPos = { x: number; y: number };

function clampLauncher(pos: LauncherPos): LauncherPos {
  const maxX = Math.max(LAUNCHER_MARGIN, window.innerWidth - LAUNCHER_SIZE - LAUNCHER_MARGIN);
  const maxY = Math.max(LAUNCHER_MARGIN, window.innerHeight - LAUNCHER_SIZE - LAUNCHER_MARGIN);
  return {
    x: Math.min(Math.max(pos.x, LAUNCHER_MARGIN), maxX),
    y: Math.min(Math.max(pos.y, LAUNCHER_MARGIN), maxY),
  };
}

export function ChatWidget() {
  const pathname = usePathname();
  const { compareKeys } = useProfile();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<LauncherPos | null>(null);
  const [dragging, setDragging] = useState(false);
  const dragRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    origin: LauncherPos;
    moved: boolean;
  } | null>(null);
  const suppressClickRef = useRef(false);

  const defaultPos = useCallback((): LauncherPos => {
    const lift = pathname === "/" && window.innerWidth < 640 ? 92 : 16;
    return clampLauncher({
      x: LAUNCHER_MARGIN + 4,
      y: window.innerHeight - LAUNCHER_SIZE - lift,
    });
  }, [pathname]);

  useEffect(() => {
    setOpen(false);
  }, [pathname]);

  useEffect(() => {
    let initial: LauncherPos | null = null;
    try {
      const saved = window.localStorage.getItem(LAUNCHER_KEY);
      if (saved) {
        const parsed = JSON.parse(saved) as Partial<LauncherPos>;
        if (typeof parsed.x === "number" && typeof parsed.y === "number") {
          initial = clampLauncher({ x: parsed.x, y: parsed.y });
        }
      }
    } catch {
      initial = null;
    }
    setPos(initial ?? defaultPos());
    const onResize = () =>
      setPos((current) => (current ? clampLauncher(current) : defaultPos()));
    window.addEventListener("resize", onResize);
    window.addEventListener("orientationchange", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      window.removeEventListener("orientationchange", onResize);
    };
    // Position is restored once; route changes must not move the button.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (pathname === "/ask") return null;
  if (pathname === "/results" && compareKeys.length > 0 && !open) return null;

  const aboveStickyBar = pathname === "/";

  const savePos = (next: LauncherPos) => {
    try {
      window.localStorage.setItem(LAUNCHER_KEY, JSON.stringify(next));
    } catch {
      // Private mode: position simply will not persist.
    }
  };

  const onPointerDown = (event: React.PointerEvent<HTMLButtonElement>) => {
    if (!pos || event.button > 0) return;
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      origin: pos,
      moved: false,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const onPointerMove = (event: React.PointerEvent<HTMLButtonElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) < 7) return;
    drag.moved = true;
    setDragging(true);
    setPos(clampLauncher({ x: drag.origin.x + dx, y: drag.origin.y + dy }));
  };

  const endDrag = (event: React.PointerEvent<HTMLButtonElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragRef.current = null;
    setDragging(false);
    if (!drag.moved) return;
    suppressClickRef.current = true;
    window.setTimeout(() => {
      suppressClickRef.current = false;
    }, 350);
    setPos((current) => {
      if (!current) return current;
      const snapped = clampLauncher({
        x:
          current.x + LAUNCHER_SIZE / 2 < window.innerWidth / 2
            ? LAUNCHER_MARGIN
            : window.innerWidth - LAUNCHER_SIZE - LAUNCHER_MARGIN,
        y: current.y,
      });
      savePos(snapped);
      return snapped;
    });
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLButtonElement>) => {
    const step = event.shiftKey ? 40 : 16;
    const moves: Record<string, LauncherPos> = {
      ArrowLeft: { x: -step, y: 0 },
      ArrowRight: { x: step, y: 0 },
      ArrowUp: { x: 0, y: -step },
      ArrowDown: { x: 0, y: step },
    };
    const move = moves[event.key];
    if (!move || !pos) return;
    event.preventDefault();
    const next = clampLauncher({ x: pos.x + move.x, y: pos.y + move.y });
    setPos(next);
    savePos(next);
  };

  return (
    <div className="print:hidden">
      {open && (
        <div
          role="dialog"
          aria-label="Ask UniQ chat pilot"
          className={cn(
            "fixed inset-x-3 z-40 sm:inset-x-auto sm:left-6 sm:w-[430px] sm:max-w-[calc(100vw-3rem)]",
            aboveStickyBar
              ? "bottom-[calc(5.75rem+env(safe-area-inset-bottom,0px))] sm:bottom-[calc(1rem+env(safe-area-inset-bottom,0px))]"
              : "bottom-[calc(1rem+env(safe-area-inset-bottom,0px))]"
          )}
        >
          <ChatPanel variant="widget" onClose={() => setOpen(false)} />
        </div>
      )}
      {!open && pos && (
        <button
          type="button"
          data-testid="ask-uniq-launcher"
          onClick={() => {
            if (!suppressClickRef.current) setOpen(true);
          }}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          onKeyDown={onKeyDown}
          aria-label="Open Ask UniQ chat pilot. Drag to move this button."
          title="Ask UniQ pilot — drag to move"
          style={{
            left: pos.x,
            top: pos.y,
            width: LAUNCHER_SIZE,
            height: LAUNCHER_SIZE,
            touchAction: "none",
          }}
          className={cn(
            "fixed z-30 flex items-center justify-center rounded-full border border-[#B9975B]/80 bg-[#0D0C0A] text-[#F7F3EC] shadow-raised outline-none transition-[box-shadow,border-color] hover:border-[#B9975B] focus-visible:ring-2 focus-visible:ring-[#B9975B] focus-visible:ring-offset-2",
            dragging ? "cursor-grabbing shadow-xl" : "cursor-grab"
          )}
        >
          <MessageCircle className="h-6 w-6 text-[#B9975B]" aria-hidden />
          <span
            aria-hidden
            className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-[#B9975B] px-0.5 text-[9px] font-black leading-none text-[#0D0C0A]"
          >
            Q
          </span>
          <span className="sr-only">Ask UniQ pilot</span>
        </button>
      )}
    </div>
  );
}
