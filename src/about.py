"""Recognises questions about InfraRAG itself, such as "who built this" or "how is it deployed".

Visitors ask these without naming the project, so a search for the words alone finds pages about
other software. The chain scores the About page for them, and searches as usual if it does not fit.
GitLab users also write "this project", so a question that names infrastructure or asks how to do
something is never taken for one about InfraRAG, unless it says InfraRAG.
"""

import re

ABOUT_FILE = "about_infrarag_project.md"
ABOUT_PASSAGES = 2  # every section of the page names the project, so more would match any question
ABOUT_THRESHOLD = 0.9  # higher than for other pages, because naming the project raises every score

NAME = re.compile(r"\binfra ?rag\b", re.I)
SELF = re.compile(r"\b(?:this|your) (?:\w+ )?(?:project|site|website|page|tool|demo|chatbot|bot|app)\b", re.I)
POINTER = re.compile(r"\b(?:this|it|its|you|your|here)\b", re.I)
# Short questions that point at nothing, but make sense only about the project
BARE = re.compile(
    r"(?:(?:please|show|tell|me|explain|describe|what|who|is|are|the|about|system) )*"
    r"(?:architecture|tech stack|limitations|weaknesses|developer|author|creator|abhishek(?: pathak)?)",
    re.I,
)
ASKS = re.compile(
    r"\b(?:who|whose|what|when|where|which|why|how|is|are|was|were|does|do|did|has|have|can|could|will|would|should"
    r"|tell|show|explain|describe|list|give|about)\b",
    re.I,
)
TASK = re.compile(r"\bhow (?:do|can|should|would|could) (?:i|we)\b|\bhow to\b|\b(?:my|our)\b(?! questions?\b| (?:\w+ ){0,2}(?:search|question|query|answer) here\b)", re.I)
# In "what is S3 and when would I use it", the last word points at S3, not at the project
POINTS_BACK = re.compile(r"^(?:(?!\b(?:this|you|your|here|it|its)\b).)*\w\W+(?:and|or|but|if|when|because|while|after|before)\b(?:(?!\b(?:this|you|your|here|it|its)\b).)*\bits?\b", re.I)
# "It keeps failing" asks nothing, and "why is it down" is about the visitor's own system, not about this project
STATEMENT = re.compile(
    r"(?:(?:so|and|but|ok|okay|hey|hi|hello|help|please|now|sorry)\W+)*(?:it|this)(?:['’]s)? "
    r"(?:is|was|has|had|does|did|will|can|could|keeps?|just|still|always|never|not|gives?|says?|shows?|returns?|throws?|times?"
    r"|goes|went|gets?|got|looks?|seems?|needs?|takes?|stops?|stopped|starts?|started|\w+n['’]?t)\b",
    re.I,
)
TROUBLE = re.compile(
    r"(?:\bnot|n['’]?t|\bstopped) (?:\w+ )?(?:work|start|load|respond|open|connect|run|boot|sync)(?:s|ing)?\b"
    r"|\b(?:broken?|crash\w*|fail\w*|hang(?:s|ing)?|hung|stuck|down|dead|fix|time[sd]? out|wrong with)\b",
    re.I,
)
INFRASTRUCTURE = re.compile(
    r"\b(?:pod|node|container|image|cluster|namespace|deployment|service|ingress|gateway|pipeline|job|runner|merge request|branch"
    r"|error|alert|volume|bucket|instance|kubernetes|k8s|istio|gitlab|docker|helm|eks|ec2|rds)s?\b",
    re.I,
)


def about_query(query: str) -> str | None:
    """The question with the project named in it, or None when it cannot be about the project."""
    text = " ".join(query.split()).rstrip(" ?.!")
    if NAME.search(text):
        return f"{text}?"
    if TASK.search(text) or INFRASTRUCTURE.search(text) or POINTS_BACK.search(text):
        return None
    if not SELF.search(text) and (STATEMENT.match(text) or TROUBLE.search(text)):
        return None
    if SELF.search(text):
        return SELF.sub("the InfraRAG project", text) + "?"
    return f"{text} in the InfraRAG project?" if POINTER.search(text) or BARE.fullmatch(text) else None


def asks(query: str) -> bool:
    """True when the text has a word that asks for something, such as "what" or "show"."""
    return bool(ASKS.search(query))


def is_vague(query: str) -> bool:
    """True for words that only point at something and ask nothing, such as "this PRD"."""
    text = " ".join(query.split()).rstrip(" ?.!")
    return not (NAME.search(text) or SELF.search(text) or asks(text) or BARE.fullmatch(text))
