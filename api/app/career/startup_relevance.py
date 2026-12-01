"""Conservative item-to-program gate after retrieval, not an eligibility verdict."""
import re

# Delivery channels and boilerplate do not identify an applicant's industry.
GENERIC = {"온라인", "오프라인", "서비스", "제공", "플랫폼", "커뮤니티", "웹사이트",
           "아이템", "아이디어", "사업", "스타트업", "대학생", "학생", "및", "통한",
           "만드는", "기획중이야", "만들고", "있어", "앱", "웹", "상담", "지원사업"}
ALIASES = (
    {"법률", "리걸테크", "legaltech"},
    {"ai", "인공지능", "머신러닝", "딥러닝"},
    {"식품", "푸드", "food", "푸드테크"},
)
# Specialized program titles are constraints, even when their body also says AI.
SECTORS = (
    (r"바이오|의료|헬스케어", r"바이오|의료|건강|헬스|의약"),
    (r"뷰티|beauty|화장품", r"뷰티|beauty|화장품|미용"),
    (r"가죽|패션|의류", r"가죽|패션|의류|의상|옷"),
    (r"숏폼|영상제작|영상 제작", r"숏폼|영상|콘텐츠|미디어|광고"),
    (r"반도체", r"반도체|칩|소자"),
    (r"제조창업|제조 창업", r"제조|하드웨어|기기|장치|센서|로봇|제품 생산"),
    (r"robotics|로봇", r"robot|로봇|자율주행|자동화 장치"),
)


def relevant_sections(sections, query, focus=""):
    from .opportunity_search import tokens

    terms = {t for t in tokens(query) if len(t) >= 2 and t not in GENERIC}
    for group in ALIASES:
        if terms & group:
            terms |= group
    if not terms:
        return set()

    def matches(text):
        text = text.lower()
        return {term for term in terms if re.search(r"(?<![a-z])" + re.escape(term), text)}

    selected = set()
    for section in sections:
        title = section.title
        text = section.quote
        if any(re.search(title_pattern, title, re.I) and not re.search(item_pattern, query, re.I)
               for title_pattern, item_pattern in SECTORS):
            continue
        # A startup offering legal services is not necessarily seeking legal aid.
        # Keep such programs only for an explicit support request.
        if (terms & ALIASES[0] and re.search(r"제공|개발|플랫폼|커뮤니티|서비스|기획", query)
                and re.search(r"법률\s*지원|법률\s*자문", title)
                and not re.search(r"법률.*(?:지원|자문|도움)|법률지원", focus)):
            continue
        target_lines = [line for line in text.splitlines()
                        if re.search(r"대상|자격|분야|업종|산업|기업.*모집|창업자.*모집", line)]
        if matches(title) or any(matches(line) for line in target_lines) or len(matches(text)) >= 2:
            selected.add(section.id)
    return selected
