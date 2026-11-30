from bs4 import BeautifulSoup
from app.collect_jobkorea import collect_detail, detail_data
from app.import_jobkorea import build_posting
from app.career.robots_policy import assert_allowed, RobotsDenied
import pytest

URL = 'https://www.jobkorea.co.kr/Recruit/GI_Read/50370159'
FRAME = 'https://www.jobkorea.co.kr/Recruit/GI_Read_Comt/50370159'
TABLE = '<table><tr><th>직무</th><th>지원자격</th></tr><tr><td>개발</td><td>Python 경험</td></tr></table>'


def test_collector_to_importer_retains_frame_provenance_and_unique_role_ids():
    class Client:
        def request(self, method, url):
            html = f'<div id="details-section">{TABLE}</div><iframe src="{FRAME}"></iframe>' if url == URL else TABLE
            return BeautifulSoup(html, 'html.parser')
    detail = collect_detail(Client(), {'original_url': URL})
    assert [s['url'] for s in detail['detail_sources']] == [URL, FRAME]
    assert all('<table>' in s['html'] and len(s['sha256']) == 64 for s in detail['detail_sources'])
    post = dict(title='신입', company='테스트', original_url=URL, career_label='신입',
        list_tags=[], list_text='~12/15', last_seen_at='2026-11-25T11:00:00+00:00', **detail)
    result = build_posting(post, {'jobs': [], 'skills': [], 'departments': []})
    chunks = result['roleExtraction']['chunks']
    assert len(chunks) == 2
    assert chunks[0]['roleId'] != chunks[1]['roleId']
    assert {c['sourceUrl'] for c in chunks} == {URL, FRAME}


def test_unrecognized_layout_clears_old_source_on_refresh():
    result = detail_data(BeautifulSoup('<p>unknown</p>', 'html.parser'), URL)
    assert result['detail_html'] == '' and result['detail_sources'] == []


def test_robots_denial_stops_before_page_fetch():
    class Session:
        headers = {'User-Agent': 'CUK-Career-Research/0.2'}
        def get(self, url, **kwargs):
            assert url.endswith('/robots.txt')
            return type('Response', (), dict(status_code=200, headers={'content-type': 'text/plain'},
                text='User-agent: *\nDisallow: /Recruit/'))()
    with pytest.raises(RobotsDenied):
        assert_allowed(Session(), URL)
