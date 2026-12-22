"""Faculty-paper lookup for SOP program-fit enrichment (free, no key).

Why: the weakest SOP paragraph is usually "why this university" -- generic
praise fails the swap test. Naming a real, recently-publishing researcher
whose work connects to the student's own project is the strongest fit signal
a committee reads, but only when the person/paper is *verified*. Invented
professors are the classic LLM failure here, so this module is built around
one rule: **nothing reaches the prompt unless a scholarly index ties that
author to that institution on a real paper.**

Sources (both free, keyless; checked 22 Dec 2026):
  - OpenAlex (primary): https://api.openalex.org -- no auth required,
    ~100k requests/day, 1 req/s default pool (10 req/s polite pool with a
    contact ``mailto``). Institution/author IDs are disambiguated, and each
    work's ``authorships`` carry the author's institution *on that paper*,
    which is what makes affiliation verification possible.
    Docs: https://github.com/ourresearch/openalex-docs (api-guide-for-llms)
  - Semantic Scholar (fallback): https://api.semanticscholar.org/graph/v1 --
    keyless calls share one unauthenticated pool; a free key raises it to
    1 req/s. Author affiliations are often empty, so fallback candidates
    whose affiliation cannot be verified are returned for the student to
    check manually and are NEVER injected into the generation prompt.
    Docs: https://www.semanticscholar.org/product/api/tutorial

Properties, matching ``research.py``:
  - Never fatal: every failure returns a result with ``status`` set.
  - Stdlib only (urllib), injectable ``transport`` for tests/offline use.
  - Optional and opt-in at the service layer; cached in-process (faculty
    data changes slowly, and caching respects the shared keyless pools).
  - No API key is read from the environment here. Callers may pass
    ``mailto`` (OpenAlex polite pool) / ``semantic_scholar_key`` explicitly.

Caveat surfaced to the student: an authorship affiliation proves the author
published from that institution recently -- not that they are current
faculty, supervising, or accepting students. The prompt block says so.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field as dc_field
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..domain.models import UniversityInsights
from ..utils.logging import get_logger

logger = get_logger(__name__)

OPENALEX_BASE = "https://api.openalex.org"
SEMANTIC_SCHOLAR_BASE = "https://api.semanticscholar.org/graph/v1"
_ALLOWED_HOSTS = {"api.openalex.org", "api.semanticscholar.org"}
_MAX_RESPONSE_BYTES = 2_000_000
_CACHE_TTL_SECONDS = 24 * 3600
_cache: Dict[str, Any] = {}

# Common acronyms OpenAlex name search resolves poorly. Expansion only --
# the resolved institution still has to pass the name-match threshold.
_ALIASES = {
    "mit": "Massachusetts Institute of Technology",
    "tum": "Technical University of Munich",
    "ucl": "University College London",
    "lse": "London School of Economics and Political Science",
    "cmu": "Carnegie Mellon University",
    "uiuc": "University of Illinois Urbana-Champaign",
    "uc berkeley": "University of California, Berkeley",
    "iit bombay": "Indian Institute of Technology Bombay",
    "iit delhi": "Indian Institute of Technology Delhi",
    "iit madras": "Indian Institute of Technology Madras",
    "nus": "National University of Singapore",
    "ntu singapore": "Nanyang Technological University",
    "eth zurich": "ETH Zurich",
    "epfl": "École Polytechnique Fédérale de Lausanne",
}

_STOPWORDS = set(
    "the and for with that this from have has had were was are will would "
    "could should into their there which when what about after before "
    "because through during between under over more most other some such "
    "than then them they been also very just like make made using used "
    "work want need study studies master masters msc bsc bachelor degree "
    "program programme course university college school science engineering "
    "technology systems system data".split()
)
# NOTE: "data"/"systems" are stopwords only for keyword *ranking* of long
# free text; the course name itself is always part of the topic query.


@dataclass
class FacultyPaper:
    title: str
    year: Optional[int] = None
    cited_by_count: int = 0
    url: str = ""  # DOI or index record -- student-verifiable

    def to_dict(self) -> Dict[str, Any]:
        return {"title": self.title, "year": self.year,
                "cited_by_count": self.cited_by_count, "url": self.url}


@dataclass
class FacultyCandidate:
    name: str
    affiliation_verified: bool
    source: str  # openalex | semantic_scholar
    matched_papers: List[FacultyPaper] = dc_field(default_factory=list)
    topics: List[str] = dc_field(default_factory=list)
    score: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "affiliation_verified": self.affiliation_verified,
            "source": self.source,
            "matched_papers": [p.to_dict() for p in self.matched_papers],
            "topics": self.topics,
            "score": round(self.score, 2),
        }


@dataclass
class FacultyLookupResult:
    university_name: str
    topic_query: str = ""
    status: str = "not_run"  # ok|no_results|institution_unresolved|failed|disabled
    institution_id: str = ""
    institution_name: str = ""
    institution_match: float = 0.0
    faculty: List[FacultyCandidate] = dc_field(default_factory=list)
    source_urls: List[str] = dc_field(default_factory=list)
    notes: str = ""

    @property
    def verified_faculty(self) -> List[FacultyCandidate]:
        return [f for f in self.faculty if f.affiliation_verified]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "university_name": self.university_name,
            "topic_query": self.topic_query,
            "status": self.status,
            "institution_id": self.institution_id,
            "institution_name": self.institution_name,
            "institution_match": round(self.institution_match, 2),
            "faculty": [f.to_dict() for f in self.faculty],
            "source_urls": list(self.source_urls),
            "notes": self.notes,
        }


Transport = Callable[[str, Dict[str, str]], Any]


def _default_transport(timeout: float) -> Transport:
    def fetch(url: str, headers: Dict[str, str]) -> Any:
        host = urllib.parse.urlparse(url).hostname or ""
        if host not in _ALLOWED_HOSTS:
            raise ValueError(f"blocked host: {host}")
        req = urllib.request.Request(
            url, headers={"User-Agent": "UniQ-SOP/1.0 (faculty lookup)",
                          "Accept": "application/json", **headers})
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            body = resp.read(_MAX_RESPONSE_BYTES + 1)
        if len(body) > _MAX_RESPONSE_BYTES:
            raise ValueError("response too large")
        return json.loads(body.decode("utf-8", "replace"))
    return fetch


def extract_topic_query(course_name: str,
                        student_texts: Sequence[Optional[str]] = (),
                        max_terms: int = 8) -> str:
    """Topic query from the course + the student's own gap/project words.

    Course words lead (they define the field); student free text contributes
    its most frequent content words (their actual research direction), so
    the papers found connect to *their* work, not just the degree title.
    """
    course_terms = [w for w in re.findall(r"[a-z][a-z\-]{2,}",
                                          (course_name or "").lower())
                    if w not in {"master", "masters", "msc", "bsc", "bachelor",
                                 "degree", "program", "programme", "course",
                                 "of", "in", "and", "the", "for"}]
    counts: Dict[str, int] = {}
    for text in student_texts:
        for w in re.findall(r"[a-z][a-z\-]{3,}", (text or "").lower()):
            if w not in _STOPWORDS:
                counts[w] = counts.get(w, 0) + 1
    ranked = sorted(counts, key=lambda w: (-counts[w], w))
    terms: List[str] = []
    for w in course_terms + ranked:
        if w not in terms:
            terms.append(w)
        if len(terms) >= max_terms:
            break
    return " ".join(terms)


def _norm_tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z]{2,}", (text or "").lower())
            if w not in {"the", "of", "and", "for"}}


def _name_match(query: str, candidate: str) -> float:
    """Token-overlap similarity in [0,1]; exact normalized name = 1."""
    q, c = _norm_tokens(query), _norm_tokens(candidate)
    if not q or not c:
        return 0.0
    if " ".join(sorted(q)) == " ".join(sorted(c)):
        return 1.0
    return len(q & c) / max(len(q), len(c))


def lookup_faculty(
    university_name: str,
    course_name: str = "",
    student_texts: Sequence[Optional[str]] = (),
    *,
    transport: Optional[Transport] = None,
    timeout: float = 4.0,
    mailto: Optional[str] = None,
    semantic_scholar_key: Optional[str] = None,
    max_faculty: int = 5,
    since_year: Optional[int] = None,
    use_cache: bool = True,
) -> FacultyLookupResult:
    """Best-effort verified faculty-paper lookup. Never raises."""
    uni = (university_name or "").strip()
    topic = extract_topic_query(course_name, student_texts)
    result = FacultyLookupResult(university_name=uni, topic_query=topic)
    if not uni:
        result.status = "no_results"
        result.notes = "No university name supplied."
        return result
    if since_year is None:
        since_year = time.localtime().tm_year - 6

    cache_key = f"{uni.lower()}|{topic}|{since_year}"
    if use_cache and transport is None:
        hit = _cache.get(cache_key)
        if hit and time.time() - hit[0] < _CACHE_TTL_SECONDS:
            return hit[1]

    fetch = transport or _default_transport(timeout)
    try:
        _lookup_openalex(result, fetch, mailto=mailto,
                         since_year=since_year, max_faculty=max_faculty)
    except Exception as exc:  # noqa: BLE001 - enrichment must never be fatal
        logger.warning("faculty_openalex_failed",
                       extra={"error": f"{type(exc).__name__}: {exc}",
                              "university": uni})
        result.status = "failed"
        result.notes = "OpenAlex lookup failed; trying Semantic Scholar."

    if not result.verified_faculty:
        try:
            _lookup_semantic_scholar(
                result, fetch, api_key=semantic_scholar_key,
                max_faculty=max_faculty)
        except Exception as exc:  # noqa: BLE001
            logger.warning("faculty_semantic_scholar_failed",
                           extra={"error": f"{type(exc).__name__}: {exc}",
                                  "university": uni})
            if result.status == "not_run":
                result.status = "failed"

    if result.verified_faculty:
        result.status = "ok"
    elif result.faculty:
        result.status = "no_results"
        result.notes = (
            "Found authors on related papers but could not verify their "
            "affiliation with this university -- check them manually before "
            "naming anyone in the SOP.")
    elif result.status in ("not_run", "ok"):
        result.status = "no_results"
        if not result.notes:
            result.notes = ("No recently-publishing authors verified for "
                            "this university/topic in the scholarly indexes.")

    if use_cache and transport is None and result.status == "ok":
        _cache[cache_key] = (time.time(), result)
    return result


def _qs(params: Dict[str, Any]) -> str:
    return urllib.parse.urlencode(
        {k: v for k, v in params.items() if v not in (None, "")})


def _lookup_openalex(result: FacultyLookupResult, fetch: Transport, *,
                     mailto: Optional[str], since_year: int,
                     max_faculty: int) -> None:
    search_name = _ALIASES.get(result.university_name.strip().lower(),
                               result.university_name)
    url = f"{OPENALEX_BASE}/institutions?" + _qs({
        "search": search_name, "per-page": 5,
        "select": "id,display_name,works_count,country_code,ror,type",
        "mailto": mailto})
    data = fetch(url, {})
    candidates = (data or {}).get("results") or []
    best, best_score = None, 0.0
    for cand in candidates:
        score = _name_match(search_name, cand.get("display_name") or "")
        if score > best_score:
            best, best_score = cand, score
    # Below 0.5 the top hit is as likely a different institution with a
    # similar name; naming its faculty would be a fabrication risk.
    if best is None or best_score < 0.5:
        result.status = "institution_unresolved"
        result.notes = ("Could not confidently match this university in "
                        "OpenAlex, so no faculty were suggested.")
        return
    inst_id = str(best.get("id") or "").rstrip("/").split("/")[-1]
    result.institution_id = inst_id
    result.institution_name = best.get("display_name") or ""
    result.institution_match = best_score

    works_url = f"{OPENALEX_BASE}/works?" + _qs({
        "search": result.topic_query or None,
        "filter": (f"authorships.institutions.id:{inst_id},"
                   f"from_publication_date:{since_year}-01-01"),
        "per-page": 25,
        "select": ("id,title,display_name,publication_year,cited_by_count,"
                   "doi,authorships,topics"),
        "mailto": mailto})
    data = fetch(works_url, {})
    works = (data or {}).get("results") or []

    by_author: Dict[str, FacultyCandidate] = {}
    for work in works:
        title = (work.get("title") or work.get("display_name") or "").strip()
        if not title:
            continue
        paper = FacultyPaper(
            title=title[:300],
            year=work.get("publication_year"),
            cited_by_count=int(work.get("cited_by_count") or 0),
            url=(work.get("doi") or work.get("id") or ""))
        topics = [t.get("display_name") for t in (work.get("topics") or [])[:3]
                  if isinstance(t, dict) and t.get("display_name")]
        for authorship in work.get("authorships") or []:
            inst_ids = {str(i.get("id") or "").rstrip("/").split("/")[-1]
                        for i in (authorship.get("institutions") or [])
                        if isinstance(i, dict)}
            if inst_id not in inst_ids:
                continue  # co-author from elsewhere -- not this university
            author = authorship.get("author") or {}
            name = (author.get("display_name") or "").strip()
            if not name:
                continue
            cand = by_author.setdefault(name.lower(), FacultyCandidate(
                name=name, affiliation_verified=True, source="openalex"))
            if all(p.title != paper.title for p in cand.matched_papers):
                cand.matched_papers.append(paper)
            for t in topics:
                if t not in cand.topics and len(cand.topics) < 4:
                    cand.topics.append(t)

    topic_terms = _norm_tokens(result.topic_query)
    for cand in by_author.values():
        cand.matched_papers.sort(
            key=lambda p: (-(p.year or 0), -p.cited_by_count))
        overlap = len(topic_terms & _norm_tokens(
            " ".join(p.title for p in cand.matched_papers)
            + " " + " ".join(cand.topics)))
        recent = max((p.year or since_year) for p in cand.matched_papers)
        cand.score = (3.0 * len(cand.matched_papers) + 1.5 * overlap
                      + 0.3 * max(0, recent - since_year)
                      + min(2.0, sum(p.cited_by_count
                                     for p in cand.matched_papers) / 100.0))
        cand.matched_papers = cand.matched_papers[:2]

    ranked = sorted(by_author.values(), key=lambda c: -c.score)
    result.faculty = ranked[:max_faculty]
    result.source_urls = [p.url for c in result.faculty
                          for p in c.matched_papers if p.url][:6]


def _lookup_semantic_scholar(result: FacultyLookupResult, fetch: Transport,
                             *, api_key: Optional[str],
                             max_faculty: int) -> None:
    query = f'"{result.university_name}" {result.topic_query}'.strip()
    url = f"{SEMANTIC_SCHOLAR_BASE}/paper/search?" + _qs({
        "query": query, "limit": 20,
        "fields": "title,year,citationCount,authors,externalIds,url,venue"})
    headers = {"x-api-key": api_key} if api_key else {}
    data = fetch(url, headers)
    papers = (data or {}).get("data") or []
    uni_tokens = _norm_tokens(result.university_name)

    by_author: Dict[str, FacultyCandidate] = {}
    for item in papers:
        title = (item.get("title") or "").strip()
        if not title:
            continue
        doi = ((item.get("externalIds") or {}).get("DOI") or "")
        paper = FacultyPaper(
            title=title[:300], year=item.get("year"),
            cited_by_count=int(item.get("citationCount") or 0),
            url=(f"https://doi.org/{doi}" if doi else item.get("url") or ""))
        for author in item.get("authors") or []:
            name = (author.get("name") or "").strip()
            if not name:
                continue
            affiliations = author.get("affiliations") or []
            verified = any(
                len(uni_tokens & _norm_tokens(str(a))) >=
                max(1, len(uni_tokens) - 1)
                for a in affiliations)
            cand = by_author.setdefault(name.lower(), FacultyCandidate(
                name=name, affiliation_verified=verified,
                source="semantic_scholar"))
            cand.affiliation_verified = cand.affiliation_verified or verified
            if all(p.title != paper.title for p in cand.matched_papers):
                cand.matched_papers.append(paper)
    for cand in by_author.values():
        cand.score = 3.0 * len(cand.matched_papers) + min(
            2.0, sum(p.cited_by_count for p in cand.matched_papers) / 100.0)
        cand.matched_papers = cand.matched_papers[:2]
    ranked = sorted(by_author.values(),
                    key=lambda c: (not c.affiliation_verified, -c.score))
    # Keep any OpenAlex (verified) entries first; append fallback candidates.
    existing = {c.name.lower() for c in result.faculty}
    result.faculty = (result.faculty
                      + [c for c in ranked if c.name.lower() not in existing]
                      )[:max_faculty]
    for cand in result.faculty:
        for p in cand.matched_papers:
            if p.url and p.url not in result.source_urls:
                result.source_urls.append(p.url)
    result.source_urls = result.source_urls[:6]


def format_fit_context(result: FacultyLookupResult,
                       max_faculty: int = 3) -> str:
    """Prompt-ready block. Verified faculty only; empty string otherwise.

    The instructions are deliberately restrictive: at most two names, each
    tied to the student's own work, paper titles paraphrased not quoted,
    and an explicit verify-before-submitting flag in key_points. This is
    the anti-name-dropping guardrail, not decoration.
    """
    verified = result.verified_faculty[:max_faculty]
    if not verified:
        return ""
    lines = [
        "VERIFIED FACULTY-PAPER FIT (from scholarly indexes; these authors "
        f"published with a {result.institution_name or result.university_name} "
        "affiliation recently -- current faculty/supervision status is NOT "
        "confirmed):",
    ]
    for cand in verified:
        papers = "; ".join(
            f'"{p.title}" ({p.year})' if p.year else f'"{p.title}"'
            for p in cand.matched_papers[:2])
        topics = f" Topics: {', '.join(cand.topics[:3])}." if cand.topics else ""
        lines.append(f"- {cand.name}: {papers}.{topics}")
    lines.append(
        "Rules for using this: name AT MOST TWO of these people, and only "
        "where their paper's actual problem connects to a specific thing "
        "the student built/measured or a gap the student stated -- same "
        "paragraph, explicit link. Paraphrase the paper's problem in your "
        "own words; never quote the title as praise and never claim the "
        "student has read/contacted them. If no genuine connection exists, "
        "name nobody. Add a key_point telling the student to verify each "
        "named person's current role and read the paper before submitting.")
    return "\n".join(lines)


def enrich_insights(insights: UniversityInsights,
                    result: FacultyLookupResult) -> UniversityInsights:
    """Fold verified faculty into insights for fact-check/UI.

    Deliberately does NOT flip ``used_live_research``: client-supplied
    insights must stay untrusted in the generation prompt (see
    ``prompts/generation.py``). Faculty reach the model only through
    ``format_fit_context`` as a separate, server-verified block.
    """
    for cand in result.verified_faculty:
        label = cand.name
        if cand.matched_papers:
            p = cand.matched_papers[0]
            label += f" -- {p.title}" + (f" ({p.year})" if p.year else "")
        if label not in insights.notable_programs_or_faculty:
            insights.notable_programs_or_faculty.append(label[:300])
        if cand.name not in insights.verified_entities:
            insights.verified_entities.append(cand.name)
    for url in result.source_urls:
        if url not in insights.source_urls:
            insights.source_urls.append(url)
    return insights
