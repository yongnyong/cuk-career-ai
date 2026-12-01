from app.career.evaluate_search import metrics


def test_unjudged_is_not_an_automatic_negative():
    result=metrics(['a','unknown'],{'a':{'grade':2,'eligibility':'unknown'}})
    assert result['judged_coverage_at_5']==.5
    assert result['precision_at_5'] is None
    assert result['ndcg_at_5'] is None
    assert result['mrr_at_5'] is None


def test_complete_grades_and_eligibility_are_separate():
    result=metrics(['a','b'],{'a':{'grade':2,'eligibility':'ineligible'},'b':{'grade':0,'eligibility':'unknown'}})
    assert result['precision_at_5']==.2
    assert result['mrr_at_5']==1.
    assert result['ineligible_count']==1
    assert result['irrelevant_count']==1


def test_no_results_has_zero_precision():
    assert metrics([],{})['precision_at_5']==0


def test_precision_bounds_include_unknown_without_calling_it_wrong():
    result=metrics(['a','b','c'],{'a':{'grade':2},'b':{'grade':0}})
    assert result['precision_lower_at_5']==.2
    assert result['precision_upper_at_5']==.4
    assert result['precision_at_5'] is None


def test_review_dispositions_cover_every_pooled_candidate_once():
    import json
    from pathlib import Path
    root=Path(__file__).parent/'fixtures'
    cases=json.loads((root/'retrieval_cases.json').read_text(encoding='utf-8'))
    audit=json.loads((root/'retrieval_audit.json').read_text(encoding='utf-8'))
    labels=json.loads((root/'retrieval_judgments.json').read_text(encoding='utf-8'))
    keys={(x['case'],x['posting_id']) for x in audit}
    assert len(keys)==len(audit)==524
    assert len(cases)==30
    for group in ('ai','psych','startup'):
        assert sum(c['group']==group and c['split']=='dev' for c in cases)==6
        assert sum(c['group']==group and c['split']=='validation' for c in cases)==4
    graded={(a['case'],a['posting_id']) for a in audit if a['status']=='graded'}
    assert graded=={(j['case'],j['posting_id']) for j in labels}
    assert all(j['supporting_passages'] and j['source_url'].startswith('http') for j in labels)
