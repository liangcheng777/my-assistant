# -*- coding: utf-8 -*-
"""本地 JSON 存储：questions.json（错题）与同目录的 wrong.md（错误日志由 ai 模块写）。"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from .models import (
    ERROR_TYPES,
    MAX_KNOWLEDGE,
    SUBJECTS,
    ValidationError,
    normalize,
)


class StoreError(Exception):
    """存储文件损坏或格式不合法。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Store:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "questions.json"
        self.wrong_path = self.data_dir / "wrong.md"
        self._items = None

    # ---------- 读 ----------
    def load(self) -> list:
        if not self.path.exists():
            self._items = []
            return []
        raw = self.path.read_text(encoding="utf-8")
        if not raw.strip():
            self._items = []
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StoreError(f"questions.json 损坏（不是合法 JSON）：{exc}") from None
        if not isinstance(data, list):
            raise StoreError("questions.json 格式错误：顶层应为题目列表")
        self._items = data
        return data

    def _ensure(self) -> list:
        if self._items is None:
            self.load()
        return self._items

    def all(self) -> list:
        return [dict(r) for r in self._ensure()]

    def get(self, qid):
        rec = self._find(qid)
        return dict(rec) if rec is not None else None

    def _find(self, qid):
        for rec in self._ensure():
            if isinstance(rec, dict) and rec.get("id") == qid:
                return rec
        return None

    # ---------- 写 ----------
    def _save(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name("questions.json.tmp")
        try:
            tmp.write_text(
                json.dumps(self._items, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        except Exception:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            raise

    def add(self, q: dict):
        """新增题目；题干归一化后重复则不新增，只把错误次数 +1 并重置已掌握。"""
        self._ensure()
        key = normalize(q["text"])
        for rec in self._items:
            if normalize(rec.get("text", "")) == key:
                rec["wrong_count"] = int(rec.get("wrong_count", 1)) + 1
                rec["mastered"] = False
                rec["updated_at"] = _now()
                self._save()
                return dict(rec), False
        rec = dict(q)
        rec["id"] = q.get("id") or rec.get("id")
        self._items.append(rec)
        self._save()
        return dict(rec), True

    def update_classification(self, qid, subject=None, knowledge=None, error_type=None, manual=False):
        """更新归类字段；非法枚举抛 ValidationError；未知 id 返回 None。

        manual=True 表示用户在界面上手动修改，之后 AI 不再覆盖。
        """
        if subject is not None:
            if subject not in SUBJECTS:
                raise ValidationError(f"科目不合法，可选：{'、'.join(SUBJECTS)}")
        if error_type is not None:
            if error_type not in ERROR_TYPES:
                raise ValidationError(f"错因类型不合法，可选：{'、'.join(ERROR_TYPES)}")
        if knowledge is not None:
            if not isinstance(knowledge, str):
                raise ValidationError("知识点必须是文本")
            knowledge = knowledge.strip()
            if len(knowledge) > MAX_KNOWLEDGE:
                raise ValidationError(f"知识点不能超过 {MAX_KNOWLEDGE} 字")
        rec = self._find(qid)
        if rec is None:
            return None
        if subject is not None:
            rec["subject"] = subject
        if knowledge is not None:
            rec["knowledge"] = knowledge
        if error_type is not None:
            rec["error_type"] = error_type
        if manual:
            rec["manual_classified"] = True
        rec["updated_at"] = _now()
        self._save()
        return dict(rec)

    def mark_mastered(self, qid, mastered=True):
        rec = self._find(qid)
        if rec is None:
            return None
        rec["mastered"] = bool(mastered)
        rec["updated_at"] = _now()
        self._save()
        return dict(rec)

    def set_analysis(self, qid, analysis):
        rec = self._find(qid)
        if rec is None:
            return None
        rec["analysis"] = analysis
        rec["updated_at"] = _now()
        self._save()
        return dict(rec)

    def set_variants(self, qid, variants):
        rec = self._find(qid)
        if rec is None:
            return None
        rec["variants"] = list(variants)
        rec["updated_at"] = _now()
        self._save()
        return dict(rec)

    # ---------- 查询 ----------
    def filter(self, subject=None, error_type=None, keyword=None, mastered=None) -> list:
        kw = (keyword or "").strip().lower()
        out = []
        for rec in self._ensure():
            if subject and rec.get("subject") != subject:
                continue
            if error_type and rec.get("error_type") != error_type:
                continue
            if mastered is not None and bool(rec.get("mastered")) != bool(mastered):
                continue
            if kw:
                blob = " ".join(
                    str(rec.get(k) or "")
                    for k in ("text", "answer", "source", "subject", "knowledge", "error_type")
                ).lower()
                if kw not in blob:
                    continue
            out.append(dict(rec))
        return out
