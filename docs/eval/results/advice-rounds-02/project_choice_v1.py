from __future__ import annotations
import re

def continues_project_choice(message: str, screen: Screen, previous: Turn | None) -> bool:
    """Recognize an implementation choice immediately following project intake."""
    if screen.page != "home" or not previous or previous.context.page != "onboarding":
        return False
    return bool(
        re.search(r"먼저|부터|대신|비교|대안|다른\s*(?:방법|방식)|어느\s*쪽", message)
        and re.search(r"개발|만들|제작|구현|학습시|자동화|시연|테스트|시험해|검증|설계|구축", message)
    )


