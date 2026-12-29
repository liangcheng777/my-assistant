# -*- coding: utf-8 -*-
"""模型客户端（智谱 OpenAI 兼容接口）、JSON 提取与模型输出校验。

约束：仅使用标准库；密钥只从环境变量 ZHIPU_API_KEY 读取，不落盘、不写日志。
"""
from __future__ import annotations

import json
import os
import re
import socket
import urllib.error
import urllib.request

DEFAULT_MODEL = "glm-5.3-flash"
DEFAULT_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
TIMEOUT = 60
TEMPERATURE = 0.3
MAX_TOKENS = 2048
REASONING_EFFORT = "low"


class LLMError(Exception):
    """模型调用失败或模型输出不合法。"""


def _strip_fences(text: str) -> str:
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S | re.I)
    return m.group(1).strip() if m else ""


def extract_json(text):
    """从模型回复中提取 JSON 对象或数组；失败抛 LLMError。"""
    if not isinstance(text, str) or not text.strip():
        raise LLMError("模型返回为空")
    raw = text.strip()
    candidates = []
    fenced = _strip_fences(raw)
    if fenced:
        candidates.append(fenced)
    candidates.append(raw)
    for c in candidates:
        try:
            return json.loads(c)
        except (ValueError, TypeError):
            pass
    # 兜底：截取第一个括号到最后一个对应括号之间的内容（仅接受对象或数组）
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        i, j = raw.find(open_ch), raw.rfind(close_ch)
        if i != -1 and j > i:
            try:
                return json.loads(raw[i : j + 1])
            except (ValueError, TypeError):
                continue
    raise LLMError("模型输出不是合法 JSON")


def validate_analysis(obj) -> dict:
    """校验解析结果，返回清洗后的 dict；缺字段或为空抛 LLMError。"""
    if not isinstance(obj, dict):
        raise LLMError("解析结果不是 JSON 对象")

    def require_text(key: str, label: str) -> str:
        v = obj.get(key)
        if not isinstance(v, str) or not v.strip():
            raise LLMError(f"解析结果缺少{label}（{key}）")
        return v.strip()

    approach = require_text("approach", "解题思路")
    answer = require_text("answer", "答案")
    steps = obj.get("steps")
    if not isinstance(steps, list):
        raise LLMError("解析结果缺少步骤（steps）")
    steps = [str(s).strip() for s in steps if isinstance(s, (str, int, float)) and str(s).strip()]
    if not steps:
        raise LLMError("解析结果缺少步骤（steps）")
    pitfalls = obj.get("pitfalls")
    if isinstance(pitfalls, str):
        pitfalls = [pitfalls] if pitfalls.strip() else []
    if not isinstance(pitfalls, list):
        raise LLMError("解析结果的易错点（pitfalls）格式错误")
    pitfalls = [str(p).strip() for p in pitfalls if isinstance(p, (str, int, float)) and str(p).strip()]
    return {"approach": approach, "steps": steps, "answer": answer, "pitfalls": pitfalls}


def validate_variants(obj, n: int) -> list:
    """校验同类题列表；兼容 {"variants": [...]}；超过 n 道截断。"""
    if isinstance(obj, dict):
        if "variants" not in obj:
            raise LLMError("同类题结果不是列表")
        obj = obj["variants"]
    if not isinstance(obj, list):
        raise LLMError("同类题结果不是列表")
    if not obj:
        raise LLMError("同类题结果为空")
    items = []
    for idx, it in enumerate(obj, 1):
        if not isinstance(it, dict):
            raise LLMError(f"第{idx}道同类题不是 JSON 对象")
        for key, label in (("stem", "题干"), ("answer", "答案"), ("analysis", "解析")):
            v = it.get(key)
            if not isinstance(v, str) or not v.strip():
                raise LLMError(f"第{idx}道同类题缺少{label}（{key}）")
        items.append(
            {
                "stem": it["stem"].strip(),
                "answer": it["answer"].strip(),
                "analysis": it["analysis"].strip(),
            }
        )
        if len(items) >= n:
            break
    return items


def mask_key(key: str) -> str:
    """只返回可辨认的前后缀，界面与日志不得出现完整密钥。"""
    k = (key or "").strip()
    if len(k) <= 4:
        return "****"
    return f"{k[:3]}****{k[-2:]}"


def set_runtime_key(key) -> str:
    """把界面输入的密钥写入当前进程环境变量（仅本次运行有效，不落盘）。

    空值或过短抛 LLMError；成功返回脱敏后的掩码。
    """
    k = (key or "").strip() if isinstance(key, str) else ""
    if not k:
        raise LLMError("密钥为空，未设置")
    if len(k) < 8:
        raise LLMError("密钥过短，请检查是否复制完整")
    os.environ["ZHIPU_API_KEY"] = k
    return mask_key(k)


class ZhipuClient:
    """最小的 OpenAI 兼容聊天客户端（urllib）。"""

    def __init__(self, api_key=None, model=None, base_url=None):
        self._api_key = api_key
        self.model = model or os.environ.get("CUOTI_MODEL", "").strip() or DEFAULT_MODEL
        self.base_url = (base_url or os.environ.get("CUOTI_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")

    @property
    def api_key(self) -> str:
        if self._api_key is not None:
            return self._api_key
        return os.environ.get("ZHIPU_API_KEY", "").strip()

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    def chat(self, messages: list) -> str:
        if not self.available:
            raise LLMError("未配置 ZHIPU_API_KEY")
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "reasoning_effort": REASONING_EFFORT,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                pass
            detail = re.sub(r"sk-[A-Za-z0-9_\-]+", "***", detail)
            raise LLMError(f"模型接口返回 HTTP {exc.code}：{detail}".strip()) from None
        except (TimeoutError, socket.timeout):
            raise LLMError("请求超时") from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise LLMError("请求超时") from None
            raise LLMError(f"网络错误：{reason}") from None
        except Exception as exc:  # 其他网络异常
            raise LLMError(f"网络错误：{type(exc).__name__}") from None
        try:
            data = json.loads(raw)
            content = data["choices"][0]["message"]["content"]
        except Exception:
            raise LLMError("模型接口返回格式异常") from None
        if not isinstance(content, str) or not content.strip():
            raise LLMError("模型返回内容为空")
        return content
