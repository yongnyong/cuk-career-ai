"""Select conversation context without changing the registered profile."""

import re

from .contracts import Conversation, Screen, Turn
from .history import RECENT_TURNS, earlier_user_summary

_EMPLOYMENT = re.compile(r"취업|이직|구직|채용|졸업\s*(?:까지|후)|(?:AI|백엔드|프론트엔드)\s*(?:서비스\s*)?개발자|지원\s*직무", re.I)
_STARTUP = re.compile(r"창업|사업\s*아이템|사업\s*계획|예비\s*창업|고객\s*인터뷰|MVP|시제품|프로토타입", re.I)
_SYNTHESIS = re.compile(r"지금까지|여태|종합|최종|전체.*(?:정리|요약)|(?:이야기|대화|말한\s*내용).*바탕")


def asks_for_synthesis(message: str) -> bool:
    return bool(_SYNTHESIS.search(message))


def continues_project_choice(message: str, screen: Screen, previous: Turn | None) -> bool:
    """Recognize an implementation choice immediately following project intake."""
    if screen.page != "home" or not previous or previous.context.page != "onboarding":
        return False
    return bool(
        re.search(r"먼저|부터|대신|비교|대안|다른\s*(?:방법|방식)|어느\s*쪽", message)
        and re.search(r"개발|구현|학습시|자동화|시연|테스트|시험해|검증|구축|"
                      r"(?:앱|기능|도구|제품|모델|서비스|화면|장치).{0,18}(?:만들|제작|설계)", message)
    )


def stated_scope(text: str) -> str | None:
    employment, startup = _EMPLOYMENT.search(text), _STARTUP.search(text)
    if employment and startup:
        return "employment" if employment.start() > startup.start() else "startup"
    return "employment" if employment else "startup" if startup else None


def consultation_scope(message: str, screen: Screen, conversation: Conversation, intake: bool) -> str | None:
    if screen.startup_node_id:
        return "startup"
    if screen.page == "tree" and (screen.skill_id or screen.program_id or screen.visible_node_name):
        return "skill"
    if explicit := stated_scope(message):
        return explicit
    if intake or screen.page == "onboarding":
        return "startup"
    for turn in reversed(conversation.turns[-10:]):
        if turn.context.page == "onboarding":
            break
        if scope := turn.consultation_scope or stated_scope(turn.message):
            if scope == "skill" and screen.page != "tree":
                break
            return scope
    return None


def _turn_scope(turn: Turn) -> str | None:
    return turn.consultation_scope or (
        "startup" if turn.context.page == "onboarding" or turn.context.startup_node_id else stated_scope(turn.message)
    )


def scoped_history(conversation: Conversation, scope: str | None) -> Conversation:
    if scope is None and not any(turn.context.page == "onboarding" for turn in conversation.turns):
        return conversation
    turns = []
    excluded = False
    for turn in conversation.turns:
        topic = _turn_scope(turn)
        if topic and topic != scope and (topic == "startup" or scope in ("employment", "startup")):
            excluded = True
            continue
        turns.append(turn)
    summary = conversation.summary
    if excluded:
        # A stored summary has no per-turn scope. Rebuild from attributable user messages only.
        summary = ""
        if scope in ("employment", "startup"):
            summary = earlier_user_summary(turn for turn in turns[:-RECENT_TURNS] if _turn_scope(turn) == scope)
    return conversation.model_copy(update={"turns": turns, "summary": summary})
