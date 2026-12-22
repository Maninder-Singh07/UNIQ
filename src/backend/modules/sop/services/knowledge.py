"""
SOP Knowledge Base retrieval (Phase 5 of the Agent-2 upgrade).

Curated admissions-writing principles live in `knowledge_data/sop_knowledge.json`
with explicit source metadata (`source_type`, `reliability`) so official content
can be added later without code changes. Retrieval is deterministic tag matching
against a query's tags (field, degree level, document type, topic).

# ponytail: tag-match RAG -- no embeddings/vector store. If retrieval recall
# becomes a real problem with 100+ items, swap `_retrieve()` for an embedding
# index; callers only depend on `retrieve_guidance()` returning list[dict].
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any, Dict, List

_DATA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "knowledge_data",
    "sop_knowledge.json",
)


@lru_cache(maxsize=1)
def _load_data() -> Dict[str, Any]:
    with open(_DATA_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def retrieve_guidance(tags: List[str], max_items: int = 8) -> List[Dict[str, Any]]:
    """
    Returns the most relevant knowledge items for `tags`, best match first.
    Tags are matched case-insensitively; items tagged 'any' always apply but
    rank below exact matches.
    """
    wanted = {t.strip().lower() for t in tags if t and t.strip()}
    scored: List[tuple] = []
    for category in _load_data()["categories"]:
        cat_tags = {t.lower() for t in category.get("tags", [])}
        for item in category.get("items", []):
            overlap = len(cat_tags & wanted)
            if overlap == 0:
                continue
            scored.append((-overlap, item["id"], item))
    scored.sort(key=lambda entry: (entry[0], entry[1]))

    results = [dict(entry[2], matched_tags=sorted(cat_tags & wanted))
               for entry in scored[:max_items]]
    return results


def mistake_phrases() -> Dict[str, List[str]]:
    """Cliche + AI-sounding phrase banks from the knowledge base."""
    return _load_data()["mistakes"]


def guidance_digest(tags: List[str], max_items: int = 8) -> str:
    """
    Flat text digest of retrieved guidance, sized for prompt injection.
    One compact line per item (id-attributed, first three guidance points) so
    growing the corpus never crowds core items out of the digest.
    """
    lines: List[str] = []
    for item in retrieve_guidance(tags, max_items=max_items):
        guidance = "; ".join(item.get("guidance", [])[:3])
        lines.append(f"[{item['id']}] {item.get('title', '')}: {guidance}")
    return "\n".join(lines)
