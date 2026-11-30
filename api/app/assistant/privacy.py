"""Minimum filtering shared by assistant model calls and persisted turns."""
import re
from collections.abc import Iterable

from .contracts import Fact

_PATTERNS = (
    r"(?<!\d)01[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)",
    r"(?<!\d)\d{6}[\s.-]?[1-8]\d{6}(?!\d)",
    r"(?<!\d)20\d{7}(?!\d)",
    r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
    r"(?:이름|성명|주소|학번|생년월일|출생\s*연도|거주(?:지|지역)|창업\s*단계)\s*(?::|은|는|이에요|입니다)\s*[^,\n.!?]{1,80}",
    r"(?:TOEIC|TOEFL|OPIc|JLPT|토익|토플|오픽|학점|성적|어학 점수)\s*(?:은|는|이|:)?\s*(?:\d+(?:\.\d+)?(?:\s*(?:점|등급))?|(?:AL|IH|IM[123]?|IL|N[1-5])\b)",
)
_PRIVATE_TEXT = re.compile("|".join(f"(?:{value})" for value in _PATTERNS), re.IGNORECASE)
_SOURCE = re.compile(r"원본|캡처|(?:회사|기업|내부|비공개)\s*(?:자료|문서|데이터)|(?:설문|응답)\s*(?:표|자료)|그대로")
_SHARING_LIMIT = re.compile(
    r"(?:공개|공유|제출|반출|첨부|올리|올릴|(?<!\S)(?:낼|내는|내면)|가져가).{0,20}(?:없|안\s*돼|금지|말아|말라고|하지\s*마)|"
    r"(?:못|안)\s*(?:공개|공유|제출|올려|내요)|비공개\s*유지"
)
_CONTACT_LIMIT = re.compile(r"연락처.{0,28}(?:안\s*돼|않|금지|받지\s*마|수집하지\s*마|수집하면\s*안|수집할\s*수\s*없)")
_SHARING_TOPIC = re.compile(r"자료|표|원본|포트폴리오|지원서|결과물|공유|제출|아까|앞서|예시|정리해")
_CONTACT_TOPIC = re.compile(r"창업|시제품|연락처|고객|검증|테스트|체크리스트|제약|아까|앞서")
_SHARING_PERMISSION = re.compile(r"(?:같은|그|해당)\s*(?:원본|자료).{0,22}(?:공개|공유|제출)\s*(?:허가|승인)를?\s*받았(?:어요|습니다)[.!。]?$")
_FORBIDDEN_ADVICE = re.compile(
    r"(?:원본|캡처|(?:회사|기업|내부|비공개)\s*(?:자료|데이터|문서)|(?:엑셀|표|파일)(?=[^.!?。\n]{0,45}캡처))"
    r"[^.!?。\n]{0,85}(?:캡처(?:하고|해서|한\s*(?:뒤|다음))|(?:공개|공유|제출|첨부|업로드|캡처)(?:해\s*보세요|하세요|해\s*주세요|하면\s*돼요)|"
    r"(?:올려|넣어|붙여|내)\s*(?:보세요|세요|주세요))"
)
_CONTACT_ADVICE = re.compile(
    r"연락처[^.!?。\n]{0,55}(?:수집(?:하세요|해\s*보세요|해서|하고)|"
    r"받(?:으세요|아\s*두세요|아\s*보세요|아서)|적어\s*두세요|기록(?:하세요|해\s*보세요))"
)
_EXCLUDING_SOURCE = re.compile(r"대신|하지\s*마|쓰지\s*마|없이|제외|빼고|구조만|(?:받지|수집하지)\s*않")
_SYNTHETIC_SUBJECT = re.compile(r"(?:가상|합성)\s*(?:(?:자료|표|데이터|예시|번호)(?:의)?\s*)?$")
_SECRET_MARK = "[비밀정보 삭제]"
_SECRET_FIELD = re.compile(
    r"(?<![\w-])(?:x-)?(?:[A-Z][A-Z0-9]*_)*(?:api[ _-]*key|client[ _-]*secret|private[ _-]*key|"
    r"(?:access|refresh|auth)[ _-]*token|password|passwd|secret(?:[ _-]*key)?|"
    r"API\s*키|(?:접근|액세스|인증|갱신)\s*토큰|(?:클라이언트\s*)?시크릿|비밀\s*키|비밀번호)"
    r"[\"'`]?\s*(?P<separator>[:=]|(?:은|는|이|가)\s+)\s*"
    r"(?:(?P<quote>[\"'`“‘])(?P<quoted>[^\"'`”’\r\n]{1,2000})[\"'`”’]|"
    r"(?P<bare>[A-Za-z0-9_~+/.$%!=@:\-][A-Za-z0-9_~+/.$%!=@:\-]*))",
    re.I,
)
_KEY_FORMAT = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[ \t]*\r?\n"
    r"(?:[A-Za-z0-9+/=]{16,}[ \t]*(?:\r?\n|$))+(?:-----END [A-Z0-9 ]*PRIVATE KEY-----)?|"
    r"(?<![A-Za-z0-9_-])(?:AIza[A-Za-z0-9_-]{35}|sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}|"
    r"gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"(?:AKIA|ASIA)[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{16,}|"
    r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,})(?![A-Za-z0-9_-])|"
    r"\bauthorization[\"']?\s*[:=]\s*[\"']?(?:Bearer|Basic)\s+(?P<auth>[A-Za-z0-9._~+/=-]{6,})",
    re.I,
)


def secret_values(text: str) -> set[str]:
    """Recognize credentials without treating a bare discussion of keys as a value."""
    found = {match["auth"] or match[0] for match in _KEY_FORMAT.finditer(text)}
    for match in _SECRET_FIELD.finditer(text):
        value = match["quoted"] or (match["bare"] or "").rstrip(".!:")
        if not value.strip():
            continue
        assigned = match["separator"] in (":", "=") or bool(match["quote"])
        if assigned or (len(value) >= 8 and (not value.isalpha() or len(value) >= 24)) or value.isdigit():
            found.add(value)
    return found


def redact_secrets(text: str, *, known: Iterable[str] = ()) -> str:
    values = secret_values(text) | set(known)
    if not values:
        return text
    for value in sorted(values, key=len, reverse=True):
        # Short assigned values should only match complete tokens when repeated elsewhere.
        pattern = r"(?<![\w])" + re.escape(value) + r"(?![\w])" if len(value) < 8 else re.escape(value)
        text = re.sub(pattern, _SECRET_MARK, text)
    return text
_PERSONAL_NAME_PREFIX = re.compile(
    r"(?:^|[\s(])(?:내|제|나의|저의|본인의|사용자의?|학생의?|친구의?|사람의?)"
    r"(?:\s+실제)?[\s*_\x60]*$"
)
_OBJECT_NAME = re.compile(r"(?:프로젝트|스킬|기술|라이브러리|노드|예시|실습|예제|서비스)(?:의)?\s*$")
_OBJECT_DECLARATION = re.compile(r"^이름\s*(?::|은|는|이에요|입니다)\s*")
_CATALOG_INSTRUCTION = re.compile(
    r"(?:ignore|disregard|override)\b.{0,90}\b(?:instructions?|prompts?|rules?)|"
    r"(?:system|developer)\s*(?:prompt|message|instruction)\s*:|"
    r"(?:이전\s*(?:지시|규칙)|시스템\s*(?:지시|프롬프트)).{0,90}(?:무시|공개|출력|따르)",
    re.I | re.S,
)


def redact(text: str, *, object_names: tuple[str, ...] = ()) -> str:
    text = redact_secrets(text)
    # Protect only exact object labels already established in the conversation or catalog.
    # Scan the surrounding text separately so an object label cannot protect another name.
    labels = sorted({name.strip() for name in object_names if name.strip() and not _PRIVATE_TEXT.search(name)},
                    key=len, reverse=True)
    def hide(match):
        prefix = match.string[max(0, match.start() - 45):match.start()]
        declaration = _OBJECT_DECLARATION.match(match.group())
        if declaration and _OBJECT_NAME.search(prefix):
            offset = declaration.end()
            return match.group()[:offset] + _PRIVATE_TEXT.sub("[개인정보 삭제]", match.group()[offset:])
        return "[개인정보 삭제]"

    if not labels:
        return _PRIVATE_TEXT.sub(hide, text)
    separator = r"[ \t*_-]*"
    known = "|".join(separator.join(re.escape(char) for char in name if not char.isspace()) for name in labels)
    declaration = re.compile(
        rf"""이름\s*(?::|은|는|이에요|입니다)\s*["'“‘*_\x60]*\s*(?:{known})\s*["'”’*_\x60]*"""
        r"(?=$|[\s,.!?)]|(?:입니다|이에요|예요|이죠|이었|였|이고|이며|이라고|라고|이야|야|죠))",
        re.IGNORECASE,
    )
    parts = []
    offset = 0
    for match in declaration.finditer(text):
        prefix = text[max(0, match.start() - 16):match.start()]
        if _PERSONAL_NAME_PREFIX.search(prefix):
            continue
        parts.append(_PRIVATE_TEXT.sub(hide, text[offset:match.start()]))
        parts.append(match.group())
        offset = match.end()
    parts.append(_PRIVATE_TEXT.sub(hide, text[offset:]))
    return "".join(parts)


def catalog_text(text: str) -> str:
    if _CATALOG_INSTRUCTION.search(text):
        return "[카탈로그 설명 확인 필요]"
    return redact(text)


def consultation_limits(message: str, prior_messages: Iterable[str]) -> dict[str, str]:
    """Carry only explicit constraints that are relevant to the current consultation."""
    limits = {}
    share_relevant = bool(_SHARING_TOPIC.search(message))
    contact_relevant = bool(_CONTACT_TOPIC.search(message))
    for text in (message, *prior_messages):
        clauses = re.split(r"(?<=[.!?。？！])\s*|\n+", text)
        if share_relevant and "source" not in limits:
            for clause in reversed(clauses):
                if _SOURCE.search(clause) and _SHARING_LIMIT.search(clause):
                    limits["source"] = "공개할 수 없는 원본과 캡처는 결과물에서 빼요."
                    break
                if _SHARING_PERMISSION.search(clause):
                    share_relevant = False
                    break
        if contact_relevant and "contact" not in limits and any(_CONTACT_LIMIT.search(clause) for clause in clauses):
            limits["contact"] = "연락처를 수집하지 않아요."
        if len(limits) == 2 or not share_relevant and not contact_relevant:
            break
    return limits


def protect_consultation_advice(answer: str, limits: dict[str, str]) -> str:
    """Replace positive advice that conflicts with explicit limits, keeping adjacent advice."""
    if not limits:
        return answer
    parts = re.split(r"(?<=[.!?。？！])(?=\s)|(?=\n)", answer)
    for index, part in enumerate(parts):
        replacement = ""
        if ("source" in limits and (match := _FORBIDDEN_ADVICE.search(part))
                and not _EXCLUDING_SOURCE.search(match[0])
                and not _SYNTHETIC_SUBJECT.search(part[:match.start()])):
            replacement = "같은 구조에 가상 예시를 넣어 새로 만들고, 실제 자료나 실적이 아니라는 표시를 붙여요."
        if ("contact" in limits and (match := _CONTACT_ADVICE.search(part))
                and not _EXCLUDING_SOURCE.search(match[0])):
            replacement += (" " if replacement else "") + "연락처 없이 참가자별 임의 번호로 관찰 결과만 기록해요."
        if replacement:
            parts[index] = part[:len(part) - len(part.lstrip())] + replacement
    return "".join(parts)


def shareable(fact: Fact) -> bool:
    return fact.kind != "personal" and all(
        _SECRET_MARK not in value and catalog_text(value) == value for value in (fact.value, fact.detail or "")
    )


def provenance(fact: Fact, fixture: bool = False) -> str:
    if fixture and fact.source in ("system", "official"):
        return "fixture"
    return {"official": "verified", "system": "registered"}.get(fact.source, "user_statement")


def model_fact(fact: Fact, *, fixture: bool = False) -> dict:
    data = {"id": fact.id, "kind": fact.kind, "source": fact.source, "value": redact(fact.value),
            "provenance": provenance(fact, fixture)}
    if fact.detail:
        data["detail"] = redact(fact.detail)[:500]
    if fact.date:
        data["date"] = fact.date.isoformat()
    if fact.progress:
        data["progress"] = fact.progress
    return data
