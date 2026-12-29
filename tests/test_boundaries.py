# -*- coding: utf-8 -*-
"""边界用例：输入校验、重复录入、损坏文件、枚举限制、密钥不泄露。"""
from __future__ import annotations

import json
import os

import pytest

from cuotiben.ai import AIError, classify_question
from cuotiben.llm import (
    LLMError,
    ZhipuClient,
    extract_json,
    mask_key,
    set_runtime_key,
    validate_analysis,
    validate_variants,
)
from cuotiben.models import ValidationError, make_id, normalize, validate_add_fields, validate_text
from cuotiben.storage import Store, StoreError


class FakeClient:
    def __init__(self, reply=None, exc=None, available=True):
        self.available = available
        self.reply = reply
        self.exc = exc
        self.calls = []

    def chat(self, messages):
        self.calls.append(messages)
        if self.exc is not None:
            raise self.exc
        return self.reply


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path)


def test_empty_text_rejected():
    for bad in ("", "   ", "\n\t"):
        with pytest.raises(ValidationError):
            validate_text(bad)


def test_text_length_limit():
    assert len(validate_text("题" * 2000)) == 2000
    with pytest.raises(ValidationError):
        validate_text("题" * 2001)


def test_answer_and_source_limits():
    with pytest.raises(ValidationError):
        validate_add_fields("题干", answer="答" * 1001)
    with pytest.raises(ValidationError):
        validate_add_fields("题干", source="源" * 101)
    with pytest.raises(ValidationError):
        validate_add_fields("题干", knowledge="知" * 51)


def test_invalid_enum_rejected_on_update(store):
    q, _ = store.add(make_question("函数 f(x)=x^2 的导数"))
    with pytest.raises(ValidationError):
        store.update_classification(q["id"], error_type="粗心")
    with pytest.raises(ValidationError):
        store.update_classification(q["id"], subject="生物")
    assert store.get(q["id"])["error_type"] is None


def test_duplicate_increments_wrong_count_and_resets_mastered(store):
    q, created = store.add(make_question("求解方程 x^2-3x+2=0 的根"))
    assert created is True
    store.mark_mastered(q["id"])
    rec, created2 = store.add(make_question("  求解方程   x^2-3x+2=0 的根 "))
    assert created2 is False
    assert rec["wrong_count"] == 2
    assert rec["mastered"] is False
    assert len(store.all()) == 1


def test_unknown_id_returns_none(store):
    assert store.get("deadbeef") is None
    assert store.mark_mastered("deadbeef") is None
    assert store.update_classification("deadbeef", subject="微积分") is None


def test_corrupt_store_keeps_file_untouched(tmp_path):
    p = tmp_path / "questions.json"
    p.write_text("这不是 JSON{", encoding="utf-8")
    with pytest.raises(StoreError):
        Store(tmp_path).load()
    assert p.read_text(encoding="utf-8") == "这不是 JSON{"


def test_missing_store_is_empty(tmp_path):
    assert Store(tmp_path).all() == []


def test_variants_n_out_of_range_does_not_call_model(store):
    q, _ = store.add(make_question("求极限 lim(x->0) sin x / x"))
    fake = FakeClient(reply="[]")
    for n in (0, 6, -1):
        with pytest.raises(ValidationError):
            from cuotiben.ai import generate_variants

            generate_variants(store, q, n, client=fake)
    assert fake.calls == []


def test_extract_json_invalid_raises():
    with pytest.raises(LLMError):
        extract_json("模型说了一些话，没有 JSON")


def test_validate_analysis_missing_steps_rejected():
    with pytest.raises(LLMError):
        validate_analysis({"approach": "思路", "steps": [], "answer": "1", "pitfalls": ["易错"]})


def test_validate_variants_rejects_empty_and_bad_items():
    with pytest.raises(LLMError):
        validate_variants([], 2)
    with pytest.raises(LLMError):
        validate_variants([{"stem": "题", "answer": "答"}], 2)


def test_key_never_leaks_into_wrong_md_or_error(store, monkeypatch, tmp_path):
    monkeypatch.setenv("ZHIPU_API_KEY", "sk-super-secret-123456")
    q, _ = store.add(make_question("求定积分 ∫0^1 x dx"))
    fake = FakeClient(exc=RuntimeError("401 unauthorized: sk-super-secret-123456"))
    with pytest.raises(AIError) as ei:
        classify_question(store, q, client=fake)
    assert "sk-super-secret-123456" not in str(ei.value)
    wrong = (store.data_dir / "wrong.md").read_text(encoding="utf-8")
    assert "sk-super-secret-123456" not in wrong
    assert "归类" in wrong


def test_make_id_is_stable_and_8_hex():
    a = make_id("求解方程 x^2-3x+2=0 的根")
    b = make_id(normalize("  求解方程  x^2-3x+2=0 的根  "))
    assert a == b and len(a) == 8
    int(a, 16)


def make_question(text):
    from cuotiben.models import new_question

    return new_question(text)


def test_runtime_key_rejects_empty_and_short():
    with pytest.raises(LLMError):
        set_runtime_key("")
    with pytest.raises(LLMError):
        set_runtime_key("   ")
    with pytest.raises(LLMError):
        set_runtime_key("abc123")
    with pytest.raises(LLMError):
        set_runtime_key(None)


def test_runtime_key_sets_env_without_persisting(monkeypatch, tmp_path):
    monkeypatch.delenv("ZHIPU_API_KEY", raising=False)
    before = set(tmp_path.rglob("*"))
    masked = set_runtime_key("sk-test-abcd1234efgh")
    assert client_available() is True
    assert masked == mask_key("sk-test-abcd1234efgh")
    assert "sk-test-abcd1234efgh" not in masked
    assert len(masked) < len("sk-test-abcd1234efgh")
    assert set(tmp_path.rglob("*")) == before  # 不落盘


def test_runtime_key_can_be_replaced(monkeypatch):
    monkeypatch.delenv("ZHIPU_API_KEY", raising=False)
    set_runtime_key("sk-first-12345678")
    set_runtime_key("  sk-second-87654321  ")
    assert os.environ["ZHIPU_API_KEY"] == "sk-second-87654321"
    assert client_available() is True


def client_available():
    return ZhipuClient().available
