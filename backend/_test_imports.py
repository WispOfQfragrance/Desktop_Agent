import sys
sys.path.insert(0, '.')
from mediapipe.tasks.python import vision
from mediapipe.tasks.python.core.base_options import BaseOptions
from mediapipe.tasks.python.vision.core.vision_task_running_mode import VisionTaskRunningMode
from mediapipe.tasks.python.vision.core.image import Image, ImageFormat
import inspect

sig = inspect.signature(vision.HandLandmarkerOptions)
print("HandLandmarkerOptions params:", list(sig.parameters.keys()))

sig2 = inspect.signature(BaseOptions)
print("BaseOptions params:", list(sig2.parameters.keys()))