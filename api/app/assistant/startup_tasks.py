"""Concrete startup work definitions and the artifacts each task can reuse."""
import re
from dataclasses import dataclass

from .response_style import particle

ACTION_HINTS = ("", "preorder", "demo", "launch", "competition", "customer", "market", "business_model", "business_plan")
_TARGET_WINDOW = re.compile(
    r"오늘|내일|(?:이번|다음)\s*(?:주|달)|"
    r"(?:\d{1,2}|한|두|세)\s*(?:개월|달|주|일)\s*(?:이내|안에|까지|내에)"
)
_DEMO_VALIDATION = re.compile(r"검증|비교|정확도|(?:시간|누락|오류).{0,16}(?:줄이|단축|감소)")


@dataclass(frozen=True)
class Task:
    action: str
    title: str
    completion: str
    output: str
    stage: int
    uses: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()


def product_kind(idea: str) -> str:
    if re.search(r"AI|소프트웨어|앱|플랫폼|알고리즘|예측|자동화|SaaS", idea, re.I):
        return "software"
    if re.search(r"굿즈|의류|식품|음료|제품 제조|생활용품|키트|가구|쇼핑몰|온라인\s*판매", idea):
        return "physical"
    if re.search(r"코칭|교육|컨설팅|클래스|레슨|돌봄|체험|(?:상담|방문|수리|대행)\s*서비스", idea):
        return "service"
    return "unknown"


def artifact_types(text: str) -> set[str]:
    """Only explicit owned artifacts count. Unknown free text supplies no prerequisite."""
    found = set()
    patterns = (
        ("prototype", r"시제품|프로토타입|MVP|작동|구현|모듈|알고리즘|샘플"),
        ("design", r"도안|디자인|설계|커리큘럼"),
        ("customer_demo", r"시연본|시연 영상|고객.*시연.*완료"),
        ("customer_findings", r"인터뷰.*결과|고객.*검증.*결과|미팅.*기록"),
    )
    for clause in re.split(r"(?<=[.!。])\s+|(?:(?<=지만)|(?<=없고)|(?<=않고))[,，]?\s+", text):
        kinds = {kind for kind, pattern in patterns if re.search(pattern, clause, re.I)}
        if re.search(r"없|미보유|미완성|안\s*만들|(?:만들지|개발하지)\s*않|만들고\s*있|"
                     r"(?:개발|제작|구현|설계)\s*(?:전|중)|예정|계획", clause):
            found.difference_update(kinds)
        else:
            found.update(kinds)
    return found


def goal_intent(goal: str, hint: str = "") -> str:
    # Intent is independent of whether a prototype has already been supplied.
    rules = (
        ("competition", r"대회|경진|지원사업|패키지"),
        ("preorder", r"선주문|사전\s*판매|예약\s*판매"),
        ("launch", r"출시|런칭|론칭"),
        ("demo", r"시연|보여|데모"),
        ("prototype", r"(?:시제품|프로토타입|MVP).{0,35}(?:개발|만들|구현|제작|완성)|(?:개발|만들|구현|제작).{0,20}(?:시제품|프로토타입|MVP)"),
        ("meeting", r"미팅|첫\s*고객\s*만나"),
        ("business_plan", r"사업\s*계획서"),
        ("business_model", r"비즈니스\s*모델|사업\s*모델|수익\s*모델|손익"),
        ("market", r"(?:시장|경쟁사|경쟁\s*서비스)\s*(?:조사|분석|비교)"),
        ("customer", r"인터뷰|고객\s*조사|고객\s*검증"),
    )
    return next((intent for intent, pattern in rules if re.search(pattern, goal)),
                hint if hint and hint in (*ACTION_HINTS, "meeting") else "customer")


def task_for(plan, action: str) -> Task:
    kind = product_kind(f"{plan.idea} {plan.format}")
    audience = plan.customer or "초기 사용자"
    actor = audience + particle(audience, "이", "가")
    subject = plan.idea if len(plan.idea) <= 28 else "창업 아이템"
    problem = f"‘{plan.problem}’ 문제가 드러나는 상황" if plan.problem else f"{plan.idea}를 사용할 상황"
    workflow = f"‘{plan.format}’에서 가장 중요한 동작 하나" if plan.format else "핵심 과업 하나"
    prototype = {
        "software": f"{workflow}를 입력→처리→결과의 최소 흐름으로 구현하세요. 예시 입력 3개의 결과와 실패 사례 1개를 재현할 수 있게 남기세요.",
        "physical": f"{workflow}를 확인할 샘플을 만들고, 재료·제작 시간·사용 결과를 사진과 점검표로 남기세요.",
        "service": f"{workflow}를 한 사람과 모의 운영하세요. 참여 안내, 진행 시간, 의견을 담은 운영안과 시연 기록을 남기세요.",
        "unknown": f"{actor} {workflow}를 처음부터 끝까지 실행하는 시제품과 실행 방법을 저장하세요.",
    }[kind]
    if action == "prototype":
        if plan.strengths:
            prototype += f" 보유한 역량 가운데 이 동작에 필요한 것부터 활용하세요."
        if window := _TARGET_WINDOW.search(plan.goal):
            prototype += f" ‘{window[0].strip()}’ 목표에 맞춰 먼저 핵심 동작을 확인하고, 남은 시간에는 실패한 예시를 점검하세요."
        return Task(action, f"{subject} 핵심 사용 흐름 시제품", prototype, "prototype", 2, ("design",))
    tasks = {
        "customer": Task(action, f"{plan.customer} 첫 고객 미팅 기록",
            f"{plan.idea}를 사용할 상황, 현재 해결 방법과 사용 의사를 실제 고객에게 확인하고 질문·답변·발견 사항을 기록하세요.",
            "customer_findings", 1),
        "prototype": Task(action, f"{subject} 핵심 사용 흐름 시제품",
            f"대상 고객이 {plan.idea}의 핵심 과업 하나를 처음부터 끝까지 실행하는 시제품과 실행 방법을 저장하세요.",
            "prototype", 2, ("design",)),
        "choose_opportunity": Task(action, "우리 팀이 지원할 창업 공고 선택",
            "공고 목록에서 팀의 목표에 맞는 공고를 골라 ‘이 공고 준비하기’를 누르세요. 신청 자격과 기한은 원문에서 확인하세요.",
            "chosen_opportunity", 1),
        "market": Task(action, f"{subject} 시장·경쟁 조사",
            f"{actor} 사용하는 대안 3개의 제공 방식·가격·한계를 조사해 출처와 확인 날짜가 있는 비교표를 저장하세요.",
            "market_findings", 1, ("customer_findings",)),
        "business_model": Task(action, f"{subject} 수익 모델 가설",
            "구매자, 첫 판매 경로, 가격 가설, 제공 비용과 검증 방법을 한 페이지에 정리하세요. 확인한 숫자와 가정은 따로 표시하세요.",
            "business_model", 3, ("market_findings", "customer_findings", "offer")),
        "business_plan": Task(action, f"{subject} 사업계획서 초안",
            f"{problem}, 대안과 차이, 매출·비용 가정, 다음 검증 활동을 정리한 초안을 저장하세요.",
            "business_plan", 4, ("business_model", "market_findings", "customer_findings")),
    }
    if action in tasks:
        return tasks[action]
    if action == "demo":
        criteria = {
            "software": "가상 입력 자료, 작동하는 결과, 고객이 수정할 수 있는 화면을 담은 시연본과 원본 파일을 저장하세요.",
            "physical": "대상 고객이 샘플의 사용 방법, 크기·재질, 품질을 확인할 수 있는 시연 사진·영상과 고객 의견 기록을 저장하세요.",
            "service": f"{plan.customer}의 체험 순서, 제공 시간, 진행 자료와 체험 후 의견을 담은 서비스 시연 기록을 저장하세요.",
            "unknown": f"대상 고객이 {plan.idea}를 사용하는 핵심 과정과 결과, 고객 의견을 남길 방법을 담은 시연 자료를 저장하세요.",
        }
        completion = criteria[kind]
        if _DEMO_VALIDATION.search(plan.goal) and "prototype" in artifact_types(plan.artifacts):
            completion = (
                f"‘{plan.goal}’을 확인할 행동 하나를 정해요. {actor} 같은 난이도의 가상 입력으로 "
                "현재 방식과 시제품을 써 보게 하고 걸린 시간이나 누락 수를 기록해요. "
                "기록을 비교해서 그대로 둘 부분과 바꿀 부분 하나를 적으면 끝나요."
            )
        return Task(action, f"{plan.customer if len(plan.customer) <= 15 else '고객'} 미팅용 {subject} 시연본",
                    completion, "customer_demo", 3, ("prototype",), ("prototype",))
    if action == "preorder":
        criteria = {
            "physical": f"{plan.idea}의 기존 도안과 수량별 가격, 제작 기간, 수령 방식을 담은 편집 가능한 주문 페이지를 저장하세요.",
            "software": f"{plan.customer}의 사용 시나리오, {plan.idea}의 체험 신청, 도입 가격 가설, 도입 문의 경로를 담은 사전판매 페이지를 저장하세요.",
            "service": f"대상 고객이 {plan.idea}의 제공 범위, 예약 일정, 가격과 취소 조건을 확인하고 예약할 수 있는 페이지를 저장하세요.",
            "unknown": f"대상 고객이 {plan.idea}의 제공 내용, 가격 가설, 제공 시기와 신청 경로를 확인할 수 있는 선주문 페이지를 저장하세요.",
        }
        return Task(action, "첫 선주문 상품 페이지 초안", criteria[kind], "offer", 4,
                    ("design", "customer_demo", "customer_findings"))
    if action == "launch":
        detail = {
            "physical": "제품 사진, 가격, 제작·수령 일정",
            "software": "핵심 기능 화면, 체험 방법, 도입 가격 가설",
            "service": "제공 범위, 예약 일정, 가격 가설",
            "unknown": "제공 내용, 사용 방법, 가격 가설",
        }[kind]
        return Task(action, f"{plan.idea} 첫 출시 안내자료",
            f"{plan.customer}에게 전달할 {detail}, 문의 경로를 담은 출시 안내자료를 저장하세요.",
            "offer", 4, ("customer_demo", "customer_findings", "design"))
    raise ValueError("지원하지 않는 창업 행동입니다.")

