# -*- coding: utf-8 -*-
"""tkinter 图形界面：录入、筛选、归类、解析、同类题训练。"""
from __future__ import annotations

import os
import queue
import re
import sys
import threading
from pathlib import Path

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .ai import AIError, analyze_question, classify_question, generate_variants
from .llm import LLMError, set_runtime_key
from .models import ERROR_TYPES, SUBJECTS, ValidationError, new_question
from .storage import Store, StoreError

DISCLAIMER = "AI 生成内容，请自行核对"
UNTAGGED = "待归类"


def default_data_dir() -> Path:
    """数据目录：环境变量 CUOTI_DATA_DIR > exe 同目录 data/ > 源码仓库根 data/。"""
    env = os.environ.get("CUOTI_DATA_DIR", "").strip()
    if env:
        return Path(env)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "data"
    return Path(__file__).resolve().parent.parent.parent / "data"


class CuotibenApp:
    def __init__(self, root: tk.Tk, store: Store):
        self.root = root
        self.store = store
        self.current_id = None
        self.current_rec = None
        self.rows = {}
        self.variant_index = 0
        self.show_answer = False
        self._busy = False
        self._queue = queue.Queue()

        root.title("错题本小助手")
        try:
            root.option_add("*Font", ("Microsoft YaHei UI", 10))
            style = ttk.Style()
            style.configure(".", font=("Microsoft YaHei UI", 10))
            style.configure("Treeview", rowheight=26)
            style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 10, "bold"))
        except Exception:
            pass

        self._build_top()
        self._build_body()
        self._build_status()
        self.refresh_list()
        self._show_key_status()

    # ---------------- 界面构建 ----------------
    def _build_top(self):
        top = ttk.Frame(self.root, padding=(10, 8, 10, 4))
        top.pack(fill="x")
        self.top_bar = top

        ttk.Label(top, text="科目").pack(side="left")
        self.subj_filter = ttk.Combobox(top, state="readonly", width=8, values=("全部",) + SUBJECTS)
        self.subj_filter.set("全部")
        self.subj_filter.pack(side="left", padx=(4, 10))
        self.subj_filter.bind("<<ComboboxSelected>>", lambda e: self.refresh_list())

        ttk.Label(top, text="错因").pack(side="left")
        self.err_filter = ttk.Combobox(top, state="readonly", width=11, values=("全部",) + ERROR_TYPES)
        self.err_filter.set("全部")
        self.err_filter.pack(side="left", padx=(4, 10))
        self.err_filter.bind("<<ComboboxSelected>>", lambda e: self.refresh_list())

        self.only_unmastered = tk.BooleanVar(value=False)
        self.chk_unmastered = ttk.Checkbutton(top, text="只看未掌握", variable=self.only_unmastered, command=self.refresh_list)
        self.chk_unmastered.pack(side="left")

        ttk.Label(top, text="搜索").pack(side="left", padx=(12, 2))
        self.search_var = tk.StringVar()
        ent = ttk.Entry(top, textvariable=self.search_var, width=22)
        ent.pack(side="left")
        ent.bind("<KeyRelease>", lambda e: self.refresh_list())
        self.search_entry = ent

        self.btn_tutorial = ttk.Button(top, text="教程", command=self.open_tutorial)
        self.btn_tutorial.pack(side="right")
        self.btn_key = ttk.Button(top, text="设置密钥", command=self.open_key_dialog)
        self.btn_key.pack(side="right", padx=(0, 6))
        self.btn_add = ttk.Button(top, text="新增错题", command=self.open_add_dialog)
        self.btn_add.pack(side="right", padx=(0, 6))
        self.count_var = tk.StringVar(value="")
        self.count_label = ttk.Label(top, textvariable=self.count_var)
        self.count_label.pack(side="right", padx=10)

    def _build_body(self):
        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=10, pady=4)

        # 左：列表（固定宽度，避免挤压右侧详情）
        left = ttk.Frame(body, width=445)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        cols = ("id", "subject", "error_type", "wrong_count", "mastered", "summary")
        tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        headers = {
            "id": ("id", 56),
            "subject": ("科目", 88),
            "error_type": ("错因", 86),
            "wrong_count": ("错次", 40),
            "mastered": ("状态", 50),
            "summary": ("题干摘要", 96),
        }
        for c, (text, width) in headers.items():
            tree.heading(c, text=text)
            tree.column(c, width=width, anchor="w" if c == "summary" else "center", stretch=(c == "summary"))
        vsb = ttk.Scrollbar(left, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree = tree

        # 右：详情
        right = ttk.Frame(body, padding=(10, 0, 0, 0))
        right.pack(side="left", fill="both", expand=True)

        ttk.Label(right, text="题干").grid(row=0, column=0, sticky="w")
        self.stem_text = tk.Text(right, height=4, wrap="word", state="disabled", relief="solid", borderwidth=1)
        self.stem_text.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(2, 6))

        self.answer_var = tk.StringVar()
        self.source_var = tk.StringVar()
        ttk.Label(right, text="答案").grid(row=2, column=0, sticky="w")
        ttk.Label(right, textvariable=self.answer_var, wraplength=240, foreground="#333333").grid(row=2, column=1, sticky="w")
        ttk.Label(right, text="来源").grid(row=2, column=2, sticky="w", padx=(10, 0))
        ttk.Label(right, textvariable=self.source_var).grid(row=2, column=3, sticky="w")

        cls = ttk.LabelFrame(right, text="归类（可手动修改，手动保存后不再被 AI 覆盖）", padding=6)
        self.cls_box = cls
        cls.grid(row=3, column=0, columnspan=4, sticky="ew", pady=6)
        ttk.Label(cls, text="科目").pack(side="left")
        self.subj_var = tk.StringVar()
        self.subj_box = ttk.Combobox(cls, textvariable=self.subj_var, state="readonly", width=7,
                                     values=("",) + SUBJECTS)
        self.subj_box.pack(side="left", padx=(2, 8))
        ttk.Label(cls, text="知识点").pack(side="left")
        self.know_var = tk.StringVar()
        ttk.Entry(cls, textvariable=self.know_var, width=16).pack(side="left", padx=(2, 8))
        ttk.Label(cls, text="错因").pack(side="left")
        self.err_var = tk.StringVar()
        self.err_box = ttk.Combobox(cls, textvariable=self.err_var, state="readonly", width=11,
                                    values=("",) + ERROR_TYPES)
        self.err_box.pack(side="left", padx=(2, 8))
        ttk.Button(cls, text="保存分类", command=self.on_save_classification).pack(side="left")

        actions = ttk.Frame(right)
        self.actions_bar = actions
        actions.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(0, 6))
        self.btn_analyze = ttk.Button(actions, text="AI 解析", command=self.on_analyze)
        self.btn_analyze.pack(side="left")
        ttk.Label(actions, text="同类题").pack(side="left", padx=(12, 2))
        self.n_var = tk.IntVar(value=2)
        self.n_spin = ttk.Spinbox(actions, from_=1, to=5, width=3, textvariable=self.n_var)
        self.n_spin.pack(side="left")
        self.btn_variants = ttk.Button(actions, text="出同类题", command=self.on_variants)
        self.btn_variants.pack(side="left", padx=(4, 12))
        self.btn_master = ttk.Button(actions, text="标记已掌握", command=self.on_mastered)
        self.btn_master.pack(side="left")
        ttk.Label(actions, text=DISCLAIMER, foreground="#888888").pack(side="right")

        # 解析区
        ana = ttk.LabelFrame(right, text="AI 解析（思路 / 步骤 / 答案 / 易错点）", padding=6)
        self.ana_box = ana
        ana.grid(row=5, column=0, columnspan=4, sticky="nsew", pady=(0, 6))
        self.ana_text = tk.Text(ana, height=9, wrap="word", state="disabled", relief="flat", background="#f7f7f7")
        self.ana_text.pack(fill="both", expand=True)

        # 训练区
        train = ttk.LabelFrame(right, text="同类题训练", padding=6)
        self.train_box = train
        train.grid(row=6, column=0, columnspan=4, sticky="nsew")
        head = ttk.Frame(train)
        head.pack(fill="x")
        self.variant_label = ttk.Label(head, text="暂无同类题")
        self.variant_label.pack(side="left")
        self.btn_toggle_answer = ttk.Button(head, text="显示答案", command=self.on_toggle_answer)
        self.btn_toggle_answer.pack(side="right")
        self.btn_next_variant = ttk.Button(head, text="下一题", command=self.on_next_variant)
        self.btn_next_variant.pack(side="right", padx=(0, 6))
        self.variant_stem = tk.Text(train, height=4, wrap="word", state="disabled", relief="flat", background="#f7f7f7")
        self.variant_stem.pack(fill="both", expand=True, pady=(4, 2))
        self.variant_ans = tk.Text(train, height=4, wrap="word", state="disabled", relief="flat", background="#eef5ee")
        self.variant_ans.pack(fill="both", expand=True)

        right.columnconfigure(3, weight=1)
        right.rowconfigure(5, weight=1)
        right.rowconfigure(6, weight=1)

    def _build_status(self):
        bar = ttk.Frame(self.root, padding=(10, 4, 10, 8))
        bar.pack(fill="x")
        self.msg_var = tk.StringVar(value="就绪")
        self.msg_label = ttk.Label(bar, textvariable=self.msg_var, anchor="w")
        self.msg_label.pack(side="left", fill="x", expand=True)
        self.env_var = tk.StringVar()
        self.env_label = ttk.Label(bar, textvariable=self.env_var, foreground="#777777")
        self.env_label.pack(side="right")

    # ---------------- 状态与提示 ----------------
    def _show_key_status(self):
        has_key = bool(os.environ.get("ZHIPU_API_KEY", "").strip())
        key_text = "密钥：已配置" if has_key else "密钥：未配置（AI 功能不可用）"
        self.env_var.set(f"{key_text} ｜ 数据目录：{self.store.data_dir}")

    def set_message(self, text: str, error: bool = False):
        self.msg_var.set(text)
        self.msg_label.configure(foreground="#b00020" if error else "#1a5e20")

    # ---------------- 列表与详情 ----------------
    def refresh_list(self, keep_id=None):
        keep_id = keep_id or self.current_id
        subject = self.subj_filter.get()
        err = self.err_filter.get()
        keyword = self.search_var.get()
        try:
            all_items = self.store.all()
            rows = self.store.filter(
                subject=None if subject in ("", "全部") else subject,
                error_type=None if err in ("", "全部") else err,
                keyword=keyword,
                mastered=False if self.only_unmastered.get() else None,
            )
        except StoreError as exc:
            self.rows = {}
            self.tree.delete(*self.tree.get_children())
            self.count_var.set("")
            self.set_message(f"{exc}；未改动原文件，请备份后修复或删除", error=True)
            return
        self.rows = {r["id"]: r for r in rows}
        self.tree.delete(*self.tree.get_children())
        for r in rows:
            summary = re.sub(r"\s+", " ", r.get("text", ""))[:30]
            self.tree.insert(
                "",
                "end",
                iid=r["id"],
                values=(
                    r["id"],
                    r.get("subject") or UNTAGGED,
                    r.get("error_type") or UNTAGGED,
                    r.get("wrong_count", 1),
                    "已掌握" if r.get("mastered") else "未掌握",
                    summary,
                ),
            )
        self.count_var.set(f"已收录 {len(all_items)} 题 ｜ 当前显示 {len(rows)} 题")
        if keep_id and keep_id in self.rows:
            self.tree.selection_set(keep_id)
            self.tree.see(keep_id)
            self.load_detail(keep_id)
        elif keep_id:
            self.clear_detail()

    def _on_select(self, _event=None):
        sel = self.tree.selection()
        if sel:
            self.load_detail(sel[0])

    def _set_text(self, widget: tk.Text, content: str):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="disabled")

    def clear_detail(self):
        self.current_id = None
        self.current_rec = None
        self._set_text(self.stem_text, "")
        self.answer_var.set("")
        self.source_var.set("")
        self.subj_var.set("")
        self.know_var.set("")
        self.err_var.set("")
        self._set_text(self.ana_text, "在上方选择一道错题。")
        self._set_text(self.variant_stem, "")
        self._set_text(self.variant_ans, "")
        self.variant_label.configure(text="暂无同类题")

    def load_detail(self, qid):
        rec = self.store.get(qid)
        if rec is None:
            self.clear_detail()
            return
        self.current_id = qid
        self.current_rec = rec
        self._set_text(self.stem_text, rec.get("text", ""))
        self.answer_var.set(rec.get("answer") or "（未填）")
        self.source_var.set(rec.get("source") or "（未填）")
        self.subj_var.set(rec.get("subject") or "")
        self.know_var.set(rec.get("knowledge") or "")
        self.err_var.set(rec.get("error_type") or "")
        self._render_analysis(rec.get("analysis"))
        self.variant_index = 0
        self.show_answer = False
        self._render_variant(rec.get("variants") or [])

    def _render_analysis(self, analysis):
        if not analysis:
            self._set_text(self.ana_text, "尚未生成解析，点击“AI 解析”。")
            return
        lines = ["【思路】", analysis.get("approach") or "（无）", "", "【步骤】"]
        for i, step in enumerate(analysis.get("steps") or [], 1):
            lines.append(f"{i}. {step}")
        lines += ["", "【答案】", analysis.get("answer") or "（无）", "", "【易错点】"]
        pitfalls = analysis.get("pitfalls") or []
        if pitfalls:
            lines += [f"- {p}" for p in pitfalls]
        else:
            lines.append("（无）")
        lines += ["", f"（{DISCLAIMER}）"]
        self._set_text(self.ana_text, "\n".join(lines))

    # ---------------- 同类题训练 ----------------
    def _render_variant(self, variants):
        if not variants:
            self.variant_label.configure(text="暂无同类题")
            self._set_text(self.variant_stem, "点击“出同类题”生成。")
            self._set_text(self.variant_ans, "")
            self.btn_toggle_answer.configure(state="disabled")
            self.btn_next_variant.configure(state="disabled")
            return
        self.btn_toggle_answer.configure(state="normal")
        self.btn_next_variant.configure(state="normal")
        if self.variant_index >= len(variants):
            self.variant_index = 0
        v = variants[self.variant_index]
        self.variant_label.configure(text=f"第 {self.variant_index + 1} / {len(variants)} 题（训练模式：先自己做，再对答案）")
        self._set_text(self.variant_stem, v.get("stem", ""))
        if self.show_answer:
            self._set_text(
                self.variant_ans,
                f"【答案】{v.get('answer', '')}\n【解析】{v.get('analysis', '')}\n（{DISCLAIMER}）",
            )
            self.btn_toggle_answer.configure(text="隐藏答案")
        else:
            self._set_text(self.variant_ans, "（答案已隐藏，点“显示答案”查看）")
            self.btn_toggle_answer.configure(text="显示答案")

    def on_toggle_answer(self):
        self.show_answer = not self.show_answer
        self._render_variant((self.current_rec or {}).get("variants") or [])

    def on_next_variant(self):
        variants = (self.current_rec or {}).get("variants") or []
        if not variants:
            return
        self.variant_index = (self.variant_index + 1) % len(variants)
        self.show_answer = False
        self._render_variant(variants)

    # ---------------- 操作：设置密钥 ----------------
    def open_key_dialog(self):
        key = simpledialog.askstring(
            "设置模型密钥",
            "粘贴智谱 API Key（仅本次运行有效，不保存到任何文件；关闭程序后失效）：",
            show="*",
            parent=self.root,
        )
        if key is None:
            return
        try:
            masked = set_runtime_key(key)
        except LLMError as exc:
            self.set_message(f"设置密钥失败：{exc}", error=True)
            return
        self._show_key_status()
        self.set_message(f"密钥已设置（{masked}），仅本次运行有效，关闭程序后失效")

    # ---------------- 操作：教程 ----------------
    def open_tutorial(self):
        old = getattr(self, "_tutorial_win", None)
        if old is not None and old.winfo_exists():
            old.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("使用教程 · 错题本小助手")
        win.transient(self.root)
        self._tutorial_win = win

        img = None
        try:
            from .tutorial_assets import TUTORIAL_PNG_BASE64

            img = tk.PhotoImage(data=TUTORIAL_PNG_BASE64)
        except Exception:
            img = None

        if img is not None:
            win._img = img  # 防止图片被回收
            canvas = tk.Canvas(win, width=img.width(), height=img.height(), highlightthickness=0)
            vsb = ttk.Scrollbar(win, orient="vertical", command=canvas.yview)
            hsb = ttk.Scrollbar(win, orient="horizontal", command=canvas.xview)
            canvas.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set, scrollregion=(0, 0, img.width(), img.height()))
            canvas.create_image(0, 0, anchor="nw", image=img)
            canvas.grid(row=0, column=0, sticky="nsew")
            vsb.grid(row=0, column=1, sticky="ns")
            hsb.grid(row=1, column=0, sticky="ew")
            win.rowconfigure(0, weight=1)
            win.columnconfigure(0, weight=1)
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            w = min(img.width() + 24, sw - 80)
            h = min(img.height() + 78, sh - 120)
            x = max((sw - w) // 2, 0)
            y = max((sh - h) // 2 - 20, 0)
            win.geometry(f"{w}x{h}+{x}+{y}")
        else:
            txt = tk.Text(win, width=72, height=24, wrap="word", padx=10, pady=10)
            txt.pack(fill="both", expand=True)
            txt.insert(
                "1.0",
                "教程图片缺失。各控件作用：\n"
                "1 筛选区：科目/错因下拉、只看未掌握、搜索\n"
                "2 新增错题：录入题干、答案、来源\n"
                "3 设置密钥：输入模型 API Key（仅本次运行有效，不落盘）；教程：打开本说明\n"
                "4 计数：已收录/当前显示题数\n"
                "5 错题列表：点选查看\n"
                "6 题干与答案/来源\n"
                "7 归类区：科目/知识点/错因，手动保存后 AI 不覆盖\n"
                "8 操作：AI 解析、同类题数量、出同类题、标记已掌握\n"
                "9 AI 解析区\n"
                "10 同类题训练区：显示答案、下一题\n"
                "11 消息栏\n"
                "12 密钥与数据目录\n",
            )
            txt.configure(state="disabled")
            win.geometry("620x560")

        bar = ttk.Frame(win, padding=(8, 6))
        bar.grid(row=2, column=0, columnspan=2, sticky="ew")
        ttk.Label(bar, text="图片可滚动查看；按 Esc 关闭", foreground="#777777").pack(side="left")
        ttk.Button(bar, text="关闭", command=win.destroy).pack(side="right")
        win.bind("<Escape>", lambda e: win.destroy())

    # ---------------- 操作：新增 ----------------
    def open_add_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("新增错题")
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.geometry("620x420")

        frame = ttk.Frame(dlg, padding=10)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="题干（必填，≤2000 字；粘贴后可自动归类）").pack(anchor="w")
        stem = tk.Text(frame, height=9, wrap="word")
        stem.pack(fill="both", expand=True, pady=(2, 8))

        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Label(row, text="答案").pack(side="left")
        ans_var = tk.StringVar()
        ttk.Entry(row, textvariable=ans_var, width=28).pack(side="left", padx=(4, 10))
        ttk.Label(row, text="来源").pack(side="left")
        src_var = tk.StringVar()
        ttk.Entry(row, textvariable=src_var, width=22).pack(side="left", padx=(4, 0))

        hint = ttk.Label(frame, text="重复题目不会新建，只把错误次数 +1 并重置为未掌握。", foreground="#777777")
        hint.pack(anchor="w", pady=(6, 4))

        def save():
            q = new_question(stem.get("1.0", "end"), answer=ans_var.get(), source=src_var.get())
            rec, created = self.store.add(q)
            dlg.destroy()
            self.refresh_list(keep_id=rec["id"])
            if created:
                self.set_message(f"已保存（id {rec['id']}），正在 AI 归类…")
                self._start_worker(
                    "AI 归类",
                    lambda: classify_question(self.store, rec),
                    lambda updated: (
                        self.refresh_list(keep_id=updated["id"]),
                        self.set_message(
                            f"归类完成：{updated.get('subject') or UNTAGGED} / "
                            f"{updated.get('knowledge') or '—'} / {updated.get('error_type') or UNTAGGED}"
                        ),
                    ),
                )
            else:
                self.set_message(
                    f"该题已存在（id {rec['id']}），错误次数 +1（共 {rec['wrong_count']} 次），已重置为未掌握"
                )

        def on_save():
            try:
                save()
            except ValidationError as exc:
                messagebox.showwarning("无法保存", str(exc), parent=dlg)
            except StoreError as exc:
                messagebox.showerror("存储损坏", str(exc), parent=dlg)

        btns = ttk.Frame(frame)
        btns.pack(fill="x", pady=(6, 0))
        ttk.Button(btns, text="保存", command=on_save).pack(side="right")
        ttk.Button(btns, text="取消", command=dlg.destroy).pack(side="right", padx=(0, 8))
        stem.focus_set()

    # ---------------- 操作：分类 / 解析 / 同类题 / 掌握 ----------------
    def _require_selected(self):
        if not self.current_id:
            self.set_message("请先在左侧选择一道错题", error=True)
            return False
        return True

    def on_save_classification(self):
        if not self._require_selected():
            return
        try:
            rec = self.store.update_classification(
                self.current_id,
                subject=self.subj_var.get() or None,
                knowledge=self.know_var.get(),
                error_type=self.err_var.get() or None,
                manual=True,
            )
        except ValidationError as exc:
            self.set_message(str(exc), error=True)
            return
        if rec is None:
            self.set_message("题目不存在（可能已从文件删除）", error=True)
            return
        self.refresh_list(keep_id=rec["id"])
        self.set_message("分类已保存（手动值优先，AI 不再覆盖）")

    def on_analyze(self):
        if not self._require_selected():
            return
        qid = self.current_id
        self._start_worker(
            "AI 解析",
            lambda: analyze_question(self.store, self.store.get(qid) or {}),
            lambda rec: (
                self.refresh_list(keep_id=rec["id"]),
                self.set_message(f"AI 解析完成（{DISCLAIMER}）"),
            ),
        )

    def on_variants(self):
        if not self._require_selected():
            return
        try:
            n = int(self.n_var.get())
        except Exception:
            n = 0
        if not 1 <= n <= 5:
            self.set_message("同类题数量必须是 1 到 5 的整数", error=True)
            return
        qid = self.current_id
        self._start_worker(
            f"AI 生成 {n} 道同类题",
            lambda: generate_variants(self.store, self.store.get(qid) or {}, n),
            lambda rec: (
                self.refresh_list(keep_id=rec["id"]),
                self.set_message(f"已生成 {len(rec.get('variants') or [])} 道同类题，可在训练区逐题作答（{DISCLAIMER}）"),
            ),
        )

    def on_mastered(self):
        if not self._require_selected():
            return
        rec = self.store.mark_mastered(self.current_id)
        if rec is None:
            self.set_message("题目不存在", error=True)
            return
        self.refresh_list(keep_id=rec["id"])
        self.set_message(f"已标记为已掌握（id {rec['id']}）")

    # ---------------- 后台任务 ----------------
    def _start_worker(self, desc: str, func, on_ok):
        """AI 调用放后台线程，结果用队列交回主线程处理（不跨线程操作 tk）。"""
        if self._busy:
            self.set_message("上一项 AI 任务还在进行，请稍候…", error=True)
            return
        self._busy = True
        self.set_message(desc + "…")

        def worker():
            try:
                result = func()
            except AIError as exc:
                self._queue.put(("error", f"{exc}（已记入 wrong.md）", desc, None))
            except Exception as exc:  # 兜底，界面不崩溃
                self._queue.put(("error", f"{desc}失败：{type(exc).__name__}: {exc}", desc, None))
            else:
                self._queue.put(("ok", None, desc, (on_ok, result)))

        threading.Thread(target=worker, daemon=True).start()
        self.root.after(80, self._poll)

    def _poll(self):
        try:
            kind, msg, desc, payload = self._queue.get_nowait()
        except queue.Empty:
            self.root.after(80, self._poll)
            return
        self._busy = False
        if kind == "error":
            self.set_message(msg, error=True)
            self.refresh_list(keep_id=self.current_id)
        else:
            on_ok, result = payload
            on_ok(result)


def main():
    data_dir = default_data_dir()
    store = Store(data_dir)
    root = tk.Tk()
    app = CuotibenApp(root, store)
    try:
        store.load()
    except StoreError as exc:
        app.set_message(f"{exc}；未改动原文件，请备份后修复或删除", error=True)
    root.update_idletasks()
    # 不同机器 DPI/字体缩放不同，按顶栏所需宽度定窗口宽，避免右侧按钮被挤出
    req_w = getattr(app, "top_bar", None).winfo_reqwidth() + 24 if getattr(app, "top_bar", None) else 1180
    w = max(1180, min(req_w, root.winfo_screenwidth() - 80))
    root.geometry(f"{w}x800")
    root.minsize(min(1000, w), 660)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
