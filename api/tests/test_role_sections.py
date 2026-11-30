from app.career.role_sections import extract_role_tables, role_chunks


def test_two_roles_never_share_other_roles_conditions():
    html = """<table><tr><th>모집부문</th><th>자격요건</th><th>우대사항</th></tr>
    <tr><td>생산관리</td><td>신입 또는 경력</td><td>보세사 필수</td></tr>
    <tr><td>설비전기</td><td>전기설비 경력 3년 이상</td><td>전기기사 우대</td></tr></table>"""
    tables = extract_role_tables(html)
    chunks = role_chunks(tables)
    production = [c for c in chunks if c['roleTitle'] == '생산관리']
    assert len(production) == 2
    assert all('전기기사' not in c['quote'] for c in production)
    assert production[0]['quote'] == '신입 또는 경력'
    # Column assignment preserves the heading even if text says "필수".
    assert production[1]['conditionType'] == 'preferred'


def test_rowspan_retains_explicit_shared_cell_and_coordinates():
    html = """<table><tr><th>직무</th><th>지원자격</th></tr>
    <tr><td>개발</td><td rowspan='2'>졸업예정 또는 학사<br>단, 경력직 제외</td></tr>
    <tr><td>분석</td></tr></table>"""
    chunks = role_chunks(extract_role_tables(html))
    assert len(chunks) == 2
    assert chunks[0]['cellId'] == chunks[1]['cellId']
    assert all(c['shared'] and '단, 경력직 제외' in c['quote'] for c in chunks)


def test_colspan_ambiguous_headers_do_not_become_role_assignments():
    html = "<table><tr><th>직무</th><th colspan='2'>자격요건</th></tr><tr><td>A</td><td>x</td><td>y</td></tr></table>"
    tables = extract_role_tables(html)
    assert tables[0]['status'] == 'review'
    assert tables[0]['cells'][1]['colspan'] == 2
    assert role_chunks(tables) == []


def test_nested_tables_and_invalid_spans_are_review_only():
    for html in ["<table><tr><td rowspan='999999'>x</td></tr></table>",
                 "<table><tr><td><table><tr><td>x</td></tr></table></td></tr></table>"]:
        assert role_chunks(extract_role_tables(html)) == []


def test_unknown_layout_does_not_guess_roles_from_plain_words():
    table = extract_role_tables('<table><tr><td>생산관리 전기기사</td></tr></table>')[0]
    assert table['status'] == 'review' and table['roles'] == []


def test_repeated_role_and_condition_cell_do_not_duplicate_chunks():
    html = '''<table><tr><th>직무</th><th>자격요건</th></tr>
    <tr><td rowspan="2">개발</td><td rowspan="2">학사 또는 졸업예정자</td></tr><tr></tr></table>'''
    chunks = role_chunks(extract_role_tables(html))
    assert len(chunks) == 1
    assert chunks[0]['quote'][chunks[0]['spanStart']:chunks[0]['spanEnd']] == '학사 또는 졸업예정자'


def test_header_only_table_is_not_successfully_parsed():
    table = extract_role_tables('<table><tr><th>직무</th><th>지원자격</th></tr></table>')[0]
    assert table['status'] == 'review'


def test_actual_husteel_table_preserves_roles_and_mixed_condition_heading():
    from pathlib import Path
    html = (Path(__file__).parent / 'fixtures/husteel_role_table.html').read_text(encoding='utf-8')
    tables = extract_role_tables(html)
    assert tables[0]['status'] == 'structured'
    assert len(tables[0]['roles']) == 7
    chunks = role_chunks(tables)
    production = next(c for c in chunks if c['roleTitle'] == '생산관리' and c['conditionType'] == 'conditions')
    electric = next(c for c in chunks if c['roleTitle'] == '설비-전기' and c['conditionType'] == 'conditions')
    assert '보세사' in production['quote'] and '필수' in production['quote']
    assert '보세사' not in electric['quote']
    assert '3년 이상' in electric['quote']
    assert not any(c['conditionType'] in {'required', 'preferred'} for c in chunks)


def test_actual_single_role_panel_preserves_complete_mixed_context():
    from pathlib import Path
    html = (Path(__file__).parent / 'fixtures/ai_role_panel.html').read_text(encoding='utf-8')
    chunks = role_chunks(extract_role_tables(html))
    assert len(chunks) == 1
    assert chunks[0]['roleTitle'] == 'FTE'
    assert chunks[0]['conditionType'] == 'conditions'
    assert 'Agentic Coding' in chunks[0]['quote'] and '경력무관' in chunks[0]['quote']
