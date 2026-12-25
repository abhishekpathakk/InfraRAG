"""Chooses which passages an answer quotes, and which page comes first.

Both screens show the first page and fold the others away, so the first page matters most.
The weights were chosen on questions already seen, see docs/RAG_BENCHMARK.md.
"""

import math
import re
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
TITLE_WEIGHT = 4.0  # for a heading that names exactly the thing a "what is X" question asks about
MAX_PAGE_CHARS = 3000  # no section is added beyond this, but a passage is never cut


def log_odds(score: float) -> float:
    score = min(max(score, 1e-6), 1 - 1e-6)
    return math.log(score / (1 - score))


DEFINITION = re.compile(r"\bwhat(?:'s| is| are)\s+(?:an?\s+|the\s+)?([\w /-]+?)(?:\s+(?:used for|in|and (?:when|why|how|what))\b.*)?[\s?.!]*$", re.I)
GENERIC_WORDS = {"general", "overview", "basic", "introduction", "concept", "kubernete", "gitlab", "aws", "amazon"}


def name_words(text: str) -> set[str]:
    """Words that name a thing: singular, without product names unless there is nothing else."""
    words = {word.rstrip("s") for word in content_words(text)}
    return words - GENERIC_WORDS or words


def title_match(query: str, chunk: DocumentChunk) -> float:
    """From 0 to 1: how exactly a heading names the X of a "what is X" question. 0 for other questions."""
    asked = DEFINITION.search(query)
    subject = name_words(asked[1]) if asked else set()
    if not subject:
        return 0.0
    page, _, section = split_breadcrumb(chunk.content)[0].partition(" > ")
    opening = section in ("", "General Overview")
    match = 0.0
    # Another section of the right page is less likely to say what the thing is
    for heading, weight in ((page, 1.0 if opening else 0.8), (section, 0.0 if opening else 1.0)):
        words = name_words(heading)
        match = max(match, weight * len(subject & words) / len(subject | words))
    return match


def text_lines(text: str) -> set[str]:
    return {" ".join(line.split()) for line in text.splitlines() if line.strip()}


def page_score(places: list[tuple[int, float]]) -> float:
    """Rates a page from the (place in the first search, rating) of each of its candidates."""
    best, *others = sorted((rating for _, rating in places), reverse=True)
    support = sum(max(0.0, other) for other in others[:2])
    return best + SUPPORT_WEIGHT * support - RANK_WEIGHT * min(place for place, _ in places)


def select_passages(
    query: str,
    candidates: list[Scored],
    keep: int,
    page_of: Callable[[DocumentChunk], list[DocumentChunk]],
    score: Callable[[str], float] | None = None,
) -> list[Scored]:
    """
    Returns the passages to quote, the best page first.

    `candidates` are in the order of the first search. `page_of` returns all sections of a chunk's
    page in reading order. Without `score`, a reranker, no other sections of the page are added.
    """
    words = content_words(query)
    ratings = {
        (chunk.path, chunk.chunk_id): log_odds(value) + TITLE_WEIGHT * title_match(query, chunk) for chunk, value in candidates
    }

    def rating(pair: Scored) -> float:
        return ratings[pair[0].path, pair[0].chunk_id]

    best = sorted(candidates, key=rating, reverse=True)[:keep]
    relevant = [(chunk, value) for chunk, value in best if words & content_words(chunk.content)]
    if not relevant:
        return []
    cutoff = min(max(value for _, value in relevant), MIN_PASSAGE_SCORE)
    passages: list[Scored] = []
    shown: set[str] = set()
    for chunk, value in relevant:
        # Only line-for-line repeats are dropped: `/var/log/x` and `/host/var/log/x` are different answers
        lines = text_lines(split_breadcrumb(chunk.content)[1])
        if value >= cutoff and not lines <= shown:
            passages.append((chunk, value))
            shown |= lines

    pages: dict[str, list[tuple[int, float]]] = {}
    for place, pair in enumerate(candidates):
        pages.setdefault(pair[0].path, []).append((place, rating(pair)))
    first = max((chunk.path for chunk, _ in passages), key=lambda path: page_score(pages[path]))
    page = [pair for pair in passages if pair[0].path == first]
    others = [pair for pair in passages if pair[0].path != first]

    if score:
        size = sum(len(chunk.content) for chunk, _ in page)
        quoted = {chunk.chunk_id for chunk, _ in page}
        sections = page_of(page[0][0])
        place = next(i for i, chunk in enumerate(sections) if chunk.chunk_id == page[0][0].chunk_id)
        # A page titled X says what X is in its opening section
        opening = sections[0]
        if opening.chunk_id != page[0][0].chunk_id and title_match(query, opening) == 1.0:
            value = dict((chunk.chunk_id, known) for chunk, known in page).get(opening.chunk_id) or score(opening.content)
            if value >= MIN_PASSAGE_SCORE:
                page = [(opening, value)] + [pair for pair in page if pair[0].chunk_id != opening.chunk_id]
                size += 0 if opening.chunk_id in quoted else len(opening.content)
                quoted.add(opening.chunk_id)
        for chunk in sections[place + 1 : place + 1 + FOLLOWING_SECTIONS]:
            if chunk.chunk_id in quoted or size + len(chunk.content) > MAX_PAGE_CHARS:
                continue
            value = score(chunk.content)
            if value >= MIN_FOLLOWING_SCORE:
                page.append((chunk, value))
                size += len(chunk.content)
    return page + others
