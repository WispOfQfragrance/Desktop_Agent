"""Live2D 皮肤(模型)发现与切换。

扫描 Desktop_Agent 下所有包含 *.model3.json 的目录,
支持按名称/目录名/模型文件名匹配,切换后写回 config.yaml 并通知桌宠立即重载。
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

import yaml

from utils.logger import get_logger

logger = get_logger("live2d")

BASE_DIR = Path(__file__).resolve().parent.parent.parent   # Desktop_Agent
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"

_SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "backend", "frontend",
              "node_modules", "NVIDIA Corporation", "data"}

_LOCK = threading.Lock()
_BOUND_CONFIG: dict | None = None
_CALLBACKS: list = []


def bind_config(cfg: dict) -> None:
    """绑定运行中的 config 字典,切换皮肤时同步更新。"""
    global _BOUND_CONFIG
    _BOUND_CONFIG = cfg


def set_switch_callback(cb) -> None:
    """注册切换成功后的回调 cb(folder, model_file)。"""
    if cb not in _CALLBACKS:
        _CALLBACKS.append(cb)


def _load_config() -> dict:
    if _BOUND_CONFIG is not None:
        return _BOUND_CONFIG
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


def _aliases(folder: str, model_file: str) -> list[str]:
    stem = model_file[:-len(".model3.json")] if model_file.endswith(".model3.json") else Path(model_file).stem
    base = folder.split("-")[0].strip()
    items = {folder, base, stem, model_file}
    key = (stem + " " + folder).lower()
    if "hu tao" in key or "hutao" in key:
        items.update({"胡桃", "胡桃(原神)"})
    if "大肥鱼" in key:
        items.add("大肥鱼")
    return [x for x in items if x]


def discover_models() -> list[dict]:
    """列出所有可用 Live2D 皮肤(目录下要有 model3.json)。"""
    out: list[dict] = []
    if not BASE_DIR.exists():
        return out
    for d in sorted(BASE_DIR.iterdir(), key=lambda p: p.name):
        if not d.is_dir() or d.name.startswith(".") or d.name in _SKIP_DIRS:
            continue
        try:
            files = sorted(d.glob("*.model3.json"))
        except Exception:
            continue
        if not files:
            continue
        model_file = files[0].name
        stem = model_file[:-len(".model3.json")] if model_file.endswith(".model3.json") else Path(model_file).stem
        base = d.name.split("-")[0].strip()
        key = (stem + " " + d.name).lower()
        if "hu tao" in key or "hutao" in key:
            display = "胡桃"
        else:
            display = base or stem
        out.append({
            "name": display,
            "folder": d.name,
            "model_file": model_file,
            "aliases": _aliases(d.name, model_file),
            "dir": str(d),
        })
    return out


def _find_query(models: list[dict], query: str) -> dict | None:
    q = (query or "").strip().lower()
    if not q:
        return None
    for m in models:
        names = [m["name"], m["folder"], m["model_file"], *m.get("aliases", [])]
        if any(q == n.lower() for n in names):
            return m
    for m in models:
        names = [m["name"], m["folder"], m["model_file"], *m.get("aliases", [])]
        if any(q in n.lower() or n.lower() in q for n in names):
            return m
    return None


def current_model(models: list[dict] | None = None) -> dict | None:
    models = models if models is not None else discover_models()
    if not models:
        return None
    cfg = _load_config()
    folder = str(cfg.get("live2d_model_dir", "") or "")
    file = str(cfg.get("live2d_model_file", "") or "")
    folder_name = Path(folder).name if folder else ""
    for m in models:
        if m["folder"] == folder_name:
            if not file or m["model_file"] == file or Path(file).name == m["model_file"]:
                return m
            # 同目录下其他 model3 文件
            for f in sorted((Path(m["dir"])).glob("*.model3.json")):
                if f.name == Path(file).name:
                    return {**m, "model_file": f.name}
            return m
    return models[0]


def _write_config_keys(updates: dict) -> None:
    """只修改指定 key 的行,保留 config.yaml 其余内容和注释。"""
    try:
        text = CONFIG_PATH.read_text(encoding="utf-8")
    except Exception:
        text = ""
    for key, value in updates.items():
        # 用 yaml 生成安全标量(含空格/中文时会自动处理)
        scalar = yaml.safe_dump({key: value}, allow_unicode=True, default_flow_style=False).strip()
        # 去掉可能的多行/注释,只保留 "key: value"
        replacement = scalar.splitlines()[0].rstrip()
        pattern = re.compile(rf"(?m)^{re.escape(key)}:.*$")
        if pattern.search(text):
            text = pattern.sub(replacement, text, count=1)
        else:
            if text and not text.endswith("\n"):
                text += "\n"
            text += replacement + "\n"
    CONFIG_PATH.write_text(text, encoding="utf-8")


def switch_model(query: str | None = None) -> dict:
    """切换 Live2D 皮肤。

    query:
      - 空 / "next" / "下一个" / "换一个": 按列表顺序切换到下一个
      - 具体名称(如 大肥鱼、胡桃、原神): 匹配对应模型
    返回 {ok, name, folder, model_file, available} 或 {ok:false, error, available}
    """
    with _LOCK:
        models = discover_models()
        if not models:
            return {"ok": False, "error": "没有找到任何 Live2D 模型(目录下需要有 *.model3.json)", "available": []}

        q = (query or "").strip()
        cur = current_model(models)
        if q in ("", "next", "下一个", "换一个", "随机", "换"):
            if cur is None:
                target = models[0]
            else:
                idx = next((i for i, m in enumerate(models) if m["folder"] == cur["folder"]), -1)
                target = models[(idx + 1) % len(models)]
            # 只有一个模型时仍然返回它
            if len(models) == 1 and cur is not None and target["folder"] == cur["folder"]:
                return {
                    "ok": True,
                    "name": cur["name"],
                    "folder": cur["folder"],
                    "model_file": cur["model_file"],
                    "available": [m["name"] for m in models],
                    "note": "目前只有这一套皮肤",
                }
        else:
            target = _find_query(models, q)
            if target is None:
                return {
                    "ok": False,
                    "error": f"没有找到名为「{q}」的 Live2D 皮肤",
                    "available": [m["name"] for m in models],
                }

        _write_config_keys({
            "live2d_model_dir": target["folder"],
            "live2d_model_file": target["model_file"],
        })

        cfg = _BOUND_CONFIG
        if cfg is not None:
            cfg["live2d_model_dir"] = target["folder"]
            cfg["live2d_model_file"] = target["model_file"]

        # 通知桌宠页面立即重载
        for cb in list(_CALLBACKS):
            try:
                cb(target["folder"], target["model_file"])
            except Exception as e:
                logger.warning("Live2D switch callback failed: %s", e)

        logger.info("Switched Live2D skin -> %s (%s)", target["name"], target["folder"])
        return {
            "ok": True,
            "name": target["name"],
            "folder": target["folder"],
            "model_file": target["model_file"],
            "available": [m["name"] for m in models],
        }
