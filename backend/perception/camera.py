import queue
import threading
import time
import cv2
from utils.logger import get_logger

logger = get_logger("camera")


class Camera:
    def __init__(self, camera_index: int = 0, show_preview: bool = False):
        self.camera_index = camera_index
        self.show_preview = show_preview
        self._queue: queue.Queue = queue.Queue(maxsize=1)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._cap: cv2.VideoCapture | None = None

    def start(self) -> None:
        self._cap = cv2.VideoCapture(self.camera_index)
        if not self._cap.isOpened():
            raise RuntimeError(f"Cannot open camera index {self.camera_index}")
        self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        logger.info("Camera started (index=%d)", self.camera_index)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        if self._cap:
            self._cap.release()
        if self.show_preview:
            cv2.destroyAllWindows()
        logger.info("Camera stopped")

    def read(self) -> cv2.typing.MatLike | None:
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return None

    def _loop(self) -> None:
        fps_smooth = 0.0
        while not self._stop_event.is_set():
            ret, frame = self._cap.read()
            if not ret:
                logger.warning("Camera read failed, retrying...")
                time.sleep(0.05)
                continue
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            self._queue.put_nowait(frame)
            if self.show_preview:
                cv2.imshow("camera", frame)
                if cv2.waitKey(1) & 0xFF == 27:
                    self._stop_event.set()
            fps_smooth = fps_smooth * 0.9 + 30 * 0.1