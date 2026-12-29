# -*- coding: utf-8 -*-
"""验收测试：F1–F7 主路径（模型用假客户端替代，不联网）。"""
from __future__ import annotations

import json
import re

import pytest

from cuotiben.ai import classify_question, generate_variants
from cuotiben.models import ERROR_TYPES, SUBJECTS, new_question
from cuotiben.storage import Store


class FakeClient:
    def __init__(self, reply):
        self.available = True
        self.reply = reply
        self.calls = []

    def chat(self, messages):
        self.calls.append(messages)
        return self.reply


CLASSIFY = json.dumps({"subject": "微积分", "knowledge": "一元二次方程", "error_type": "概念不牢型"},
                      ensure_ascii=False)
VARIANTS = json.dumps([
    {"stem": "解方程 x^2-5x+6=0", "answer": "x=2 或 x=3", "analysis": "十字相乘"},
    {"stem": "解方程 x^2-7x+12=0", "answer": "x=3 或 x=4", "analysis": "十字相乘"},
], ensure_ascii=False)


def test_f1_add_and_persist(tmp_path):
    store = Store(tmp_path)
    q = new_question("求解方程 x^2-3x+2=0 的根", answer="x=1 或 x=2", source="高数作业2")
    rec, created = store.add(q)
    assert created and re.fullmatch(r"[0-9a-f]{8}", rec["id"])
    again = Store(tmp_path).get(rec["id"])
    assert again["text"].startswith("求解方程 x^2-3x+2=0")
    assert (tmp_path / "questions.json").exists()


def test_f2_classify_and_reload(tmp_path):
    store = Store(tmp_path)
    q, _ = store.add(new_question("求解方程 x^2-3x+2=0 的根"))
    rec = classify_question(store, q, client=FakeClient(CLASSIFY))
    assert rec["subject"] in SUBJECTS and rec["error_type"] in ERROR_TYPES
    reloaded = Store(tmp_path).get(q["id"])
    assert reloaded["knowledge"] == "一元二次方程"
    assert reloaded["error_type"] == "概念不牢型"


def test_f2_manual_override_persists(tmp_path):
    store = Store(tmp_path)
    q, _ = store.add(new_question("求导数 y=x^2"))
    classify_question(store, q, client=FakeClient('{"subject":"微积分","knowledge":"导数","error_type":"方法生疏型"}'))
    store.update_classification(q["id"], subject="微积分", knowledge="导数", error_type="马虎出错型")
    assert Store(tmp_path).get(q["id"])["error_type"] == "马虎出错型"


def test_f4_variants_saved_and_reloaded(tmp_path):
    store = Store(tmp_path)
    q, _ = store.add(new_question("求解方程 x^2-3x+2=0 的根"))
    rec = generate_variants(store, q, 2, client=FakeClient(VARIANTS))
    assert len(rec["variants"]) == 2
    assert all({"stem", "answer", "analysis"} <= set(v) for v in rec["variants"])
    assert len(Store(tmp_path).get(q["id"])["variants"]) == 2


def test_f6_filter_by_subject_error_type_keyword(tmp_path):
    store = Store(tmp_path)
    q1, _ = store.add(new_question("求解方程 x^2-3x+2=0 的根"))
    q2, _ = store.add(new_question("翻译句子 I like apples 为中文"))
    q3, _ = store.add(new_question("求极限 lim(x->0) sin x / x"))
    store.update_classification(q1["id"], subject="微积分", knowledge="方程", error_type="方法生疏型")
    store.update_classification(q2["id"], subject="英语", knowledge="翻译", error_type="概念不牢型")
    store.update_classification(q3["id"], subject="微积分", knowledge="极限", error_type="概念不牢型")
    assert [x["id"] for x in store.filter(subject="微积分")] == [q1["id"], q3["id"]]
    assert [x["id"] for x in store.filter(error_type="概念不牢型")] == [q2["id"], q3["id"]]
    assert [x["id"] for x in store.filter(keyword="极限")] == [q3["id"]]
    assert [x["id"] for x in store.filter(subject="微积分", error_type="概念不牢型")] == [q3["id"]]


def test_f6_mark_mastered(tmp_path):
    store = Store(tmp_path)
    q, _ = store.add(new_question("求极限 lim(x->0) sin x / x"))
    store.mark_mastered(q["id"])
    assert Store(tmp_path).get(q["id"])["mastered"] is True


def test_f5_f7_errors_go_to_local_wrong_md_only(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIPU_API_KEY", "sk-demo-secret")
    store = Store(tmp_path)
    q, _ = store.add(new_question("求解方程 x^2-3x+2=0 的根"))
    bad = FakeClient('{"subject": "微积分", "knowledge": "方程", "error_type": "粗心"}')
    from cuotiben.ai import AIError

    with pytest.raises(AIError):
        classify_question(store, q, client=bad)
    wrong = (tmp_path / "wrong.md").read_text(encoding="utf-8")
    assert "归类" in wrong and "错因" in wrong
    for f in tmp_path.iterdir():
        assert "sk-demo-secret" not in f.read_text(encoding="utf-8", errors="ignore")
    assert all(f.name in {"questions.json", "wrong.md"} for f in tmp_path.iterdir())
