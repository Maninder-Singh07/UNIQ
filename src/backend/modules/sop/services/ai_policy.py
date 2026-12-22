"""Per-university AI-use policy for application writing.

Why this exists: UniQ generates a full AI draft. A growing set of
universities prohibit submitting AI-drafted application essays (some
require disclosure of *any* AI use, some make applicants attest the writing
is their own, and false attestation can rescind an offer). A student who
pastes a UniQ draft into a Cornell/TUM-style application is not just
writing badly -- they may be violating a signed attestation. The product
must say so, per university, before they submit.

Evidence standard: only policies read on the university's own page are
marked ``verified_primary``. Everything else is a secondary summary and is
labelled as such with "verify on the program page" -- policies change
every cycle and vary by graduate field/department within one university,
so a stale hard-coded "allowed" would be worse than no entry.

Checked 22 Dec 2026:
  - Cornell Graduate School (primary, updated 1 Sep 2026): brainstorming,
    grammar/spelling, short-phrase translation permitted; generating an
    outline/draft/significant portion prohibited; disclosure of any GenAI
    use required; attestation at submission; no reliance on AI detectors
    as primary evidence.
    https://gradschool.cornell.edu/admissions/application-steps/important-application-policies/use-of-generative-ai-in-graduate-admissions-applications
  - Secondary roundups (GradPilot 21-program check, Oct 2026; Yocket):
    Caltech/Harvard GSAS/CMU Heinz/Northwestern/Michigan Rackham restrict
    to minor edits or prohibit AI-generated text with attestation; TUM is
    reported to reject applications using AI to create documents; UIUC/UC
    Davis/Oxford allow organising/grammar help only. Kaplan (Nov 2025,
    220 admissions officers): 68% of colleges had no official AI-essay
    policy, 30% banned AI writing, 2% formally allowed it -- so "no policy
    found" must never be presented as "allowed".
"""
from __future__ import annotations

from typing import Any, Dict, Optional

CHECKED = "2026-12-22"

# stance: drafting_prohibited_disclosure | drafting_prohibited |
#         editing_only | unknown
_REGISTRY: Dict[str, Dict[str, Any]] = {
    "cornell": {
        "university": "Cornell University",
        "stance": "drafting_prohibited_disclosure",
        "verified_primary": True,
        "source_url": (
            "https://gradschool.cornell.edu/admissions/application-steps/"
            "important-application-policies/"
            "use-of-generative-ai-in-graduate-admissions-applications"),
        "summary": (
            "Cornell Graduate School prohibits using AI to outline, draft, "
            "or write a significant portion of the SOP, requires disclosure "
            "of any AI use in the statement, and requires an attestation "
            "that the writing is your own. Brainstorming and grammar "
            "checks are permitted. Use this draft only as brainstorming "
            "input, write the submitted statement yourself, and include "
            "their AI-use disclosure."),
    },
    "caltech": {
        "university": "California Institute of Technology",
        "stance": "drafting_prohibited", "verified_primary": False,
        "source_url": "https://gradpilot.com/news/do-grad-schools-check-for-ai-sop",
        "summary": ("Reported policy: application essays must be written "
                    "entirely by the applicant; AI-generated text is not "
                    "acceptable. Verify on the program page."),
    },
    "harvard": {
        "university": "Harvard University",
        "stance": "editing_only", "verified_primary": False,
        "source_url": "https://gradpilot.com/news/do-grad-schools-check-for-ai-sop",
        "summary": ("Reported GSAS policy: AI may only suggest minor edits "
                    "or identify grammatical errors; using it to develop "
                    "the work is forbidden. Verify on the program page."),
    },
    "carnegie mellon": {
        "university": "Carnegie Mellon University",
        "stance": "drafting_prohibited", "verified_primary": False,
        "source_url": "https://gradpilot.com/news/do-grad-schools-check-for-ai-sop",
        "summary": ("Reported Heinz College policy: submitting AI-generated "
                    "material may result in automatic denial. Verify on "
                    "the program page."),
    },
    "northwestern": {
        "university": "Northwestern University",
        "stance": "drafting_prohibited", "verified_primary": False,
        "source_url": "https://gradpilot.com/news/do-grad-schools-check-for-ai-sop",
        "summary": ("Reported policy: you attest that written materials are "
                    "your own work and not the product of generative AI. "
                    "Verify on the program page."),
    },
    "technical university of munich": {
        "university": "Technical University of Munich",
        "stance": "drafting_prohibited", "verified_primary": False,
        "source_url": "https://yocket.com/blog/chatgpt-for-sop",
        "summary": ("Reported policy: AI tools cannot be used to create "
                    "application documents; applications found using AI "
                    "are rejected. Verify on the program page."),
    },
    "tum": {
        "university": "Technical University of Munich",
        "stance": "drafting_prohibited", "verified_primary": False,
        "source_url": "https://yocket.com/blog/chatgpt-for-sop",
        "summary": ("Reported policy: AI tools cannot be used to create "
                    "application documents; applications found using AI "
                    "are rejected. Verify on the program page."),
    },
    "oxford": {
        "university": "University of Oxford",
        "stance": "editing_only", "verified_primary": False,
        "source_url": "https://yocket.com/blog/chatgpt-for-sop",
        "summary": ("Reported graduate guidance: AI permitted for spelling/"
                    "grammar, formatting and initial research; the ideas "
                    "and final text must be your own. Verify on the "
                    "program page."),
    },
}

_GENERIC = {
    "university": None,
    "stance": "unknown",
    "verified_primary": False,
    "source_url": None,
    "summary": (
        "No verified AI-use policy for this university in UniQ's registry. "
        "That does not mean AI drafting is allowed: many universities "
        "prohibit AI-written application essays or require disclosure, and "
        "policies vary by program. Check this program's admissions page "
        "before submitting, and treat this draft as a starting point to "
        "rewrite in your own words."),
}


def policy_for(university_name: Optional[str]) -> Dict[str, Any]:
    """Best-known AI-use policy for a university (never raises)."""
    name = (university_name or "").strip().lower()
    for key, entry in _REGISTRY.items():
        if key in name:
            return {**entry, "checked": CHECKED}
    return {**_GENERIC, "university": university_name, "checked": CHECKED}


def policy_warning(university_name: Optional[str]) -> str:
    """One student-safe warning line for the generate response."""
    policy = policy_for(university_name)
    if policy["stance"] == "unknown":
        return ("AI-use rules vary by university and program -- check this "
                "program's admissions page before submitting; many "
                "prohibit AI-drafted statements or require disclosure.")
    return policy["summary"]
