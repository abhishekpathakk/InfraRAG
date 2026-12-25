"""Recognises questions about InfraRAG itself, such as "who built this" or "how is it deployed".

Visitors ask these without naming the project, so a search for the words alone finds pages about
other software. The chain tries the About page first for them, and searches as usual if it does not fit.
"""

import re

ABOUT_FILE = "about_infrarag_project.md"
ABOUT_PASSAGES = 2  # every section of the page names the project, so more would match any question

NAMED = re.compile(r"\binfra ?rag\b|\b(?:this|your) (?:project|site|website|web page|webpage|tool|demo|chatbot|bot|portfolio)\b", re.I)
IT = r"(?:this|it|you)"
# Whole questions only. "how does it work" is about the project, "how does it work with Istio" is not
WHOLE = re.compile(
    r"(?:(?:so|and|ok|okay|please|hi|hello|hey|can you|could you|tell me|show me|explain)[ ,]+)*(?:"
    r"(?:about )?(?:the )?(?:system )?(?:architecture|design|tech(?:nology)? stack)"
    r"|what(?:'s| is| are) (?:the|your) (?:system )?(?:architecture|tech(?:nology)? stack|limitations|limits|weaknesses)"
    r"|what (?:can|should|could) i ask(?: here| you| it)?"
    rf"|(?:what|who) (?:is this|are you)"
    rf"|who (?:built|made|created|wrote|developed|owns|designed) {IT}"
    r"|who(?:'s| is) (?:abhishek(?: pathak)?|the (?:author|developer|owner|creator))"
    rf"|how (?:does|do) {IT} work"
    rf"|how (?:accurate|good|reliable) (?:is|are) {IT}"
    rf"|how (?:is|was|did you|do you) (?:{IT} )?(?:deploy|host|built|build|test|measure)(?:ed)?(?: {IT})?"
    rf"|how (?:much|expensive) (?:does|is) {IT}(?: cost)?(?: to run)?"
    rf"|(?:is|are|does|do) {IT} (?:using |use |use an? |using an? |an? )?(?:chatgpt|gpt|openai|llm|ai|language model)"
    r"|(?:what|which) (?:tech|technology|technologies|tech stack|stack|tools|aws services|models?) (?:did|do|does|are|is) (?:you|this|it)(?: use| using)?"
    r"|(?:what|how) (?:would|could|can|will) (?:you|be) (?:improved?|do better|do differently|change)(?: next)?"
    r"|why (?:did|do) you (?:choose|chose|pick) (?:an? |the )?[\w ]{2,25}"
    r"|why (?:no|not(?: use)?|did(?: you|n't you)(?: not)? use|do(?: you|n't you)(?: not)? use) (?:an? |the )?[\w ]{2,25}"
    rf"|what was (?:the )?(?:hardest|biggest|most difficult) (?:\w+)(?: {IT})?"
    r")[ ?.!]*",
    re.I,
)


def about_query(query: str) -> str | None:
    """The question with the project named in it, or None when it is not about the project."""
    text = " ".join(query.split())
    if NAMED.search(text):
        return NAMED.sub("the InfraRAG project", text)
    return f"{text.rstrip(' ?.!')} in the InfraRAG project?" if WHOLE.fullmatch(text) else None
