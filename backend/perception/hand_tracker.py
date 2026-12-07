import cv2
import numpy as np
import urllib.request
from pathlib import Path
from dataclasses import dataclass
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions
from mediapipe.tasks.python.vision.core.vision_task_running_mode import VisionTaskRunningMode
from mediapipe.tasks.python.vision.core.image import Image, ImageFormat
from utils.logger import get_logger

logger = get_logger("hand_tracker")

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)
MODEL_DIR = Path(__file__).resolve().parent.parent / "models"
MODEL_PATH = MODEL_DIR / "hand_landmarker.task"


@dataclass
class HandResult:
    detected: bool
    landmarks: list[tuple[float, float, float]]
    handedness: str


def _ensure_model() -> str:
    if MODEL_PATH.exists():
        return str(MODEL_PATH)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("Downloading hand landmarker model...")
    try:
        urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)
        logger.info("Model downloaded to %s", MODEL_PATH)
    except Exception as e:
        raise RuntimeError(
            f"Failed to download hand landmarker model: {e}. "
            f"Please manually download from {MODEL_URL} and place at {MODEL_PATH}"
        )
    return str(MODEL_PATH)


class HandTracker:
    def __init__(self):
        model_file = _ensure_model()

        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=model_file),
            running_mode=VisionTaskRunningMode.IMAGE,
            num_hands=1,
            min_hand_detection_confidence=0.7,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.7,
        )
        self._landmarker = vision.HandLandmarker.create_from_options(options)
        logger.info("MediaPipe HandLandmarker initialized (model=%s)", model_file)

    def process(self, frame: np.ndarray) -> HandResult:
        if frame is None:
            return HandResult(detected=False, landmarks=[], handedness="")

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_image = Image(image_format=ImageFormat.SRGB, data=rgb)

        try:
            result = self._landmarker.detect(mp_image)
        except Exception as e:
            logger.warning("HandLandmarker detect error: %s", e)
            return HandResult(detected=False, landmarks=[], handedness="")

        if not result.hand_landmarks or not result.hand_landmarks[0]:
            return HandResult(detected=False, landmarks=[], handedness="")

        hand_lm = result.hand_landmarks[0]
        lm_list = [(lm.x, lm.y, lm.z) for lm in hand_lm]

        handedness = ""
        if result.handedness and result.handedness[0]:
            handedness = result.handedness[0][0].category_name

        return HandResult(detected=True, landmarks=lm_list, handedness=handedness)

    def close(self) -> None:
        if self._landmarker:
            self._landmarker.close()