"""本地离线语音识别 — sherpa-onnx + SenseVoiceSmall(int8)。

模型从 backend/models/sensevoice-small-int8-2024-07-17 加载，不访问网络。
如果模型文件缺失，首次使用时会自动从 ModelScope / HuggingFace 镜像下载并校验 SHA256。
首次加载约 1-2 秒，之后常驻内存。
"""
from __future__ import annotations
import asyncio
import hashlib
import threading
import wave
from pathlib import Path
from typing import Callable, Optional
from utils.logger import get_logger

logger = get_logger("stt.sensevoice")

_BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_DIR = _BACKEND_DIR / "models" / "sensevoice-small-int8-2024-07-17"

# 模型文件及校验信息（与 sherpa-onnx 官方导出模型一致）
MODEL_FILES = {
    "model.int8.onnx": {
        "size": 239_233_841,
        "sha256": "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
    },
    "tokens.txt": {
        "size": 315_894,
        "sha256": "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
    },
}

# 按顺序尝试的下载源：国内优先 ModelScope，其次 HuggingFace 镜像，最后官方站
MODEL_SOURCES = (
    "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/{file}",
    "https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/{file}",
    "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/{file}",
)

_lock = threading.Lock()
_download_lock = threading.Lock()
_recognizer = None
_recognizer_key = None


def _is_model_ready(d: Path) -> bool:
    """检查模型目录里两个文件是否齐全且大小正确。"""
    for name, meta in MODEL_FILES.items():
        p = d / name
        try:
            if not p.is_file() or p.stat().st_size != meta["size"]:
                return False
        except OSError:
            return False
    return True


def _target_model_dir(model_dir: Optional[str] = None) -> Path:
    if model_dir:
        p = Path(model_dir)
        if not p.is_absolute():
            p = _BACKEND_DIR / p
        return p
    return DEFAULT_MODEL_DIR


def find_model_dir(model_dir: Optional[str] = None) -> Optional[Path]:
    """查找本地已就绪的 SenseVoice 模型目录。"""
    candidates: list[Path] = []
    if model_dir:
        candidates.append(_target_model_dir(model_dir))
    if DEFAULT_MODEL_DIR not in candidates:
        candidates.append(DEFAULT_MODEL_DIR)

    for c in candidates:
        if _is_model_ready(c):
            return c
    return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_file(url: str, dest: Path, meta: dict, on_progress: Optional[Callable[[str], None]] = None) -> None:
    """流式下载单个模型文件到 dest.part，并校验大小与 SHA256。"""
    import httpx

    part = dest.with_name(dest.name + ".part")
    if part.exists():
        try:
            part.unlink()
        except OSError:
            pass

    total = int(meta["size"])
    done = 0
    last_pct = -10
    timeout = httpx.Timeout(30.0, connect=30.0, read=120.0, write=30.0, pool=30.0)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DesktopAgent/1.0"}
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=timeout, headers=headers) as resp:
            resp.raise_for_status()
            with open(part, "wb") as f:
                for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    f.write(chunk)
                    done += len(chunk)
                    pct = int(done * 100 / total) if total else 0
                    if pct >= last_pct + 10:
                        last_pct = (pct // 10) * 10
                        msg = f"正在下载语音模型 {dest.name} {min(pct, 100)}%..."
                        logger.info(msg)
                        if on_progress:
                            on_progress(msg)
        if not part.is_file() or part.stat().st_size != total:
            raise RuntimeError(f"文件大小不符: {part.stat().st_size if part.is_file() else 0} != {total}")
        digest = _sha256_file(part)
        if digest != meta["sha256"]:
            raise RuntimeError(f"SHA256 校验失败: {digest}")
        part.replace(dest)
    finally:
        try:
            if part.exists():
                part.unlink()
        except OSError:
            pass


def download_model(
    target_dir: Optional[str | Path] = None,
    on_progress: Optional[Callable[[str], None]] = None,
) -> Path:
    """下载缺失的 SenseVoice 模型到项目目录，返回模型目录。"""
    target = Path(target_dir) if target_dir else DEFAULT_MODEL_DIR
    target.mkdir(parents=True, exist_ok=True)

    with _download_lock:
        if _is_model_ready(target):
            return target
        for name, meta in MODEL_FILES.items():
            dest = target / name
            if dest.is_file() and dest.stat().st_size == meta["size"]:
                continue
            last_err: Optional[Exception] = None
            ok = False
            for template in MODEL_SOURCES:
                url = template.format(file=name)
                try:
                    logger.info("Downloading %s from %s", name, url)
                    if on_progress:
                        on_progress(f"首次使用语音识别，正在下载语音模型 {name}...")
                    _download_file(url, dest, meta, on_progress=on_progress)
                    ok = True
                    break
                except Exception as e:
                    last_err = e
                    logger.warning("Download failed from %s: %s", url, e)
            if not ok:
                raise RuntimeError(f"下载 {name} 失败: {last_err}")
    return target


def get_recognizer(model_dir: Optional[str] = None, language: str = "zh", num_threads: int = 2,
                   auto_download: bool = True,
                   on_progress: Optional[Callable[[str], None]] = None):
    """线程安全懒加载 sherpa-onnx OfflineRecognizer。模型缺失时自动下载。"""
    global _recognizer, _recognizer_key
    d = find_model_dir(model_dir)
    if d is None and auto_download:
        target = _target_model_dir(model_dir)
        logger.info("SenseVoice model missing, downloading to %s", target)
        if on_progress:
            on_progress("首次使用语音识别，正在下载模型（约 228MB）...")
        d = download_model(target, on_progress=on_progress)
    if d is None:
        raise RuntimeError(
            "找不到 SenseVoice 模型文件 (model.int8.onnx / tokens.txt)，"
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
    on_progress: Optional[Callable[[str], None]] = None,
) -> str:
    """同步转写 WAV。成功返回文本;失败返回 "(语音识别失败: ...)"。"""
    try:
        rec = get_recognizer(model_dir, language, on_progress=on_progress)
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
