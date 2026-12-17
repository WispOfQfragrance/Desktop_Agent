"""图片视觉理解 — 调用 OpenAI 兼容的多模态模型。

优先使用 config.yaml 中的 vision_model / vision_base_url / vision_api_key;
未单独配置视觉模型时,自动回退到当前 llm_model / llm_base_url / llm_api_key
(例如 DeepSeek、qwen-vl、gpt-4o 等支持 image_url 的模型)。
"""
from __future__ import annotations
import base64
import mimetypes
from pathlib import Path
from utils.logger import get_logger

logger = get_logger("vision")

_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"

_DEFAULT_PROMPT = (
    "请仔细观察这张图片,用中文详细描述:\n"
    "1. 画面里有哪些人,共几个人,他们在做什么;\n"
    "2. 画面中出现的所有物体、动物、家具、设备等,尽量逐一点出;\n"
    "3. 场景/环境(室内/室外、地点)和整体氛围;\n"
    "4. 如果图片中有文字或屏幕内容,请把文字读出来。\n"
    "回答要具体、准确,不要编造看不到的内容。"
)


def _load_config() -> dict:
    try:
        import yaml
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception as e:
        logger.warning("load config failed: %s", e)
        return {}


def _resolve_config(cfg: dict) -> tuple[str, str, str]:
    """返回 (model, base_url, api_key),未配置视觉模型时回退到 LLM 配置。"""
    model = (cfg.get("vision_model") or cfg.get("llm_model") or "").strip()
    base_url = (cfg.get("vision_base_url") or cfg.get("llm_base_url") or "").strip()
    api_key = (cfg.get("vision_api_key") or cfg.get("llm_api_key") or "").strip()
    return model, base_url, api_key


def vision_configured() -> bool:
    model, base_url, api_key = _resolve_config(_load_config())
    return bool(model and base_url and api_key)


def describe_image(image_path: str, prompt: str = "") -> dict:
    """同步调用多模态模型描述图片。返回 {ok, description, model} 或 {ok:False, error}。"""
    cfg = _load_config()
    model, base_url, api_key = _resolve_config(cfg)
    if not model:
        return {
            "ok": False,
            "error": "未配置视觉模型:请在 config.yaml 设置 llm_model(或 vision_model),需要支持图片输入",
        }
    if not api_key or not base_url:
        return {"ok": False, "error": "未配置模型的 base_url / api_key"}

    p = Path(image_path)
    if not p.exists():
        return {"ok": False, "error": f"图片不存在: {image_path}"}

    mime = mimetypes.guess_type(str(p))[0] or "image/jpeg"
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    ask = prompt.strip() or _DEFAULT_PROMPT

    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": ask},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            ],
        }],
        "temperature": 0.3,
        "max_tokens": 1200,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    import time as _time
    url = base_url.rstrip("/") + "/chat/completions"
    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            import httpx
            resp = httpx.post(url, headers=headers, json=payload, timeout=60.0)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"].get("content", "")
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") for part in content if isinstance(part, dict)
                )
            text = str(content).strip()
            if not text:
                raise RuntimeError("模型返回空内容")
            return {"ok": True, "description": text, "model": model}
        except Exception as e:
            last_err = e
            logger.warning("vision request failed (attempt %d/3): %s", attempt, e)
            if attempt < 3:
                _time.sleep(1.5 * attempt)
    logger.error("vision request failed: %s", last_err)
    return {"ok": False, "error": f"视觉模型调用失败: {last_err}"}
