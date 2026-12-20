"""文件修改评审(diff)记录与逐区域/整文件处理。

工具写入文本文件前记录旧内容,写入后登记一条待评审记录。
评审窗口可以逐处通过/退回,也可以一次性通过整个文件。
"""
from __future__ import annotations

import difflib
import json
import threading
import time
import uuid
from pathlib import Path

from utils.logger import get_logger

logger = get_logger("reviews")

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "reviews.json"
_LOCK = threading.Lock()
_TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".py", ".js", ".ts", ".tsx", ".jsx",
                  ".html", ".css", ".json", ".yaml", ".yml", ".xml", ".csv", ".log",
                  ".ini", ".cfg", ".toml", ".bat", ".ps1", ".sh", ".java", ".c", ".cpp",
                  ".h", ".hpp", ".go", ".rs", ".sql"}


def _load() -> list[dict]:
    try:
        if DATA_PATH.exists():
            data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
    except Exception as e:
        logger.warning("Load reviews failed: %s", e)
    return []


def _save(items: list[dict]) -> None:
    try:
        DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        DATA_PATH.write_text(json.dumps(items[-80:], ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("Save reviews failed: %s", e)


def read_text_for_diff(path: str) -> str | None:
    """尽量读出文本文件内容,二进制文件返回 None。"""
    try:
        p = Path(path)
        suffix = p.suffix.lower()
        if suffix and suffix not in _TEXT_SUFFIXES:
            if not p.exists():
                return None
            # 未知后缀:先按文本试读,含 NUL 字节就当二进制跳过
            raw = p.read_bytes()[:8192]
            if b"\x00" in raw:
                return None
            return p.read_text(encoding="utf-8", errors="replace")
        if not p.exists():
            return ""
        raw = p.read_bytes()[:8192]
        if b"\x00" in raw:
            return None
        return p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None


def compute_hunks(old_text: str, new_text: str) -> list[dict]:
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    hunks: list[dict] = []
    idx = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        hunks.append({
            "index": idx,
            "type": tag,   # replace / delete / insert
            "old_start": i1 + 1,
            "old_end": i2,
            "new_start": j1 + 1,
            "new_end": j2,
            "old_lines": i2 - i1,
            "new_lines": j2 - j1,
            "old_text": "".join(old_lines[i1:i2]),
            "new_text": "".join(new_lines[j1:j2]),
        })
        idx += 1
    return hunks


def render_blend(old_text: str, new_text: str, decisions: dict) -> str:
    """按每处评审结果拼出当前文件内容:未决定的区域保持新内容。"""
    old_lines = old_text.splitlines(keepends=True)
    new_lines = new_text.splitlines(keepends=True)
    sm = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    out: list[str] = []
    idx = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            out.extend(old_lines[i1:i2])
            continue
        decision = str(decisions.get(str(idx), "pending"))
        if decision == "reject":
            out.extend(old_lines[i1:i2])
        else:
            out.extend(new_lines[j1:j2])
        idx += 1
    return "".join(out)


def _enrich(record: dict, include_text: bool = False) -> dict:
    old_text = record.get("old_text", "")
    new_text = record.get("new_text", "")
    decisions = record.get("decisions", {}) or {}
    hunks = compute_hunks(old_text, new_text)
    for h in hunks:
        h["decision"] = decisions.get(str(h["index"]), "pending")
    out = {
        "id": record["id"],
        "path": record.get("path", ""),
        "filename": Path(record.get("path", "")).name,
        "created_at": record.get("created_at"),
        "updated_at": record.get("updated_at"),
        "status": record.get("status", "pending"),
        "hunks": hunks,
        "total_hunks": len(hunks),
        "decided_hunks": sum(1 for h in hunks if h["decision"] in ("accept", "reject")),
    }
    if include_text:
        out["current_text"] = render_blend(old_text, new_text, decisions)
        out["new_text"] = new_text
        out["old_text"] = old_text
    return out


def record_change(path: str, old_text: str | None, new_text: str) -> dict | None:
    """登记一次文件修改。若同一文件已有待评审记录,合并为一条(保留最初的旧内容)。"""
    if old_text is None or old_text == new_text:
        return None
    try:
        abs_path = str(Path(path).resolve())
    except Exception:
        abs_path = str(path)
    now = time.time()
    with _LOCK:
        items = _load()
        existing = None
        for rec in items:
            if rec.get("status") == "pending" and rec.get("path") == abs_path:
                existing = rec
                break
        if existing is not None:
            # 合并到已有记录:旧内容仍以最初的为准
            old_text = existing.get("old_text", "")
            existing["new_text"] = new_text
            existing["decisions"] = {}
            existing["updated_at"] = now
            existing["status"] = "pending"
            rec = existing
        else:
            rec = {
                "id": uuid.uuid4().hex[:8],
                "path": abs_path,
                "old_text": old_text,
                "new_text": new_text,
                "decisions": {},
                "status": "pending",
                "created_at": now,
                "updated_at": now,
            }
            items.append(rec)
        # 如果实际没有差异则忽略
        if not compute_hunks(rec.get("old_text", ""), rec.get("new_text", "")):
            items = [r for r in items if r.get("id") != rec["id"]]
            _save(items)
            return None
        _save(items)
        logger.info("Review recorded: %s (%s)", abs_path, rec["id"])
        return _enrich(rec)


def list_pending() -> list[dict]:
    with _LOCK:
        items = _load()
        pending = [r for r in items if r.get("status") == "pending"]
        return [_enrich(r) for r in reversed(pending)]


def get_review(review_id: str, include_text: bool = True) -> dict | None:
    with _LOCK:
        for r in _load():
            if r.get("id") == review_id:
                return _enrich(r, include_text=include_text)
    return None


def _all_decision_made(record: dict) -> bool:
    hunks = compute_hunks(record.get("old_text", ""), record.get("new_text", ""))
    if not hunks:
        return True
    decisions = record.get("decisions", {}) or {}
    return all(str(h["index"]) in decisions for h in hunks)


def _write_current(record: dict) -> None:
    content = render_blend(record.get("old_text", ""), record.get("new_text", ""),
                           record.get("decisions", {}) or {})
    try:
        p = Path(record["path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    except Exception as e:
        logger.warning("Apply review decision write failed: %s", e)


def decide(review_id: str, index: int, accept: bool) -> dict | None:
    """评审某处修改:accept=True 通过(保留新内容),False 退回(恢复旧内容)。"""
    with _LOCK:
        items = _load()
        target = None
        for r in items:
            if r.get("id") == review_id:
                target = r
                break
        if target is None:
            return None
        decisions = target.get("decisions", {}) or {}
        decisions[str(index)] = "accept" if accept else "reject"
        target["decisions"] = decisions
        target["updated_at"] = time.time()
        _write_current(target)
        if _all_decision_made(target):
            target["status"] = "resolved"
        _save(items)
        return _enrich(target, include_text=True)


def accept_all(review_id: str) -> dict | None:
    with _LOCK:
        items = _load()
        target = None
        for r in items:
            if r.get("id") == review_id:
                target = r
                break
        if target is None:
            return None
        old_text = target.get("old_text", "")
        new_text = target.get("new_text", "")
        hunks = compute_hunks(old_text, new_text)
        target["decisions"] = {str(h["index"]): "accept" for h in hunks}
        target["updated_at"] = time.time()
        target["status"] = "resolved"
        try:
            p = Path(target["path"])
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new_text, encoding="utf-8")
        except Exception as e:
            logger.warning("Accept all write failed: %s", e)
        if not hunks:
            target["status"] = "resolved"
        _save(items)
        return _enrich(target, include_text=True)
