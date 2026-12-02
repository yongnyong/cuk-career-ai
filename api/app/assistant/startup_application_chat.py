"""신청서 문항을 비서와 대화로 보완한다.

모델이 저장된 팀 정보·기억·현재 문항을 보고 문항 문장을 다듬는다. 모델을 쓸 수 없으면
startup_application.apply_request 의 규칙 처리(질문이면 안내, 답변이면 문항에 덧붙임)로 넘어간다.
"""
import hashlib
from datetime import datetime, timezone

from .startup_application import (GUIDANCE, LABELS, ApplicationField, ApplicationRequest, apply_request, inputs)

INSTRUCTION = (
    "너는 대학생 창업팀의 창업경진대회 신청서 작성을 돕는 비서다. data.field 문항 하나만 다룬다. "
    "data 에 있는 사실(팀 정보, 기억, 현재 문항 내용, 학생의 요청)만 사용하고 없는 사실·수치·실적을 지어내지 않는다. "
    "학생이 문항에 쓸 내용을 주었거나 저장된 정보로 정리해 달라고 하면 value 에 신청서에 그대로 넣을 완성 문장을 쓴다. "
    "완료한 일과 앞으로 할 일을 구분하고, 검증하지 않은 내용은 가설이라고 적는다. "
    "정보가 부족하거나 학생이 무엇을 쓸지 물었으면 value 는 빈 문자열로 두고 reply 에서 필요한 것을 한두 가지 질문한다. "
    "reply 는 학생에게 하는 짧은 한국어 답변이다."
)
SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}, "value": {"type": "string"}},
          "required": ["reply", "value"]}
PLAN_FACTS = (("idea", "아이디어"), ("customer", "대상 고객"), ("problem", "고객 문제"), ("format", "핵심 기능"),
              ("differentiator", "차별점"), ("artifacts", "현재 보유 결과물"), ("goal", "목표"),
              ("strengths", "팀 보유 역량"), ("gaps", "보완할 역량"), ("support", "필요한 지원"))


def chat_application(service, user_id, request, state):
    from .contracts import ChatResult, Conversation, Turn
    from .errors import Conflict, ModelUnavailable
    from .history import MAX_TURNS
    from .model import generate_for, model_phase
    from .privacy import redact

    conversation = state.conversations.get(request.conversation_id, Conversation())
    if request.conversation_id not in state.conversations and len(state.conversations) >= 32:
        raise Conflict("보관할 수 있는 대화 수에 도달했어요.")
    fingerprint = hashlib.sha256(request.model_dump_json().encode()).hexdigest() if request.request_id else None
    key = request.context.application_field
    message = redact(request.message).strip()
    plan = state.startup_plan
    changed = False
    if not plan or not plan.application:
        answer = "신청서 초안이 아직 없어요. ‘내 자료로 초안 만들기’를 먼저 눌러 주세요."
    else:
        plan = plan.model_copy(deep=True)
        application = plan.application
        previous = application.fields.get(key, ApplicationField())
        try:
            model = getattr(service, "model", None)
            if model is None:
                raise ModelUnavailable("모델이 설정되지 않았어요.")
            data = {
                "field": LABELS[key], "guidance": GUIDANCE[key], "current": previous.value, "request": message,
                "team": {label: getattr(plan, name) for name, label in PLAN_FACTS if getattr(plan, name)},
                "customerFeedback": application.feedback,
                "memory": [redact(fact.value) for fact in state.memory[-30:]],
                "recent": [item["text"] for item in application.messages[-6:] if item.get("field") == key],
            }
            output = generate_for(model, "startup_application", INSTRUCTION, data, SCHEMA)
            value = redact(str(output.get("value") or "")).strip()[:6000]
            answer = str(output.get("reply") or "").strip()
            if value:
                application.fields[key] = ApplicationField(
                    value=value, status="edited",
                    sources=list(dict.fromkeys([*previous.sources, "문항 보완 대화"])),
                    input_snapshot=inputs(plan, application, key))
                answer = answer or f"‘{LABELS[key]}’ 문항을 정리해 저장했어요."
                answer += f"\n\n저장한 내용\n{value}"
            elif not answer:
                answer = GUIDANCE[key]
            application.messages = [*application.messages, {"role": "user", "field": key, "text": message},
                                    {"role": "assistant", "field": key, "text": answer}][-40:]
        except (ModelUnavailable, ValueError, KeyError, TypeError):
            # 모델을 쓸 수 없을 때도 대화가 끊기지 않게 규칙으로 처리한다
            plan = apply_request(state.startup_plan.model_copy(deep=True), ApplicationRequest(
                revision=state.revision, action="chat", field_id=key, message=message[:6000]))
            answer = plan.application.messages[-1]["text"]
        changed = plan != state.startup_plan
        if changed:
            state.startup_plan = plan
    result = ChatResult(answer=redact(answer), conversation_id=request.conversation_id, startup_plan_updated=changed)
    conversation.turns.append(Turn(timestamp=datetime.now(timezone.utc), message=message, consultation_scope="startup",
        result=result, context=request.context, request_id=request.request_id, request_fingerprint=fingerprint))
    conversation.turns = conversation.turns[-MAX_TURNS:]
    state.conversations[request.conversation_id] = conversation
    with model_phase("storage_commit"):
        service.store.save_state(user_id, state)
    return result
