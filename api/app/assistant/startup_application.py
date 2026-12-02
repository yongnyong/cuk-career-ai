"""Grounded, editable drafts for one verified Catholic University application."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TEMPLATE_URL = "https://www.catholic.ac.kr/ko/campuslife/notice.do?articleNo=277684&attachNo=227459&mode=download"
LABELS = {"name": "아이템명", "overview": "아이템 개요", "problem": "문제 인식(Problem)",
          "solution": "실현 가능성(Solution)", "growth": "성장전략", "team": "팀 구성(Team)",
          "team_name": "팀명", "startup_status": "창업여부", "sector": "아이템 분야",
          "representative": "대표자 성명", "department": "학과(부)", "phone": "휴대전화",
          "email": "E-mail", "members": "참가자 명단", "images": "이미지·설계도 설명"}
FieldId = Literal["name", "overview", "problem", "solution", "growth", "team", "team_name",
                  "startup_status", "sector", "representative", "department", "phone", "email", "members", "images"]
GUIDANCE = {
    "name": "아이템을 한 줄로 설명해 주세요.",
    "overview": "누가 어떤 상황에서 쓰며, 핵심 기능과 제공할 혜택은 무엇인가요? 가격은 정해졌을 때만 적어 주세요.",
    "problem": "고객이 겪는 불편과 현재 해결 방법의 한계는 무엇인가요? 직접 확인한 피드백이 있으면 알려주세요.",
    "solution": "현재 만든 결과물과 앞으로 구현할 기능, 최종 산출물·일정을 알려주세요. 계획과 완료한 일을 구분해 주세요.",
    "growth": "수익을 얻을 방식과 첫 고객에게 알릴 방법은 무엇인가요? 아직 검증하지 않았다면 가설이라고 적어 주세요.",
    "team": "팀원별 담당 역할과 실제 보유 역량·경험은 무엇인가요?",
    "team_name": "팀 이름을 알려주세요.", "startup_status": "창업자 또는 예비창업자 중 현재 상태를 알려주세요.",
    "sector": "반도체, AI·모빌리티, 바이오, 신재생에너지, 양자, 디지털전환, 기타 중 해당 분야를 적어주세요.",
    "representative": "대표자 성명을 직접 입력해 주세요.", "department": "대표자 학과(부)를 알려주세요.",
    "phone": "연락처는 내려받은 파일에서 직접 작성할 수 있어요.", "email": "이메일은 내려받은 파일에서 직접 작성할 수 있어요.",
    "members": "팀원별 성명·학과·학번·학적상태를 작성하세요. 연락처 등은 파일에서 직접 작성할 수 있어요.",
    "images": "첨부할 이미지·설계도의 제목과 설명을 적어 주세요. 실제 이미지는 내려받은 파일에 삽입하세요.",
}


class ApplicationField(BaseModel):
    value: str = ""
    status: Literal["draft", "edited", "missing"] = "missing"
    sources: list[str] = Field(default_factory=list)
    input_snapshot: dict[str, str] = Field(default_factory=dict)


class StartupApplication(BaseModel):
    template_id: Literal["cuk-global-2026"] = "cuk-global-2026"
    source_url: str = TEMPLATE_URL
    project_id: str
    goal_id: str
    feedback: str = ""
    fields: dict[FieldId, ApplicationField] = Field(default_factory=dict)
    messages: list[dict[str, str]] = Field(default_factory=list, max_length=40)


class ApplicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    action: Literal["generate", "save", "chat"]
    field_ids: list[FieldId] | None = Field(default=None, min_length=1, max_length=15)
    values: dict[FieldId, str] = Field(default_factory=dict, max_length=15)
    feedback: str | None = Field(default=None, max_length=3000)
    field_id: FieldId | None = None
    message: str | None = Field(default=None, min_length=1, max_length=6000)
    replace: bool = False


def inputs(plan, application, field_id):
    """Capture only facts that the particular field uses, for staleness checks."""
    if field_id == "name":
        return {"아이디어": plan.idea}
    if field_id == "overview":
        return {"아이디어": plan.idea, "대상 고객": plan.customer, "보유 결과물": plan.artifacts}
    if field_id == "problem":
        return {"학생이 기록한 고객 피드백": application.feedback, "고객 문제": plan.problem}
    mapping = {"solution": ("artifacts", "format", "differentiator"), "team": ("strengths",)}
    labels = {"artifacts": "현재 보유 결과물", "format": "핵심 기능", "differentiator": "차별점",
              "strengths": "팀 보유 역량"}
    return {labels[key]: getattr(plan, key) for key in mapping.get(field_id, ())}


def apply_request(plan, request):
    from .privacy import redact

    application = plan.application or StartupApplication(project_id=plan.project_id, goal_id=plan.goal_id)
    if request.feedback is not None:
        application.feedback = redact(request.feedback).strip()
    for key, value in request.values.items():
        if len(value) > 6000:
            raise ValueError("문항별 초안은 6,000자까지 저장할 수 있어요.")
        application.fields[key] = ApplicationField(
            value=redact(value).strip(), status="edited", sources=["사용자 직접 수정"],
            input_snapshot=inputs(plan, application, key))
    if request.action == "chat":
        import re
        if not request.field_id or not request.message or not request.message.strip():
            raise ValueError("보완할 문항과 답변을 입력해 주세요.")
        key = request.field_id
        message = redact(request.message).strip()
        previous = application.fields.get(key, ApplicationField())
        # Questions ask for guidance; they must never become application claims.
        question = bool(re.search(r"[?？]$|(?:뭘|무엇을|어떻게|어떤).*(?:써|적|작성|알려|하나요)", message))
        if question:
            reply = GUIDANCE[key]
        else:
            value = message if request.replace or not previous.value else previous.value + "\n" + message
            if len(value) > 6000:
                raise ValueError("문항이 6,000자를 초과해요. 직접 수정하거나 기존 내용 교체를 선택하세요.")
            application.fields[key] = ApplicationField(value=value, status="edited",
                sources=list(dict.fromkeys([*previous.sources, "문항 보완 대화"])), input_snapshot=inputs(plan, application, key))
            reply = f"‘{LABELS[key]}’에 답변을 반영했어요. 문항에서 직접 수정하거나 원본 서식 HWP를 다시 내려받을 수 있어요."
        application.messages = [*application.messages,
            {"role": "user", "field": key, "text": message}, {"role": "assistant", "field": key, "text": reply}][-40:]
    if request.action == "generate":
        for key in request.field_ids or list(LABELS):
            previous = application.fields.get(key)
            if previous and previous.status == "edited":
                continue
            facts = inputs(plan, application, key)
            if key == "name":
                value = plan.idea
            elif key == "overview":
                value = plan.idea.strip()
                if value and plan.customer.strip():
                    value += f"의 대상 고객은 {plan.customer}입니다."
                if value and plan.artifacts and plan.artifacts not in ("없음", "없어요", "아직 없음"):
                    value += f" 팀이 등록한 현재 보유 결과물은 ‘{plan.artifacts}’입니다."
            elif key == "problem":
                value = "\n".join(filter(None, [plan.problem,
                    "팀이 기록한 고객 피드백은 다음과 같습니다.\n" + application.feedback if application.feedback else ""]))
            else:
                value = "\n".join(f"{label}: {text}" for label, text in facts.items() if text)
            application.fields[key] = ApplicationField(value=value, status="draft" if value else "missing",
                sources=[label for label, text in facts.items() if text], input_snapshot=facts)
    plan.application = application
    return plan


def application_view(plan):
    """Derived metadata never changes the stored student edits."""
    if not plan or not plan.application:
        return None
    return {key: field.input_snapshot != inputs(plan, plan.application, key)
            for key, field in plan.application.fields.items()}
