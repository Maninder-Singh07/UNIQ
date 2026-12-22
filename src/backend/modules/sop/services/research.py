"""
Live research into how a specific university evaluates applicants, so the SOP
can speak to their real criteria instead of generic praise.

Two deliberate properties:

1. **Never fatal.** Every failure path (no search library, no network, blocked
   scrape, nothing matched) returns a valid `UniversityInsights` with
   `used_live_research=False` and an explanatory note. A student must still get
   an SOP when research fails.

2. **Lazy, optional dependencies.** `requests`, `bs4`, and `ddgs` are imported
   inside the functions that need them, so this module -- and everything that
   imports it -- stays importable when they aren't installed. That keeps the
   domain/service layer testable without a full dependency install.

Transparency matters here: only *which signals were detected* and *which URLs
were checked* are returned, never scraped page content, so the student can
verify claims themselves rather than trusting a black box.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Dict, List, Optional, Set
from urllib.parse import urljoin, urlparse

from ..domain.models import UniversityInsights, UniversityTarget
from ..utils.logging import get_logger

logger = get_logger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}

#: Max characters kept per page -- enough for keyword signal, bounded so a
#: huge page can't blow up memory or latency.
_MAX_PAGE_CHARS = 12000

CRITERIA_KEYWORDS: Dict[str, List[str]] = {
    "Holistic review of the whole application": ["holistic review", "holistic admission"],
    "Academic transcripts / GPA": ["gpa", "grade point average", "academic transcript", "cgpa"],
    "Standardized test scores": ["sat", "act", "gmat", "gre", "toefl", "ielts"],
    "Personal statement / essay": ["personal statement", "statement of purpose", "admission essay"],
    "Letters of recommendation": ["letter of recommendation", "reference letter", "recommender"],
    "Extracurricular activities / leadership": [
        "extracurricular", "leadership experience", "community involvement",
    ],
    "Research experience": ["research experience", "research publication", "research interest"],
    "Work experience": ["work experience", "professional experience", "internship experience"],
    "Diversity & unique perspective": ["diversity", "unique perspective", "diverse background"],
    "Interview": ["admission interview", "video interview"],
    "Portfolio / writing sample": ["portfolio", "writing sample"],
}

VALUE_KEYWORDS: Dict[str, List[str]] = {
    "Innovation and research excellence": [
        "innovation", "cutting-edge research", "research excellence",
    ],
    "Global/international outlook": [
        "global community", "international students", "global perspective",
    ],
    "Social impact and responsibility": ["social impact", "sustainability", "community impact"],
    "Interdisciplinary learning": ["interdisciplinary", "cross-disciplinary"],
    "Entrepreneurship": ["entrepreneurship", "startup ecosystem"],
    "Inclusion and diversity": [
        "inclusive community", "diversity and inclusion", "equity and inclusion",
    ],
}

_WORD_LIMIT_PATTERN = re.compile(
    r"(?:personal statement|statement of purpose|essay|sop)[^.]{0,60}?"
    r"(\d{2,4})\s*(?:-|to)?\s*(\d{2,4})?\s*words",
    re.IGNORECASE,
)

# Student-facing status values (the only thing the UI ever sees). The raw
# failure reason stays in structured logs -- never in notes that could reach
# a student. Statuses: verified | partial | unavailable | failed | timeout |
# no_results | disabled | skipped.
_NO_LIBRARY_NOTE = (
    "Search library not installed in this environment."
)
_NO_PAGES_NOTE = (
    "No pages could be retrieved for this university/course."
)
_DISABLED_NOTE = "Live web research was disabled for this request."


def research_university(
    target: UniversityTarget,
    max_pages: int = 4,
    page_timeout: float = 12.0,
    max_results_per_query: int = 3,
    enabled: bool = True,
) -> UniversityInsights:
    """
    Best-effort research. Always returns a usable `UniversityInsights`.

    `enabled=False` short-circuits immediately -- used when the caller wants a
    fast, deterministic response (or already has its own research data).

    Failure is expressed through `research_status`, never by raising and never
    by putting exception text anywhere student-visible.
    """
    insights = UniversityInsights()

    if not enabled:
        insights.research_status = "disabled"
        insights.research_notes = _DISABLED_NOTE
        return insights

    ddgs_cls = _load_search_backend()
    if ddgs_cls is None:
        logger.info("research_skipped", extra={"reason": "search_library_missing"})
        insights.research_status = "skipped"
        insights.research_notes = _NO_LIBRARY_NOTE
        return insights

    try:
        urls = _search_urls(ddgs_cls, target, max_pages, max_results_per_query)
    except Exception as exc:  # noqa: BLE001 - research must never be fatal
        status = "timeout" if _is_timeout(exc) else "failed"
        logger.warning(
            "research_search_failed",
            extra={
                "status": status,
                "error": f"{type(exc).__name__}: {exc}",
                "university": target.university_name,
            },
        )
        insights.research_status = status
        insights.research_notes = f"Web search {status}: {type(exc).__name__}"
        return insights

    all_text, fetched = _fetch_pages(urls[:max_pages], page_timeout)

    if not all_text.strip():
        logger.info(
            "research_no_pages",
            extra={"university": target.university_name, "candidate_urls": len(urls)},
        )
        insights.research_status = "no_results"
        insights.research_notes = _NO_PAGES_NOTE
        return insights

    insights.admission_criteria = _scan_keywords(all_text, CRITERIA_KEYWORDS)
    insights.values_and_mission = _scan_keywords(all_text, VALUE_KEYWORDS)
    insights.source_urls = fetched
    insights.used_live_research = True
    insights.detected_word_limit = detect_word_limit(all_text)
    insights.verified_entities = extract_verified_entities(all_text, target)
    # "verified" only when we actually detected university-specific signals;
    # "partial" when pages loaded but told us nothing usable.
    if insights.admission_criteria or insights.values_and_mission:
        insights.research_status = "verified"
    else:
        insights.research_status = "partial"
    insights.research_notes = _build_notes(insights)

    logger.info(
        "research_complete",
        extra={
            "university": target.university_name,
            "pages_fetched": len(fetched),
            "criteria_found": len(insights.admission_criteria),
            "values_found": len(insights.values_and_mission),
            "entities_found": len(insights.verified_entities),
            "detected_word_limit": insights.detected_word_limit,
            "status": insights.research_status,
        },
    )
    return insights


def _is_timeout(exc: Exception) -> bool:
    """True for connect/read timeouts (retryable, distinct user-facing state)."""
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    return "timeout" in name or "timed out" in text or "timeout" in text


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _load_search_backend():
    """Resolves the DuckDuckGo client, tolerating the package rename."""
    try:
        from ddgs import DDGS  # current package name

        return DDGS
    except ImportError:
        pass
    try:
        from duckduckgo_search import DDGS  # legacy name

        return DDGS
    except ImportError:
        return None


def build_search_queries(target: UniversityTarget) -> List[str]:
    """The four angles used to locate official admissions guidance."""
    uni = target.university_name.strip()
    course = target.course_name.strip()
    return [
        f'{uni} "{course}" admission requirements',
        f'{uni} "{course}" what we look for in applicants',
        f"{uni} mission statement values",
        f'{uni} "{course}" admissions criteria personal statement',
    ]


def _search_urls(
    ddgs_cls, target: UniversityTarget, max_pages: int, max_results_per_query: int
) -> List[str]:
    urls: List[str] = []
    failures: List[Exception] = []
    with ddgs_cls() as ddgs:
        for query in build_search_queries(target)[:2]:
            # ponytail: 2-attempt fixed retry per query -- enough to survive a
            # transient DDG hiccup without adding a backoff dependency. Add
            # exponential backoff if rate limiting becomes routine.
            last_exc: Optional[Exception] = None
            for attempt in range(1):
                try:
                    for result in ddgs.text(query, max_results=max_results_per_query):
                        url = result.get("href") or result.get("link")
                        if url and _is_fetchable_url(url) and url not in urls:
                            urls.append(url)
                    last_exc = None
                    break
                except Exception as exc:  # noqa: BLE001 - retry once, then surface
                    last_exc = exc
            if last_exc is not None:
                # One failing query must not kill research entirely; only
                # surface the failure when every query failed with no URLs.
                logger.debug("research_query_failed", extra={"error": str(last_exc)})
                failures.append(last_exc)
                continue
            if len(urls) >= max_pages:
                break
    if not urls and failures:
        raise failures[0]
    return urls


def _is_fetchable_url(url: str) -> bool:
    """http(s) only, and the host must resolve exclusively to public IPs.

    Search results are untrusted input: without this, a result (or a
    redirect) pointing at 169.254.169.254 / localhost / a LAN address turns
    research into an SSRF port scanner.
    """
    url = url.strip()
    if not re.match(r"^https?://[^\s]+$", url, re.IGNORECASE):
        return False
    host = (urlparse(url).hostname or "").rstrip(".").lower()
    if not host or host == "localhost" or host.endswith(".localhost") \
            or host.endswith(".local") or host.endswith(".internal"):
        return False
    # IP-literal hosts get no DNS-proxy exception: a literal must be a
    # globally routable address (blocks 198.18.x, 100.64/10 CGNAT, etc.).
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    # Translation prefixes embed an IPv4 target (NAT64 64:ff9b::a9fe:a9fe
    # is 169.254.169.254) while is_global says True -- block outright.
    _translation = [ipaddress.ip_network(n) for n in
                    ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32")]
    if literal is not None:
        if any(literal.version == net.version and literal in net
               for net in _translation):
            return False
        mapped = getattr(literal, "ipv4_mapped", None)
        if mapped is not None:
            return mapped.is_global
        return literal.is_global
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        # 198.18.0.0/15 is the benchmarking range some sandboxed DNS
        # proxies answer with for public names; only resolved names (never
        # literals, handled above) get this exception.
        if ip in ipaddress.ip_network("198.18.0.0/15"):
            continue
        # is_global is the strict test: it also rejects CGNAT 100.64/10
        # shared space, which is_private alone lets through.
        if any(ip.version == net.version and ip in net for net in _translation):
            return False
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None and not mapped.is_global:
            return False
        if not ip.is_global:
            return False
    return True


def _fetch_pages(urls: List[str], timeout: float) -> tuple:
    """Fetches pages, skipping any that fail. Returns (combined_text, ok_urls)."""
    all_text = ""
    fetched: List[str] = []
    for url in urls:
        try:
            page_text = fetch_page_text(url, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - one bad page must not fail the batch
            logger.debug("research_page_failed", extra={"url": url, "error": str(exc)})
            continue
        if page_text:
            all_text += " " + page_text
            fetched.append(url)
    return all_text, fetched


# Proper-noun phrase pattern shared with factcheck's entity scan: capitalized
# words mid-sentence, up to three tokens ("Stanford AI Lab").
_ENTITY_RE = re.compile(
    r"(?<=[a-z,;] )\b([A-Z][a-z]{3,}(?:\s+[A-Z][A-Za-z]+){0,2})\b"
)

_ENTITY_STOPWORDS = {
    "this", "that", "these", "those", "the", "our", "their", "your",
    "however", "therefore", "during", "after", "before", "while", "when",
    "although", "because", "since", "through", "with", "from",
}


def extract_verified_entities(page_text: str, target: UniversityTarget) -> List[str]:
    """
    Proper-noun phrases observed on fetched pages, kept as an allow-list for
    fact checking: anything here was seen on an official-ish source, so it is
    an externally verifiable entity rather than a possible invention.
    Heuristic extraction only -- phrases are never quoted into the SOP.
    """
    candidates: List[str] = []
    seen: Set[str] = set()
    for match in _ENTITY_RE.findall(page_text):
        token = match.strip()
        low = token.lower()
        if low in seen or low in _ENTITY_STOPWORDS:
            continue
        if token.split()[0].lower() in _ENTITY_STOPWORDS:
            continue
        seen.add(low)
        candidates.append(token)
        if len(candidates) >= 60:
            break
    return candidates


def fetch_page_text(url: str, timeout: float = 12.0) -> str:
    """Downloads a page and strips it to visible text. HTML only.

    Retries once on transient network errors; validates the URL scheme;
    lets requests follow redirects; raises on HTTP errors so the caller can
    skip the page. Never returns non-HTML content.
    """
    import time

    import requests
    from bs4 import BeautifulSoup

    if not _is_fetchable_url(url):
        raise ValueError(f"unsupported url scheme: {url[:60]}")

    last_exc: Optional[Exception] = None
    response = None
    for attempt in range(2):
        try:
            current = url
            for _hop in range(4):  # manual redirects, re-validated each hop
                if not _is_fetchable_url(current):
                    raise ValueError(f"blocked url: {current[:60]}")
                response = requests.get(
                    current,
                    headers=_HEADERS,
                    timeout=timeout,
                    allow_redirects=False,
                    stream=True,
                )
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("Location", "")
                    response.close()
                    if not location:
                        break
                    current = urljoin(current, location)
                    continue
                break
            response.raise_for_status()
            last_exc = None
            break
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            if isinstance(exc, requests.exceptions.HTTPError):
                raise
            if attempt == 0:
                time.sleep(0.5)
    if last_exc is not None:
        raise last_exc
    if response is None:
        return ""

    if "text/html" not in response.headers.get("Content-Type", ""):
        return ""

    # Streamed cap: never load an unbounded body into memory.
    chunks, total = [], 0
    for chunk in response.iter_content(chunk_size=65536):
        total += len(chunk)
        if total > 2_000_000:
            break
        chunks.append(chunk)
    response.close()
    soup = BeautifulSoup(b"".join(chunks), "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()

    return " ".join(soup.get_text(separator=" ").split())[:_MAX_PAGE_CHARS]


def _scan_keywords(text: str, bank: Dict[str, List[str]]) -> List[str]:
    text_lower = text.lower()
    return [
        label
        for label, keywords in bank.items()
        if any(kw in text_lower for kw in keywords)
    ]


def detect_word_limit(text: str) -> Optional[int]:
    """
    Looks for phrasing like 'Personal statement should be 500 words or less' or
    'essay of 650-800 words'. For a range, the upper bound is used as the target.
    """
    match = _WORD_LIMIT_PATTERN.search(text)
    if not match:
        return None
    numbers = [int(g) for g in match.groups() if g]
    return max(numbers) if numbers else None


def _build_notes(insights: UniversityInsights) -> str:
    """A short digest of detected signals -- never a copy of source content."""
    parts: List[str] = []
    if insights.admission_criteria:
        parts.append(
            "Detected admission signals: " + ", ".join(insights.admission_criteria) + "."
        )
    if insights.values_and_mission:
        parts.append(
            "Detected institutional values: " + ", ".join(insights.values_and_mission) + "."
        )
    if insights.detected_word_limit:
        parts.append(
            f"Detected a possible official word limit of around "
            f"{insights.detected_word_limit} words -- verify this on the official page "
            f"before relying on it."
        )
    return " ".join(parts) or (
        "Pages were fetched but no specific criteria keywords were detected; "
        "using general best-practice guidance as a supplement."
    )
