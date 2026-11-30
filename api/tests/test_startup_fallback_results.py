from app.assistant.startup_plan import StartupPlan, update_plan
from app.assistant.startup_tasks import task_for


def test_completed_interview_guide_is_history_not_completed_customer_evidence():
    plan = update_plan(StartupPlan(), {'idea': '러너 코칭', 'customer': '초보 러너', 'goal': '고객 인터뷰'})
    old = plan.nodes[0].model_copy(update={'id': 'old-question-guide', 'output': 'interview_guide',
                                         'completed': True, 'title': '첫 고객 미팅 질문지'})
    plan.nodes = [old]
    updated = update_plan(plan, {})
    assert any(n.id == old.id and n.completed for n in updated.nodes)
    findings = next(n for n in updated.nodes if n.active)
    assert findings.output == 'customer_findings' and not findings.completed
    assert '실제 고객' in findings.completion


def test_launch_result_is_not_forced_into_a_landing_page():
    task = task_for(StartupPlan(idea='동아리 굿즈', customer='동아리 학생'), 'launch')
    assert '안내자료' in task.title and '소개 페이지' not in task.completion
