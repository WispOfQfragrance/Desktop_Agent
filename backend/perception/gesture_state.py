import math
import time
from dataclasses import dataclass
from typing import Optional
import pyautogui
from utils.logger import get_logger
from perception.hand_tracker import HandResult

logger = get_logger("gesture_state")


@dataclass
class GestureEvent:
    type: str
    x: int
    y: int
    pinching: bool


class GestureState:
    def __init__(self, config: dict, screen_size: tuple[int, int]):
        self.smooth_alpha: float = config.get("smooth_alpha", 0.25)
        self.pinch_threshold: float = config.get("pinch_threshold", 0.04)
        self.click_cooldown_ms: int = config.get("click_cooldown_ms", 400)
        self.hand_lost_reset_ms: int = config.get("hand_lost_reset_ms", 500)
        self.control_cursor: bool = config.get("control_cursor", True)

        self.screen_w, self.screen_h = screen_size
        self.sm_x: Optional[float] = None
        self.sm_y: Optional[float] = None
        self.prev_pinching: bool = False
        self.last_click_ts: float = 0.0
        self.last_hand_ts: float = 0.0

        pyautogui.FAILSAFE = True

    def update(self, hand: HandResult) -> Optional[GestureEvent]:
        now = time.time()

        if not hand.detected:
            if self.sm_x is not None and (now - self.last_hand_ts) * 1000 > self.hand_lost_reset_ms:
                self.sm_x = None
                self.sm_y = None
                self.prev_pinching = False
            return None

        self.last_hand_ts = now

        lm = hand.landmarks
        tx = int(lm[8][0] * self.screen_w)
        ty = int(lm[8][1] * self.screen_h)

        if self.sm_x is None:
            self.sm_x = float(tx)
            self.sm_y = float(ty)
        else:
            self.sm_x += self.smooth_alpha * (tx - self.sm_x)
            self.sm_y += self.smooth_alpha * (ty - self.sm_y)

        pinch_dist = math.hypot(lm[4][0] - lm[8][0], lm[4][1] - lm[8][1])
        pinching = pinch_dist < self.pinch_threshold

        cx, cy = int(self.sm_x), int(self.sm_y)

        if self.control_cursor:
            try:
                pyautogui.moveTo(cx, cy, duration=0.0)
            except Exception as e:
                logger.debug("moveTo failed: %s", e)

        event = GestureEvent(type="move", x=cx, y=cy, pinching=pinching)

        if pinching and not self.prev_pinching:
            if (now * 1000 - self.last_click_ts) > self.click_cooldown_ms:
                self.last_click_ts = now * 1000
                event = GestureEvent(type="click", x=cx, y=cy, pinching=True)
                logger.debug("Click at (%d, %d)", cx, cy)

        self.prev_pinching = pinching
        return event