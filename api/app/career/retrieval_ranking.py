"""Posting-level fusion shared by production retrieval and offline experiments."""
from collections import defaultdict
from dataclasses import dataclass, asdict
import re


def requested_credentials(query):
    # A negative/alternative request is not a literal credential constraint.
    if re.search(r'없이|없어도|없는|제외|대신|대체|아닌|아니라', query):
        return []
    return list(dict.fromkeys(term.upper() for term in re.findall(
        r'(?<![A-Za-z0-9])(?:SQLD|SQLP|ADsP|ADP)(?![A-Za-z0-9])', query, re.I)))


def explicit_credential_evidence(query, sections):
    """Exact credential requests must not become generic qualification matches."""
    requested = requested_credentials(query)
    if not requested:
        return {}
    patterns = [re.compile(r'(?<![A-Za-z0-9])'+re.escape(term)+r'(?![A-Za-z0-9])', re.I) for term in requested]
    combine = any if re.search(r'또는|혹은|\bor\b', query, re.I) else all
    return {s.id: 1. for s in sections if not s.section_id.startswith('title:')
            and combine(pattern.search(s.quote) for pattern in patterns)}


@dataclass(frozen=True)
class FusionConfig:
    semantic_weight: float = 1.
    candidate_limit: int = 100
    require_semantic_support: bool = False
    cutoff: float = .4

    def as_dict(self):
        return asdict(self)


def fuse(lexical, semantic, config):
    # Gate is used only with a working semantic index, never for keyword fallback.
    supported = set(semantic)
    if config.require_semantic_support:
        lexical = [pid for pid in lexical if pid in supported]
    scores = defaultdict(float)
    for ranking, weight in ((lexical, 1.), (semantic, config.semantic_weight)):
        for rank, pid in enumerate(ranking[:config.candidate_limit], 1):
            scores[pid] += weight / (60 + rank)
    return sorted(scores, key=lambda pid: (-scores[pid], pid)), dict(scores)
