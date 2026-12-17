"""按住录音 — sounddevice 实时录,松手停,存临时 WAV。"""
from __future__ import annotations
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Optional, Callable
from utils.logger import get_logger

logger = get_logger("stt.recorder")

SAMPLE_RATE = 16000   # Whisper 推荐采样率
CHANNELS = 1


class PushToTalkRecorder:
    """按住录,松手动。start() → 开始收集 → stop() → 写 WAV → 返回路径。"""

    def __init__(self, on_start: Optional[Callable[[], None]] = None,
                 on_stop: Optional[Callable[[str | None], None]] = None):
        self._on_start = on_start
        self._on_stop = on_stop
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._frames: list = []
        self._start_time = 0.0
        self._temp_path: Optional[str] = None
        self.error: Optional[str] = None

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def duration_ms(self) -> float:
        if not self._running:
            return 0
        return (time.time() - self._start_time) * 1000

    def start(self):
        if self._running:
            return
        self.error = None
        # 延迟导入:缺 numpy/sounddevice 时给出明确错误,而不是 import 崩溃
        try:
            import numpy as np  # noqa: F401
            import sounddevice as sd
        except ImportError as e:
            self.error = f"缺少语音依赖: {e} (pip install numpy sounddevice)"
            logger.error(self.error)
            if self._on_stop:
                self._on_stop(None)
            return

        self._frames = []
        self._start_time = time.time()
        self._running = True

        def _audio_callback(indata, _frames, _time, status):
            if status:
                logger.debug("sounddevice status: %s", status)
            self._frames.append(indata.copy())

        def _record():
            try:
                with sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=CHANNELS,
                    dtype="int16",
                    callback=_audio_callback,
                ):
                    # 防御:2 秒内还没收到任何回调帧,认为没麦克风
                    while self._running:
                        time.sleep(0.05)
            except Exception as e:
                self.error = f"录音设备打开失败: {e}"
                logger.error(self.error)
                self._running = False

        self._thread = threading.Thread(target=_record, daemon=True)
        self._thread.start()
        if self._on_start:
            self._on_start()
        logger.info("Recording started (sr=%d)", SAMPLE_RATE)

    def stop(self) -> Optional[str]:
        if not self._running:
            return None
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)

        if self.error:
            if self._on_stop:
                self._on_stop(None)
            return None

        if not self._frames:
            self.error = "没有录制到声音,请检查麦克风"
            logger.warning("No audio frames captured")
            if self._on_stop:
                self._on_stop(None)
            return None

        import numpy as np
        audio = np.concatenate(self._frames, axis=0)
        dur = len(audio) / SAMPLE_RATE
        if dur < 0.3:
            self.error = "录音太短"
            logger.warning("Recording too short (%.2fs), discarding", dur)
            if self._on_stop:
                self._on_stop(None)
            return None

        # 存 WAV 到临时目录
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp.close()
        with wave.open(tmp.name, "wb") as wf:
            wf.setnchannels(CHANNELS)
            wf.setsampwidth(2)  # int16
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(audio.tobytes())

        self._temp_path = tmp.name
        logger.info("Recording saved: %s (%.2fs)", tmp.name, dur)
        if self._on_stop:
            self._on_stop(tmp.name)
        return tmp.name

    def cleanup(self):
        """可选:删除临时 WAV。"""
        if self._temp_path:
            try:
                Path(self._temp_path).unlink(missing_ok=True)
            except Exception:
                pass
            self._temp_path = None
