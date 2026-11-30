from app.career.qwen_embeddings import QwenEmbeddings


def test_cache_persists_and_ignores_old_section_ids(tmp_path):
    path = tmp_path / "qwen.db"
    model = QwenEmbeddings(path)
    model.save([("old", [1., 0.]), ("current", [0., 1.])])
    assert QwenEmbeddings(path).stored({"current", "missing"}) == {"current": [0., 1.]}


def test_cache_resume_updates_in_single_model_namespace(tmp_path):
    model = QwenEmbeddings(tmp_path / "qwen.db")
    model.save([("a", [1., 0.])])
    model.save([("b", [0., 1.])])
    assert set(model.stored({"a", "b"})) == {"a", "b"}


def test_matrix_cache_refreshes_after_external_write_and_filters_domain(tmp_path):
    model = QwenEmbeddings(tmp_path / "qwen.db")
    model.query = lambda _: [1., 0.]
    model.save([("a", [1., 0.]), ("other", [1., 0.])])
    assert model.scores({"a"}, "q") == {"a": 1.}
    snapshot = model.matrix_snapshot
    assert model.scores({"a"}, "q") == {"a": 1.}
    assert model.matrix_snapshot is snapshot
    QwenEmbeddings(model.cache).save([("b", [1., 0.])])
    assert model.scores({"b"}, "q") == {"b": 1.}
    assert model.matrix_snapshot is not snapshot
