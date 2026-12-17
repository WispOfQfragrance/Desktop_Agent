"""本地 Whisper STT — faster-whisper 懒加载单例。

首次调用会自动下载 tiny 模型(~74MB)到 ~/.cache/huggingface/。
之后常驻内存,转写 <1s。
"""
from __future__ import annotations
import asyncio
import os
import threading
from pathlib import Path
from typing import Optional
from utils.logger import get_logger

# HuggingFace 国内镜像(必须在导入 huggingface_hub / faster_whisper 之前设置)
os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "60")

logger = get_logger("stt")

_lock = threading.Lock()
_model = None
_model_name = ""


def get_model(name: str = "tiny", device: str = "cpu"):
    """线程安全懒加载。返回 faster_whisper.WhisperModel 或 None(失败)。"""
    global _model, _model_name
    if _model is not None and _model_name == name:
        return _model
    with _lock:
        if _model is not None and _model_name == name:
            return _model
        try:
            from faster_whisper import WhisperModel
            logger.info("Loading Whisper model: %s on %s", name, device)
            _model = WhisperModel(name, device=device, compute_type="int8")
            _model_name = name
            logger.info("Whisper model ready")
            return _model
        except ImportError:
            logger.error("faster_whisper not installed. Run: pip install faster-whisper")
            return None
        except Exception as e:
            logger.error("Whisper load failed: %s", e)
            return None


def transcribe_sync(audio_path: str | Path, model_name: str = "tiny", language: str = "zh") -> str:
    """同步转写 WAV/MP3/PCM。返回纯文本(空串=没识别到)。"""
    model = get_model(model_name)
    if model is None:
        return "(语音识别失败: faster-whisper 未安装或模型加载失败,请查看控制台日志)"
    try:
        segments, _info = model.transcribe(
            str(audio_path),
            language=language,
            vad_filter=True,           # 过滤静音段
            vad_parameters={"min_silence_duration_ms": 300},
            beam_size=1,               # tiny 用 beam_size=1 够用,更快
        )
        text = "".join(seg.text for seg in segments).strip()
        logger.info("Whisper result: %s", text[:80])
        return text
    except Exception as e:
        logger.error("Whisper transcribe failed: %s", e)
        return f"(语音识别失败: {e})"


async def transcribe(audio_path: str | Path, model_name: str = "tiny", language: str = "zh") -> str:
    """异步版本(丢到线程池)。"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, transcribe_sync, audio_path, model_name, language)
