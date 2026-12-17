"""本地离线 STT 包 — SenseVoice(sherpa-onnx)为主,Whisper 可选。"""
from .recorder import PushToTalkRecorder
from .sensevoice_engine import transcribe_sync as sensevoice_transcribe_sync

__all__ = [
    "PushToTalkRecorder",
    "sensevoice_transcribe_sync",
]
