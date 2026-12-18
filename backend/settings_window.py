"""SettingsWindow — 用 QWebEngineView 加载 settings.html。

加载方式:直接走 FastAPI 的 /static/ 静态服务,
比如 http://127.0.0.1:8765/static/settings.html
而不是 file://,否则 ES module 会被浏览器拒(MIME type)。
"""

from __future__ import annotations
from PyQt5.QtCore import QUrl, Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QApplication, QMainWindow, QWidget, QLabel, QVBoxLayout

try:
    from PyQt5.QtWebEngineWidgets import QWebEngineView
    _HAS_WEBENGINE = True
except ImportError:
    _HAS_WEBENGINE = False


DEFAULT_URL = "http://127.0.0.1:8765/static/settings.html"


class SettingsWindow(QMainWindow):
    def __init__(self, url: str = DEFAULT_URL, parent=None, autoload: bool = True):
        super().__init__(parent)
        self._window_title = "MyAgent — 设置"
        self._url = url
        self._view = None
        self.setWindowTitle("MyAgent — 设置")
        self.setMinimumSize(1080, 700)
        self.resize(1280, 840)
        self.setStyleSheet("QMainWindow { background: #0f1117; }")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            w = min(1280, max(1080, geo.width() - 160))
            h = min(840, max(700, geo.height() - 140))
            self.resize(w, h)
            self.move(geo.left() + (geo.width() - w) // 2,
                      geo.top() + (geo.height() - h) // 2)

        if _HAS_WEBENGINE:
            self._build_webengine(url if autoload else None)
        else:
            self._build_fallback()

    def _build_webengine(self, url) -> None:
        view = QWebEngineView(self)
        self._view = view
        view.setStyleSheet("background: #0f1117;")
        view.page().setBackgroundColor(QColor("#0f1117"))
        if url:
            view.load(QUrl(url))
        self.setCentralWidget(view)

    def load(self, url: str = DEFAULT_URL) -> None:
        """后端就绪后再加载页面,避免请求落空显示空白。"""
        if self._view is not None:
            self._view.load(QUrl(url))

    def _build_fallback(self) -> None:
        w = QWidget(self)
        layout = QVBoxLayout(w)
        layout.addWidget(QLabel(
            "未安装 PyQtWebEngine,设置窗口无法显示。\n"
            "请执行: pip install PyQtWebEngine"
        ))
        layout.addWidget(QLabel(f"也可以直接在浏览器打开:\n{DEFAULT_URL}"))
        self.setCentralWidget(w)
