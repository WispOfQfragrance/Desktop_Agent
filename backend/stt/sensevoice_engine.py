"""本地离线语音识别 — sherpa-onnx + SenseVoiceSmall(int8)。

完全离线:模型从 backend/models/sensevoice-small-int8-2024-07-17 加载,
不访问网络。首次加载约 1-2 秒,之后常驻内存。
"""
from __future__ import annotations
import asyncio
import threading
import wave
from pathlib import Path
from typing import Optional
from utils.logger import get_logger

logger = get_logger("stt.sensevoice")

_BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_DIR = _BACKEND_DIR / "models" / "sensevoice-small-int8-2024-07-17"
_MODEL_SUBDIR = "desktop-pet/sensevoice-small-int8-2024-07-17"

_lock = threading.Lock()
_recognizer = None
_recognizer_key = None


def find_model_dir(model_dir: Optional[str] = None) -> Optional[Path]:
    """按顺序查找可用的 SenseVoice 模型目录。"""
    candidates: list[Path] = []
    if model_dir:
        p = Path(model_dir)
        if not p.is_absolute():
            p = _BACKEND_DIR / p
        candidates.append(p)
    candidates.append(DEFAULT_MODEL_DIR)

    # 复用已存在的 MyAgent / Coopanion 构建产物里的模型,免去重复下载
    agent_root = _BACKEND_DIR.parent.parent
    for proj in ("MyAgent", "Coopanion"):
        candidates.append(agent_root / proj / "build" / "data" / "home" / "models" / _MODEL_SUBDIR)

    for c in candidates:
        if (c / "model.int8.onnx").exists() and (c / "tokens.txt").exists():
            return c
    return None


def get_recognizer(model_dir: Optional[str] = None, language: str = "zh", num_threads: int = 2):
    """线程安全懒加载 sherpa-onnx OfflineRecognizer。"""
    global _recognizer, _recognizer_key
    d = find_model_dir(model_dir)
    if d is None:
        raise RuntimeError(
            "找不到 SenseVoice 模型文件 (model.int8.onnx / tokens.txt),"
            f"请放到 {DEFAULT_MODEL_DIR}"
        )
    lang = (language or "auto").strip() or "auto"
    key = (str(d), lang, int(num_threads))
    if _recognizer is not None and _recognizer_key == key:
        return _recognizer
    with _lock:
        if _recognizer is not None and _recognizer_key == key:
            return _recognizer
        try:
            import sherpa_onnx
        except ImportError as e:
            raise RuntimeError(f"sherpa-onnx 未安装,请 pip install sherpa-onnx ({e})")
        logger.info("Loading SenseVoice model: %s (language=%s)", d, lang)
        _recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(d / "model.int8.onnx"),
            tokens=str(d / "tokens.txt"),
            num_threads=int(num_threads),
            language=lang,
            use_itn=True,
            provider="cpu",
        )
        _recognizer_key = key
        logger.info("SenseVoice model ready")
        return _recognizer


def _read_wav(audio_path: str | Path):
    import numpy as np
    with wave.open(str(audio_path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())
    if sw != 2:
        raise RuntimeError(f"仅支持 16bit PCM WAV,当前 {sw * 8}bit")
    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        samples = samples.reshape(-1, ch).mean(axis=1)
    return sr, samples


def transcribe_sync(
    audio_path: str | Path,
    model_dir: Optional[str] = None,
    language: str = "zh",
) -> str:
    """同步转写 WAV。成功返回文本;失败返回 "(语音识别失败: ...)"。"""
    try:
        rec = get_recognizer(model_dir, language)
        sr, samples = _read_wav(audio_path)
        if len(samples) == 0:
            return ""
        stream = rec.create_stream()
        stream.accept_waveform(sr, samples)
        rec.decode_stream(stream)
        text = (stream.result.text or "").strip()
        logger.info("SenseVoice result: %s", text[:80])
        return text
    except Exception as e:
        logger.error("SenseVoice transcribe failed: %s", e)
        return f"(语音识别失败: {e})"


async def transcribe(
    audio_path: str | Path,
    model_dir: Optional[str] = None,
    language: str = "zh",
) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, transcribe_sync, audio_path, model_dir, language)
