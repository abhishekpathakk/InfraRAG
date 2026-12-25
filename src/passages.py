"""Chooses which passages an answer quotes, and which page comes first.

Both screens show the first page and fold the others away, so the first page matters most.
The weights were chosen on questions already seen, see docs/RAG_BENCHMARK.md.
"""

import math
from collections.abc import Callable

from src.generator import content_words, split_breadcrumb
from src.models import DocumentChunk

Scored = tuple[DocumentChunk, float]

# The reranker's even odds: below this a passage is more likely irrelevant. The best one is always kept
MIN_PASSAGE_SCORE = 0.5
SUPPORT_WEIGHT = 0.3  # for the second and third good passage of the same page
RANK_WEIGHT = 0.4  # lost per place in the first search, which sees exact words such as alert names
# The fix often sits in the section after the one that names the problem
FOLLOWING_SECTIONS = 2
MIN_FOLLOWING_SCORE = 0.01  # drops a following section about something else, as on a page of definitions
MAX_PAGE_CHARS = 3000  # no section is added beyond this, but a passage is never cut


def log_odds(score: float) -> float:
    score = min(max(score, 1e-6), 1 - 1e-6)
    return math.log(score / (1 - score))


def text_lines(text: str) -> set[str]:
    return {" ".join(line.split()) for line in text.splitlines() if line.strip()}


def page_score(places: list[tuple[int, float]]) -> float:
    """Rates a page from the (place in the first search, score) of each of its candidates."""
    best, *others = sorted((log_odds(score) for _, score in places), reverse=True)
    support = sum(max(0.0, other) for other in others[:2])
    return best + SUPPORT_WEIGHT * support - RANK_WEIGHT * min(place for place, _ in places)


def select_passages(
    query: str,
    candidates: list[Scored],
    keep: int,
    following: Callable[[DocumentChunk, int], list[DocumentChunk]],
    score: Callable[[str], float] | None = None,
) -> list[Scored]:
    """
    Returns the passages to quote, the best page first.

    `candidates` are in the order of the first search. `following` returns the next sections of a
    page. Without `score`, a reranker, no following sections are added.
    """
    words = content_words(query)
    best = sorted(candidates, key=lambda pair: pair[1], reverse=True)[:keep]
    relevant = [(chunk, value) for chunk, value in best if words & content_words(chunk.content)]
    if not relevant:
        return []
    cutoff = min(relevant[0][1], MIN_PASSAGE_SCORE)
    passages: list[Scored] = []
    shown: set[str] = set()
    for chunk, value in relevant:
        # Only line-for-line repeats are dropped: `/var/log/x` and `/host/var/log/x` are different answers
        lines = text_lines(split_breadcrumb(chunk.content)[1])
        if value >= cutoff and not lines <= shown:
            passages.append((chunk, value))
            shown |= lines

    pages: dict[str, list[tuple[int, float]]] = {}
    for place, (chunk, value) in enumerate(candidates):
        pages.setdefault(chunk.path, []).append((place, value))
    first = max((chunk.path for chunk, _ in passages), key=lambda path: page_score(pages[path]))
    page = [pair for pair in passages if pair[0].path == first]
    others = [pair for pair in passages if pair[0].path != first]

    if score:
        size = sum(len(chunk.content) for chunk, _ in page)
        quoted = {chunk.chunk_id for chunk, _ in page}
        for chunk in following(page[0][0], FOLLOWING_SECTIONS):
            if chunk.chunk_id in quoted or size + len(chunk.content) > MAX_PAGE_CHARS:
                continue
            value = score(chunk.content)
            if value >= MIN_FOLLOWING_SCORE:
                page.append((chunk, value))
                size += len(chunk.content)
    return page + others
