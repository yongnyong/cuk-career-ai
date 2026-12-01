"""Compare fusion settings on fixed pooled labels; no model generation or embedding writes."""
import hashlib
import itertools
import json
import os
from pathlib import Path

from .evaluate_search import metrics
from .retrieval_ranking import FusionConfig, fuse


def main():
    api=Path(__file__).resolve().parents[2]
    os.environ['CAREER_DATABASE_URL']='sqlite:///'+(api/'career.db').as_posix()
    from ..career_db import CareerSessionLocal, Posting
    from ..assistant.service_data import ServiceCareerData
    from .opportunity_search import OpportunitySearch, keyword_scores, posting_ranks
    from .qwen_embeddings import QwenEmbeddings
    cases=json.loads((api/'tests/fixtures/retrieval_cases.json').read_text(encoding='utf-8'))
    labels=json.loads((api/'tests/fixtures/retrieval_judgments.json').read_text(encoding='utf-8'))
    data=ServiceCareerData(CareerSessionLocal,Posting,lambda _:None)
    model=QwenEmbeddings()
    search=OpportunitySearch(CareerSessionLocal,data.public_postings,model)
    sections,_=search.refresh()
    path=api/'retrieval-ranking-inputs.json'
    signature=hashlib.sha256(json.dumps([search.fingerprint,[(c['id'],c['query'],c['kind']) for c in cases]],sort_keys=True).encode()).hexdigest()
    if path.exists() and json.loads(path.read_text(encoding='utf-8'))['signature']==signature:
        inputs=json.loads(path.read_text(encoding='utf-8'))['inputs']
    else:
        inputs={}
        for case in cases:
            selected=[s for s in sections if s.kind==case['kind']]
            lexical=posting_ranks(selected,keyword_scores(selected,case['query']))
            scores=model.scores({s.id for s in selected},case['query'],cutoff=.35)
            semantic={str(cutoff):posting_ranks(selected,{i:v for i,v in scores.items() if v>=cutoff}) for cutoff in [.35,.4,.45]}
            inputs[case['id']]=dict(lexical=lexical,semantic=semantic)
            print(json.dumps(dict(event='scores',case=case['id'])),flush=True)
        path.write_text(json.dumps(dict(signature=signature,inputs=inputs)),encoding='utf-8')
    judgments={c['id']:{j['posting_id']:j for j in labels if j['case']==c['id']} for c in cases}
    def evaluate(config,split,semantic_only=False):
        rows=[]
        for c in cases:
            if c['split']!=split: continue
            item=inputs[c['id']]; semantic=item['semantic'][str(config.cutoff)]
            ids=semantic if semantic_only else fuse(item['lexical'],semantic,config)[0]
            rows.append(dict(case=c['id'],hits=ids[:5],metrics=metrics(ids,judgments[c['id']])))
        return dict(config=config.as_dict(),rows=rows,summary={k:sum(r['metrics'][k] for r in rows)/len(rows)
            for k in ['precision_lower_at_5','precision_upper_at_5','judged_coverage_at_5']})
    candidates=[FusionConfig(w,n,g,t) for w,n,g,t in itertools.product([1.,2.,3.],[30,60,100],[False,True],[.35,.4,.45])]
    experiments=[evaluate(c,'dev') for c in candidates]
    # Conservative lower bound is reported alongside unknown coverage; not proof of true accuracy.
    experiments.sort(key=lambda e:(-e['summary']['precision_lower_at_5'],-e['summary']['judged_coverage_at_5'],
                                   e['config']['semantic_weight'],e['config']['candidate_limit']))
    selected=FusionConfig(**experiments[0]['config'])
    output=dict(note='Development-set selection on incomplete, agent-judged excerpt labels; validation not used for selection. New hits remain unknown.',
        source_snapshot=search.fingerprint,selection_metric='dev precision lower bound; coverage tie break',
        dev=experiments,selected=selected.as_dict(),validation=evaluate(selected,'validation'),
        baseline_dev=evaluate(FusionConfig(),'dev'),baseline_validation=evaluate(FusionConfig(),'validation'),
        semantic_dev=evaluate(FusionConfig(),'dev',True),semantic_validation=evaluate(FusionConfig(),'validation',True))
    (api/'retrieval-ranking-experiment.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(selected=output['selected'],baseline=output['baseline_validation']['summary'],validation=output['validation']['summary'],semantic=output['semantic_validation']['summary'])),flush=True)


if __name__=='__main__': main()
