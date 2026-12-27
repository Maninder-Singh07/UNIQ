import type {
  ChatProfile,
  ChatResponse,
  Meta,
  Roadmap,
  RerankEntry,
  SearchResponse,
  StudentPayload,
  UniversityDetail,
  UniversitySearchResponse,
  ValidationResponse,
} from "@/types/api";
import { normaliseChatResponse, normaliseUniversitySearchResponse } from "@/lib/phase3";
import type {
  SopFollowUpRequest,
  SopFollowUpResponse,
  SopGenerateRequest,
  SopGenerateResponse,
  SopInterviewPlan,
  SopInterviewStartRequest,
  SopReviseRequest,
} from "@/types/sop";
import type {
  VerifyApplicationOption,
  VerifyHealthResponse,
  VerifyReport,
  VerifyRequirements,
  VerifyUniversity,
} from "@/types/verify";
import { authHeaders } from "@/lib/auth";
import { withBudgetFields } from "@/lib/budget";

/**
 * Typed API client. All calls go through Next.js rewrites (/api/* →
 * FastAPI), so there is a single origin in the browser.
 *
 * The SOP methods hit /api/v1/sop/* on the same origin; the Next.js rewrite
 * forwards them to the FastAPI app where the embedded SOP router is mounted.
 * No second service, no CORS, no separate auth.
 */

export class ApiError extends Error {
  /** Discriminator so callers can branch on error origin. */
  public readonly kind = "http" as const;

  constructor(
    public status: number,
    message: string
  ) {
    super(message);
  }
}

/**
 * Raised when the request never reaches the server (DNS failure, connection
 * refused, CORS block, browser offline, etc.). Callers should offer a simple
 * "try again" — the issue is transient infrastructure, not a business rule.
 */
export class NetworkError extends Error {
  public readonly kind = "network" as const;

  constructor(message?: string) {
    super(message ?? "Unable to reach the server. Check your connection and try again.");
  }
}

/**
 * Extracts a student-safe message from an error response. The raw body may
 * contain stack traces, validation dumps or internal details — only a clean
 * `detail`/`message` string is ever surfaced; anything else becomes a generic
 * friendly line. Technical context belongs in server logs, not the UI.
 */
async function safeErrorMessage(res: Response): Promise<string> {
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    /* non-JSON body — fall through to generic message */
  }
  if (body && typeof body === "object") {
    const d = (body as Record<string, unknown>).detail ?? (body as Record<string, unknown>).message;
    if (typeof d === "string" && d.length > 0 && d.length < 300) return d;
    if (d && typeof d === "object") {
      const m = (d as Record<string, unknown>).message;
      if (typeof m === "string" && m.length > 0 && m.length < 500) return m;
    }
  }
  return `Something went wrong (${res.status}). Please try again.`;
}

async function request<T>(
  path: string,
  init?: RequestInit & { timeoutMs?: number }
): Promise<T> {
  const { timeoutMs = 90000, ...rest } = init ?? {};
  let res: Response;
  try {
    res = await fetch(path, {
      ...rest,
      headers: {
        "Content-Type": "application/json",
        ...(await authHeaders()),
        ...(rest.headers as Record<string, string> | undefined),
      },
      signal: rest.signal ?? AbortSignal.timeout(timeoutMs),
    });
  } catch (e) {
    // A caller-aborted request (superseded keystroke validation) is not
    // a network failure: rethrow so React Query treats it as cancelled.
    if (rest.signal?.aborted) throw e;
    if ((rest.method ?? "GET") === "GET" && !rest.signal) {
      try {
        res = await fetch(path, { ...rest, headers: { "Content-Type": "application/json", ...(await authHeaders()) }, signal: AbortSignal.timeout(timeoutMs) });
      } catch {
        throw new NetworkError("The server took too long to respond — it may have been waking up. Please try again in a moment.");
      }
    } else {
      throw new NetworkError("The server took too long to respond — it may have been waking up. Please try again in a moment.");
    }
  }
  if (!res.ok) {
    throw new ApiError(res.status, await safeErrorMessage(res));
  }
  return (await res.json()) as T;
}

export const api = {
  meta: () => request<Meta>("/api/meta"),
  validate: (payload: Partial<StudentPayload>, signal?: AbortSignal) =>
    request<ValidationResponse>("/api/validate", {
      method: "POST",
      body: JSON.stringify(withBudgetFields(payload)),
      signal,
    }),
  search: (payload: StudentPayload) =>
    request<SearchResponse>("/api/search", { method: "POST", body: JSON.stringify(withBudgetFields(payload)) }),
  university: (key: string, payload: StudentPayload) =>
    request<UniversityDetail>(`/api/university/${encodeURIComponent(key)}`, {
      method: "POST",
      body: JSON.stringify(withBudgetFields(payload)),
    }),
  roadmap: (key: string, payload: StudentPayload) =>
    request<Roadmap>(`/api/university/${encodeURIComponent(key)}/roadmap`, {
      method: "POST",
      body: JSON.stringify(withBudgetFields(payload)),
    }),
  rerank: (payload: StudentPayload & { rankedKeys: string[] }) =>
    request<{ entries: RerankEntry[] }>("/api/rerank", {
      method: "POST",
      body: JSON.stringify(withBudgetFields(payload)),
    }),
  compare: (payload: StudentPayload & { keys: string[] }) =>
    request<{ results: SearchResponse["ranked"] }>("/api/compare", {
      method: "POST",
      body: JSON.stringify(withBudgetFields(payload)),
    }),

  // ── Phase 3: chat pilot + own-university search ─────────────────────
  // Both responses are normalised before they reach the UI, so a
  // partial or slightly different backend shape degrades to an honest
  // empty state instead of a crash. Callers catch errors and show a
  // fallback message; these never surface an error page.
  chat: async (message: string, profile?: ChatProfile): Promise<ChatResponse> => {
    const raw = await request<unknown>("/api/chat", {
      method: "POST",
      body: JSON.stringify(profile ? { question: message, profile } : { question: message }),
      timeoutMs: 90000,
    });
    return normaliseChatResponse(raw);
  },
  searchUniversities: async (
    q: string,
    country?: string,
    signal?: AbortSignal,
    city?: string
  ): Promise<UniversitySearchResponse> => {
    const params = new URLSearchParams();
    if (q.trim()) params.set("q", q.trim());
    if (country?.trim()) params.set("country", country.trim());
    if (city?.trim()) params.set("city", city.trim());
    const raw = await request<unknown>(`/api/universities/search?${params.toString()}`, {
      signal,
      timeoutMs: 60000,
    });
    return normaliseUniversitySearchResponse(raw);
  },

  // ── SOP module (embedded at /api/v1/sop on the same FastAPI app) ──────────
  // These reuse the existing /api proxy and request() helper. Bodies use the
  // snake_case shapes from src/types/sop.ts, which the backend accepts.
  // Adaptive interview: value-ranked question plan + per-answer follow-up.
  sopInterviewStart: (payload: SopInterviewStartRequest) =>
    request<SopInterviewPlan>("/api/v1/sop/interview/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  sopInterviewFollowup: (payload: SopFollowUpRequest) =>
    request<SopFollowUpResponse>("/api/v1/sop/interview/followup", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  sopGenerate: (payload: SopGenerateRequest) =>
    request<SopGenerateResponse>("/api/v1/sop/generate", {
      method: "POST",
      body: JSON.stringify(payload),
      timeoutMs: 120000,
    }),
  sopTranscribe: (form: FormData) =>
    postForm<{ text: string }>("/api/v1/sop/transcribe", form),
  sopRevise: (payload: SopReviseRequest) =>
    request<SopGenerateResponse>("/api/v1/sop/revise", {
      method: "POST",
      body: JSON.stringify(payload),
      timeoutMs: 120000,
    }),

  // ── Document readiness check module (embedded at /api/v1/verify) ─────────────
  // Same-origin via the /api proxy like every other call. /verify is multipart
  // (files + form fields), so it uses its own helper that does NOT set the JSON
  // Content-Type header — the browser sets the multipart boundary itself.
  verifyHealth: () => request<VerifyHealthResponse>("/api/v1/verify/health"),
  verifyUniversities: () => request<VerifyUniversity[]>("/api/v1/verify/universities"),
  verifyRequirements: (params: Record<string, string>) =>
    request<VerifyRequirements>(
      `/api/v1/verify/requirements?${new URLSearchParams(params).toString()}`
    ),
  verifyApplications: () =>
    request<VerifyApplicationOption[]>("/api/v1/verify/applications"),
  verifyRun: (form: FormData) => postForm<VerifyReport>("/api/v1/verify/verify", form),
};

/**
 * Multipart POST helper for the document-upload endpoint. Unlike request(), it
 * sends a FormData body and lets the browser set the Content-Type (with the
 * multipart boundary) — setting application/json here would corrupt the upload.
 */
async function postForm<T>(path: string, form: FormData): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method: "POST",
      headers: await authHeaders(),
      body: form,
      // Verify runs OCR+forensics per document on a 0.1-CPU free tier
      // (~40s for one scanned page live); 120s aborted multi-doc runs.
      signal: AbortSignal.timeout(240000),
    });
  } catch {
    throw new NetworkError();
  }
  if (!res.ok) {
    throw new ApiError(res.status, await safeErrorMessage(res));
  }
  return (await res.json()) as T;
}
