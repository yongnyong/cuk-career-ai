"""Offline pooled retrieval evaluation; unknown judgments never become negatives."""
import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path


def metrics(ids, judgments, k=5):
    top = ids[:k]
    known = [judgments.get(pid) for pid in top]
    complete = all(j is not None for j in known)
    grades = [j['grade'] if j else None for j in known]
    relevant_ranks = [i+1 for i,g in enumerate(grades) if g is not None and g > 0]
    ideal = sorted([j['grade'] for j in judgments.values()], reverse=True)[:k]
    dcg = lambda gs: sum((2**g-1)/math.log2(i+2) for i,g in enumerate(gs))
    idcg = dcg(ideal)
    return dict(judged_coverage_at_5=sum(j is not None for j in known)/len(top) if top else 1.,
        precision_lower_at_5=sum(g is not None and g > 0 for g in grades)/k,
        precision_upper_at_5=(sum(g is not None and g > 0 for g in grades)+sum(g is None for g in grades))/k,
        direct_precision_at_5=sum(g == 2 for g in grades)/k if complete else None,
        precision_at_5=sum(g > 0 for g in grades)/k if complete else None,
        ndcg_at_5=dcg(grades)/idcg if complete and idcg else (0. if complete else None),
        mrr_at_5=(1/min(relevant_ranks) if relevant_ranks else 0.) if complete else None,
        irrelevant_count=sum(g == 0 for g in grades),
        ineligible_count=sum(j is not None and j.get('eligibility') == 'ineligible' for j in known),
        unjudged_count=sum(j is None for j in known))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--rescore', action='store_true', help='Rejudge existing rankings only; verify snapshot unchanged')
    parser.add_argument('--split',choices=['all','dev','validation'],default='all')
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--isolated-index', action='store_true')
    args=parser.parse_args()
    api=Path(__file__).resolve().parents[2]
    report_dir = args.output_dir or api
    report_dir.mkdir(parents=True, exist_ok=True)
    os.environ['CAREER_DATABASE_URL']='sqlite:///'+(api/'career.db').as_posix()
    os.environ.setdefault('HF_HOME',str(api/'.model-cache'))
    from ..career_db import CareerSessionLocal, Posting
    from ..assistant.service_data import ServiceCareerData
    from .opportunity_search import OpportunitySearch
    from .qwen_embeddings import QwenEmbeddings
    fixtures=api/'tests/fixtures'
    cases=json.loads((fixtures/'retrieval_cases.json').read_text(encoding='utf-8'))
    path=fixtures/'retrieval_judgments.json'
    labels=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
    data=ServiceCareerData(CareerSessionLocal,Posting,lambda _:None)
    model=QwenEmbeddings()
    index_engine = None
    index_session = CareerSessionLocal
    if args.isolated_index:
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from ..career_db import CareerBase
        index_engine = create_engine('sqlite://')
        CareerBase.metadata.create_all(index_engine)
        index_session = sessionmaker(index_engine)
    search=OpportunitySearch(index_session,data.public_postings,model)
    sections,postings=search.refresh()
    by_case={}
    warnings=[]
    section_map={(s.posting_id,s.section_id,s.version):s for s in sections}
    seen_labels = set()
    for label in labels:
        identity = (label['case'], label['posting_id'])
        if identity in seen_labels or type(label['grade']) is not int or label['grade'] not in {0, 1, 2}:
            raise ValueError('Invalid or duplicate judgment')
        seen_labels.add(identity)
        pid=label['posting_id']
        s=section_map.get((pid,label['section_id'],label['version']))
        if s is None or label['quote'] not in s.quote or s.source_url != label['source_url']:
            warnings.append(dict(case=label['case'],posting_id=pid,reason='missing_or_changed_evidence'))
            continue
        by_case.setdefault(label['case'],{})[pid]=label
    results=[]
    pool={}
    previous = None
    if args.rescore:
        previous=json.loads((report_dir/'retrieval-evaluation.json').read_text(encoding='utf-8'))
        if previous['config']['snapshot'] != search.fingerprint:
            raise SystemExit('Source snapshot changed; rerun retrieval')
        previous_pool=json.loads((report_dir/'retrieval-pool.json').read_text(encoding='utf-8'))
        if any(p['query'] != next(c['query'] for c in cases if c['id']==p['case']) for p in previous_pool):
            raise SystemExit('Queries changed; rerun retrieval')
        pool={(p['case'],p['posting_id']):p for p in previous_pool}

    for case in cases:
        if args.split != 'all' and case['split'] != args.split:
            continue
        for mode in ('keyword','semantic','hybrid'):
            started=time.monotonic()
            if previous:
                prior=next(r for r in previous['results'] if r['case']==case['id'] and r['mode']==mode)
                result={'hits':[dict(postingId=pid,evidence=[]) for pid in prior['hits']]}
            else:
                result=search.search(case['query'],case['kind'],limit=10,retrieval=mode)
            ids=[h['postingId'] for h in result['hits']]
            results.append(dict(case=case['id'],split=case['split'],group=case['group'],mode=mode,
                seconds=prior['seconds'] if previous else round(time.monotonic()-started,3),metrics=metrics(ids,by_case.get(case['id'],{})),hits=ids))
            for hit in result['hits']:
                pid=hit['postingId']
                key=(case['id'],pid)
                if key not in pool:
                    row=postings[pid]
                    pool[key]=dict(case=case['id'],posting_id=pid,title=row['title'],query=case['query'],
                        versions=row['versions'],is_virtual=row.get('isVirtual',False),
                        synthetic_suspected=pid.startswith('hist-supp-') or '가상' in row['title'],
                        evidence=[],methods=[])
                item=pool[key]
                if mode not in item['methods']: item['methods'].append(mode)
                for e in hit['evidence']:
                    if e not in item['evidence']:
                        item['evidence'].append(e)
        print(json.dumps(dict(event='case_complete',case=case['id'])),flush=True)
    for item in pool.values():
        item['judgment']=by_case.get(item['case'],{}).get(item['posting_id'])
    digest=lambda x:hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    summary={}
    for split in ('all','dev','validation','ai','psych','startup'):
        for mode in ('keyword','semantic','hybrid'):
            rows=[r for r in results if (split=='all' or r['split']==split or r['group']==split) and r['mode']==mode]
            if not rows: continue
            summary[split+':'+mode]={key:dict(mean=sum(vals)/len(vals) if vals else None,n=len(vals))
                for key in ('judged_coverage_at_5','precision_at_5','direct_precision_at_5','precision_lower_at_5',
                            'precision_upper_at_5','ndcg_at_5','mrr_at_5')
                for vals in [[r['metrics'][key] for r in rows if r['metrics'][key] is not None]]}
    audit_path=fixtures/'retrieval_audit.json'
    audit=json.loads(audit_path.read_text(encoding='utf-8')) if audit_path.exists() else []
    output=dict(note='Stored-excerpt support benchmark, not full posting relevance or live authenticity. Null scores require source repair/review. Precision bounds cover unjudged hits, not statistical confidence. No corpus recall claim. Timing is sequential and cache affected.',
        audit_counts={status:sum(a['status']==status for a in audit) for status in ('graded','unjudgeable','excluded')},
        config=dict(model=model.model,dimensions=model.dimensions,cutoff=model.min_similarity,rrf_k=60,
            snapshot=search.fingerprint,cases_hash=digest(cases),judgments_hash=digest(labels),as_of='2026-11-30',
            embedded=len(model.stored({s.id for s in sections})),sections=len(sections)),warnings=warnings,summary=summary,results=results)
    suffix='' if args.split=='all' else '-'+args.split
    (report_dir/('retrieval-evaluation'+suffix+'.json')).write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    (report_dir/('retrieval-pool'+suffix+'.json')).write_text(json.dumps(list(pool.values()),ensure_ascii=False,indent=2),encoding='utf-8')
    if index_engine is not None:
        index_engine.dispose()
    print(json.dumps(dict(event='complete',pool=len(pool),judgments=len(labels),warnings=len(warnings))),flush=True)


if __name__=='__main__':
    main()
