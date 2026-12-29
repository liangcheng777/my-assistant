# -*- coding: utf-8 -*-
"""数据模型与输入校验：枚举、长度上限、id 生成。"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime

SUBJECTS = ("数学", "英语", "物理", "化学", "计算机", "语文", "其他")
ERROR_TYPES = ("马虎出错型", "概念不牢型", "方法生疏型", "偏难怪题型")

MAX_TEXT = 2000
MAX_ANSWER = 1000
MAX_SOURCE = 100
MAX_KNOWLEDGE = 50


class ValidationError(ValueError):
    """用户输入或参数不合法。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize(text: str) -> str:
    """空白归一化：用于重复判定与 id 计算（不用于改写用户原文）。"""
    return re.sub(r"\s+", " ", text or "").strip()


def make_id(text: str) -> str:
    """按归一化后的题干生成稳定的 8 位十六进制 id。"""
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()[:8]


def validate_text(text) -> str:
    if not isinstance(text, str):
        raise ValidationError("题干必须是文本")
    t = text.strip()
    if not t:
        raise ValidationError("题干不能为空")
    if len(t) > MAX_TEXT:
        raise ValidationError(f"题干不能超过 {MAX_TEXT} 字")
    return t


def _clean_optional(value, name: str, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError(f"{name}必须是文本")
    v = value.strip()
    if len(v) > limit:
        raise ValidationError(f"{name}不能超过 {limit} 字")
    return v


def validate_add_fields(text, answer=None, source=None, knowledge=None) -> dict:
    """校验新增错题时的各字段。返回清洗后的 dict。"""
    return {
        "text": validate_text(text),
        "answer": _clean_optional(answer, "答案", MAX_ANSWER),
        "source": _clean_optional(source, "来源", MAX_SOURCE),
        "knowledge": _clean_optional(knowledge, "知识点", MAX_KNOWLEDGE),
    }


def validate_subject(value):
    if value is None:
        return None
    if not isinstance(value, str) or value.strip() not in SUBJECTS:
        raise ValidationError(f"科目不合法，可选：{'、'.join(SUBJECTS)}")
    return value.strip()


def validate_error_type(value):
    if value is None:
        return None
    if not isinstance(value, str) or value.strip() not in ERROR_TYPES:
        raise ValidationError(f"错因类型不合法，可选：{'、'.join(ERROR_TYPES)}")
    return value.strip()


def new_question(text, answer="", source="", knowledge=None) -> dict:
    """构造一条新错题记录（未持久化）。"""
    f = validate_add_fields(text, answer=answer, source=source, knowledge=knowledge or "")
    now = _now()
    return {
        "id": make_id(f["text"]),
        "text": f["text"],
        "answer": f["answer"],
        "source": f["source"],
        "subject": None,
        "knowledge": f["knowledge"],
        "error_type": None,
        "manual_classified": False,
        "wrong_count": 1,
        "mastered": False,
        "analysis": None,
        "variants": [],
        "created_at": now,
        "updated_at": now,
    }
