import sqlite3
import pytest
from app.career.role_index import RoleIndex


class Encoder:
    def __init__(self):
        self.vectors = {}
    def stored(self, ids):
        return {i: v for i, v in self.vectors.items() if i in ids}
    def embed(self, texts):
        return [[1., 0.] for _ in texts]
    def save(self, pairs):
        self.vectors.update(pairs)
    def scores(self, ids, query):
        return {i: 1. for i in ids}


def chunk(quote):
    return dict(roleId='r1', roleTitle='개발', conditionType='required', quote=quote, cellId='c1')


def test_resume_change_and_publication_are_isolated(tmp_path):
    encoder = Encoder()
    index = RoleIndex(tmp_path / 'v2.db', encoder)
    assert index.build('p', [chunk('Python 필수')])['embedded'] == 1
    assert index.build('p', [chunk('Python 필수')])['embedded'] == 0
    index.build('p', [chunk('SQL 우대')])
    assert [r['quote'] for r in index.search('query')] == ['SQL 우대']
    def fail(texts):
        raise RuntimeError('encoder failure')
    encoder.embed = fail
    with pytest.raises(RuntimeError):
        index.build('p', [chunk('new')])
    assert index.search('query')[0]['quote'] == 'SQL 우대'


def test_refuses_existing_career_or_vector_database(tmp_path):
    path = tmp_path / 'career.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE postings(id TEXT)')
        db.execute("INSERT INTO postings VALUES('keep')")
    with pytest.raises(ValueError):
        RoleIndex(path, Encoder())
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT id FROM postings').fetchall() == [('keep',)]


def test_invalid_vectors_do_not_replace_last_published_documents(tmp_path):
    from app.career.embeddings import EmbeddingUnavailable
    encoder = Encoder()
    index = RoleIndex(tmp_path / 'v2.db', encoder)
    index.build('p', [chunk('last good condition')])
    encoder.embed = lambda texts: [[float('nan')]]
    with pytest.raises(EmbeddingUnavailable):
        index.build('p', [chunk('new invalid condition')])
    assert index.search('query')[0]['quote'] == 'last good condition'


def test_resuming_rebuilds_cached_vectors_with_wrong_dimensions(tmp_path):
    encoder = Encoder()
    encoder.dimensions = 2
    index = RoleIndex(tmp_path / 'v2.db', encoder)
    index.build('p', [chunk('condition')])
    identity = next(iter(encoder.vectors))
    encoder.vectors[identity] = [1.]
    assert index.build('p', [chunk('condition')])['embedded'] == 1
    assert encoder.vectors[identity] == [1., 0.]
