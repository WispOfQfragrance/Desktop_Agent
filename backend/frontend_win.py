"""AgentWindow — PyQt5 桌面宠物。

交互:
  - 鼠标靠近(<=hover_pixels) → 浮现按钮圈(打字 / 语音 / 设置 / 关闭)
  - 鼠标离开 → 按钮淡出
  - 点"打字" → 小型输入对话框 → POST /api/chat → 气泡显示回复
  - 齿轮按钮 → 唤起 SettingsWindow(单一实例)
  - 拖拽形象 → 移动宠物
"""

from __future__ import annotations
import sys
import math
import time
import asyncio
import yaml
import json
from pathlib import Path
from urllib.parse import quote

from PyQt5.QtWidgets import (QApplication, QLabel, QLineEdit, QVBoxLayout, QHBoxLayout,
                              QPushButton, QDialog, QWidget, QFrame,
                              QGraphicsDropShadowEffect)
from PyQt5.QtGui import (QPixmap, QPainter, QColor, QFont, QPen, QPainterPath,
                          QBrush, QLinearGradient, QPolygon, QCursor)
from PyQt5.QtCore import (Qt, QTimer, QThread, pyqtSignal, QPropertyAnimation,
                           QEasingCurve, QPoint, QPointF, QRect, QRectF, QUrl, QEvent)
from PyQt5.QtWebEngineWidgets import QWebEngineView

sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_config():
    cfg_path = Path(__file__).resolve().parent / "config.yaml"
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    cfg.setdefault("bubble_style", "white")
    cfg.setdefault("bubble_duration", 8)
    cfg.setdefault("hover_pixels", 80)
    return cfg


API_URL = "http://127.0.0.1:8765"


class ChatWorker(QThread):
    """在后台线程里 POST /api/chat,避免阻塞 Qt 事件循环。"""
    done = pyqtSignal(str)

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._text = text

    def run(self):
        try:
            import httpx
            resp = httpx.post(
                f"{API_URL}/api/chat",
                json={"text": self._text},
                timeout=120.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                self.done.emit(data.get("reply", ""))
            else:
                self.done.emit(f"(回复失败: HTTP {resp.status_code})")
        except Exception as e:
            self.done.emit(f"(回复失败: {e})")


class VoiceWorker(QThread):
    """后台线程:本地离线 STT 转写 WAV → 文本。"""
    done = pyqtSignal(str)

    def __init__(self, wav_path: str, parent=None, model_name: str = "tiny",
                 language: str = "zh", engine: str = "sensevoice", model_dir: str = ""):
        super().__init__(parent)
        self._wav = wav_path
        self._model = model_name
        self._language = language
        self._engine = engine
        self._model_dir = model_dir

    def run(self):
        try:
            if self._engine == "whisper":
                from stt.whisper_engine import transcribe_sync
                text = transcribe_sync(self._wav, model_name=self._model, language=self._language)
            else:
                from stt.sensevoice_engine import transcribe_sync
                text = transcribe_sync(self._wav, model_dir=self._model_dir, language=self._language)
            self.done.emit(text or "")
        except Exception as e:
            self.done.emit(f"(语音识别失败: {e})")
        finally:
            try:
                Path(self._wav).unlink(missing_ok=True)
            except Exception:
                pass


# ============== 气泡样式 ==============

STYLES = {
    "white": {
        "bg_top": QColor(255, 255, 255, 253),
        "bg_mid": QColor(247, 249, 255, 253),
        "bg_bot": QColor(234, 240, 253, 253),
        "border": QColor(174, 190, 236, 235),
        "soft": QColor(214, 224, 250, 170),
        "text": QColor(38, 44, 66),
        "shadow": QColor(55, 72, 130, 52),
        "accent": QColor(124, 140, 255),
        "gloss": 215,
    },
    "dark": {
        "bg_top": QColor(68, 76, 106, 250),
        "bg_mid": QColor(48, 54, 79, 250),
        "bg_bot": QColor(29, 33, 49, 250),
        "border": QColor(136, 150, 206, 195),
        "soft": QColor(90, 102, 148, 150),
        "text": QColor(245, 247, 255),
        "shadow": QColor(0, 0, 0, 95),
        "accent": QColor(158, 172, 255),
        "gloss": 75,
    },
    "pink": {
        "bg_top": QColor(255, 250, 252, 253),
        "bg_mid": QColor(255, 235, 243, 253),
        "bg_bot": QColor(255, 218, 233, 253),
        "border": QColor(243, 154, 189, 238),
        "soft": QColor(255, 205, 224, 180),
        "text": QColor(108, 40, 68),
        "shadow": QColor(198, 78, 130, 50),
        "accent": QColor(255, 110, 167),
        "gloss": 225,
    },
}


class BubbleLabel(QLabel):
    TAIL_LEFT = 48
    TAIL_W = 26
    TAIL_H = 14
    MARGIN = 22
    PAD_LEFT = 34
    PAD_RIGHT = 22
    PAD_TOP = 16
    PAD_BOTTOM = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFont(QFont("Microsoft YaHei UI", 10, QFont.Medium))
        self.setWordWrap(True)
        self.setMinimumWidth(340)
        self._tail_side = "bottom"
        self._style = "white"
        self._anim = QPropertyAnimation(self, b"windowOpacity")
        self._anim.setDuration(350)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self._sticky = False

    def set_style(self, name: str):
        if name in STYLES:
            self._style = name
            self.update()

    def set_duration(self, seconds: int):
        if seconds <= 0:
            self._sticky = True
            self._hide_timer.stop()
        else:
            self._sticky = False
            self._hide_timer.setInterval(seconds * 1000)

    def show_bubble(self):
        self._anim.stop()
        self._anim.start()
        if not self._sticky and self._hide_timer.interval() > 0:
            self._hide_timer.start()

    def set_tail_side(self, side: str):
        self._tail_side = side

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        s = STYLES.get(self._style, STYLES["white"])

        r = 22
        rect = QRectF(self.rect().adjusted(
            self.MARGIN, self.MARGIN, -self.MARGIN, -self.MARGIN - self.TAIL_H
        ))

        # 多层柔和投影 + 外发光
        painter.setPen(Qt.NoPen)
        for spread, dy, alpha in ((4, 10, 10), (2, 6, 18), (0, 3, 26), (-1, 1, 24)):
            sh = QColor(s["shadow"])
            sh.setAlpha(min(255, alpha + (s["shadow"].alpha() // 3)))
            painter.setBrush(sh)
            painter.drawRoundedRect(rect.adjusted(-spread + 1, dy - spread, spread - 1, dy + spread), r + 2, r + 2)

        path = QPainterPath()
        path.addRoundedRect(rect, r, r)
        if self._tail_side == "bottom":
            tx = rect.left() + self.TAIL_LEFT
            ty = rect.bottom()
            path.moveTo(tx, ty - 1)
            path.quadTo(tx + self.TAIL_W * 0.25, ty + self.TAIL_H * 0.75,
                        tx + self.TAIL_W / 2, ty + self.TAIL_H)
            path.quadTo(tx + self.TAIL_W * 0.75, ty + self.TAIL_H * 0.75,
                        tx + self.TAIL_W, ty - 1)
            path.closeSubpath()
        elif self._tail_side == "top":
            tx = rect.left() + self.TAIL_LEFT
            ty = rect.top()
            path.moveTo(tx, ty + 1)
            path.quadTo(tx + self.TAIL_W * 0.25, ty - self.TAIL_H * 0.75,
                        tx + self.TAIL_W / 2, ty - self.TAIL_H)
            path.quadTo(tx + self.TAIL_W * 0.75, ty - self.TAIL_H * 0.75,
                        tx + self.TAIL_W, ty + 1)
            path.closeSubpath()

        # 主体三段渐变
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, s["bg_top"])
        grad.setColorAt(0.5, s["bg_mid"])
        grad.setColorAt(1.0, s["bg_bot"])
        painter.setBrush(QBrush(grad))
        painter.setPen(Qt.NoPen)
        painter.drawPath(path)

        # 顶部玻璃高光
        painter.save()
        painter.setClipPath(path)
        sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + rect.height() * 0.55))
        sheen.setColorAt(0.0, QColor(255, 255, 255, int(s["gloss"])))
        sheen.setColorAt(0.4, QColor(255, 255, 255, max(0, s["gloss"] // 4)))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(QBrush(sheen))
        painter.setPen(Qt.NoPen)
        painter.drawRect(rect)
        painter.restore()

        # 外描边 + 内描边
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(s["border"], 1.6))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(255, 255, 255, s["gloss"]), 1.0))
        painter.drawRoundedRect(rect.adjusted(2.2, 2.2, -2.2, -2.2), r - 2, r - 2)
        painter.setPen(QPen(s.get("soft", s["border"]), 1.0))
        painter.drawRoundedRect(rect.adjusted(4.2, 4.2, -4.2, -4.2), r - 4, r - 4)

        # 左侧渐变圆点(带光晕)
        accent = QColor(s["accent"])
        dot_x = rect.left() + self.PAD_LEFT / 2 + 1
        dot_y = rect.top() + self.PAD_TOP + self.fontMetrics().height() / 2
        halo = QColor(accent)
        halo.setAlpha(55)
        painter.setPen(Qt.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(dot_x, dot_y), 6.5, 6.5)
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(dot_x, dot_y), 3.2, 3.2)

        # 右下角装饰小点
        deco = QColor(accent)
        deco.setAlpha(70)
        painter.setBrush(deco)
        painter.drawEllipse(QPointF(rect.right() - 18, rect.bottom() - 15), 2.0, 2.0)
        deco.setAlpha(45)
        painter.setBrush(deco)
        painter.drawEllipse(QPointF(rect.right() - 25, rect.bottom() - 15), 1.5, 1.5)

        text_rect = rect.adjusted(self.PAD_LEFT, self.PAD_TOP, -self.PAD_RIGHT, -self.PAD_BOTTOM)
        painter.setPen(s["text"])
        painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, self.text())


# ============== 输入对话框 ==============

class ChatInputDialog(QDialog):
    """无边框玻璃卡片输入框,全局快捷键或点按钮唤起。"""

    QSS = """
    QFrame#card {
        background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
            stop:0 #22263a, stop:0.55 #1a1d2c, stop:1 #151824);
        border: 1px solid rgba(124, 140, 255, 0.38);
        border-radius: 18px;
    }
    QLabel#title {
        color: #f3f4ff; font-size: 15px; font-weight: 700;
    }
    QLabel#subtitle { color: #8e93a8; font-size: 11px; }
    QLabel#kbd {
        color: #aeb6e6; font-size: 11px;
        background: rgba(124, 140, 255, 0.14);
        border: 1px solid rgba(124, 140, 255, 0.30);
        border-radius: 8px; padding: 4px 9px;
    }
    QLineEdit#input {
        background: #0e1119;
        border: 1px solid #343b57;
        border-radius: 12px;
        padding: 0 16px;
        min-height: 46px;
        color: #eef0fa;
        font-size: 14px;
        selection-background-color: #7c8cff;
    }
    QLineEdit#input:focus {
        border: 1px solid #7c8cff;
        background: #111523;
    }
    QPushButton#send {
        background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
            stop:0 #8b9aff, stop:1 #6d7cf0);
        color: white; border: none;
        min-height: 38px; padding: 0 24px;
        border-radius: 11px; font-size: 13px; font-weight: 600;
    }
    QPushButton#send:hover { background: #7c8cff; }
    QPushButton#send:disabled {
        background: rgba(255, 255, 255, 0.08);
        color: rgba(255, 255, 255, 0.32);
    }
    QPushButton#cancel {
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.14);
        color: #a4a9bd;
        min-height: 38px; padding: 0 20px; border-radius: 11px;
        font-size: 13px;
    }
    QPushButton#cancel:hover { border-color: #ff7676; color: #ffb0b0; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("和 Agent 说话")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowModality(Qt.ApplicationModal)
        self.setMinimumWidth(560)
        self.setStyleSheet(self.QSS)
        self._drag_offset = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 26, 26, 26)

        card = QFrame(self)
        card.setObjectName("card")
        outer.addWidget(card)

        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(42)
        shadow.setOffset(0, 12)
        shadow.setColor(QColor(0, 0, 0, 150))
        card.setGraphicsEffect(shadow)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        # 标题行
        head = QHBoxLayout()
        title = QLabel("✦  和 Agent 说话")
        title.setObjectName("title")
        head.addWidget(title)
        head.addStretch()
        kbd = QLabel("Ctrl+Shift+A")
        kbd.setObjectName("kbd")
        head.addWidget(kbd)
        layout.addLayout(head)

        subtitle = QLabel("输入你想让胡桃做的事,回车发送,Esc 取消")
        subtitle.setObjectName("subtitle")
        layout.addWidget(subtitle)

        # 输入框
        self.edit = QLineEdit(self)
        self.edit.setObjectName("input")
        self.edit.setPlaceholderText("例如:帮我截个图放到桌面…")
        self.edit.setFont(QFont("Microsoft YaHei UI", 12))
        layout.addWidget(self.edit)

        # 按钮行
        btn_row = QHBoxLayout()
        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        btn_row.addStretch()

        self.ok_btn = QPushButton("发送")
        self.ok_btn.setObjectName("send")
        self.ok_btn.clicked.connect(self.accept)
        self.ok_btn.setEnabled(False)
        btn_row.addWidget(self.ok_btn)
        layout.addLayout(btn_row)

        self.edit.returnPressed.connect(self.accept)
        self.edit.textChanged.connect(self._on_text_change)

    def _on_text_change(self, text: str):
        self.ok_btn.setEnabled(bool(text.strip()))

    def get_text(self) -> str:
        return self.edit.text().strip()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.pos().y() < 90:
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


# ============== 宠物窗口 ==============

class _PetOverlay(QWidget):
    """覆盖在 Live2D 之上的透明层:负责画悬浮按钮圈,不接收鼠标事件。"""

    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    def paintEvent(self, event):
        if self._owner._buttons_visible:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            self._owner._paint_action_buttons(painter)


class AgentWindow(QWidget):
    # 后端切换 Live2D 皮肤时通过信号(跨线程队列)通知主线程重载
    live2d_skin_changed = pyqtSignal(str, str)

    # 浮现按钮圈:打字 / 语音 / 设置 / 关闭
    ACTIONS = [
        ("type",     "⌨", "打字"),
        ("voice",    "🎤", "语音"),
        ("settings", "⚙", "设置"),
        ("close",    "✕", "关闭"),
    ]

    def __init__(self, settings_win=None):
        super().__init__()
        self._settings_win = settings_win
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(360, 360)

        scale = lambda p: QPixmap(p).scaled(360, 360, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        assets = Path(__file__).resolve().parent.parent / "frontend" / "assets"
        self.pix_normal = scale(str(assets / "character.png"))
        self.pix_pat = scale(str(assets / "frames" / "frame-pat.png"))
        self.pix_sleep = scale(str(assets / "frames" / "frame-sleep.png"))
        self._fallback_pix = self.pix_normal
        self._pose = "normal"
        self._drag_offset = None
        self._last_look = (0.0, 0.0)

        self.config = load_config()
        self._place_by_config()
        self.live2d_skin_changed.connect(self._apply_live2d_skin)

        # Live2D 视图(替代静态图片);初始化失败时回退到静态帧
        self.web = None
        self._live2d_url = ""
        try:
            self._init_live2d()
        except Exception as e:
            print(f"[live2d] init failed: {e}", flush=True)
            self.web = None

        # 悬浮按钮层(盖在 Live2D 之上)
        self.overlay = _PetOverlay(self)
        self.overlay.setGeometry(0, 0, self.width(), self.height())
        self.overlay.raise_()

        self.bubble = BubbleLabel()
        self.bubble.set_style(self.config.get("bubble_style", "white"))
        self.bubble.set_duration(self.config.get("bubble_duration", 8))
        self.bubble.hide()

        self.sleep_timer = QTimer(self)
        self.sleep_timer.setSingleShot(True)
        self.sleep_timer.setInterval(int(float(self.config.get("idle_sleep_s", 6)) * 1000))
        self.sleep_timer.timeout.connect(self._to_sleep)

        # 鼠标靠近检测(用全局坐标轮询)
        self._hover_pixels = self.config.get("hover_pixels", 80)
        self._buttons_visible = False
        self._last_cursor_pos = None
        self._check_timer = QTimer(self)
        self._check_timer.setInterval(120)
        self._check_timer.timeout.connect(self._check_hover)
        self._check_timer.start()

        # 启动即开始闲置计时,到时间后进入睡觉姿态(闭眼)
        self.sleep_timer.start()

        # ChatWorker 引用
        self._chat_worker = None

        # 语音录制状态计时器
        self._recorder = None
        self._voice_worker = None
        self._voice_start_ts = 0.0
        self._voice_timer = QTimer(self)
        self._voice_timer.setInterval(500)
        self._voice_timer.timeout.connect(self._update_voice_timer)

    def _place_by_config(self) -> None:
        """根据 window_position 配置把宠物放到屏幕对应位置。"""
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        margin = 28
        w, h = self.width(), self.height()
        pos = str(self.config.get("window_position", "bottom-right"))
        if pos == "bottom-left":
            x, y = geo.left() + margin, geo.bottom() - h - margin
        elif pos == "top-right":
            x, y = geo.right() - w - margin, geo.top() + margin
        elif pos == "top-left":
            x, y = geo.left() + margin, geo.top() + margin
        elif pos == "center":
            x, y = geo.left() + (geo.width() - w) // 2, geo.top() + (geo.height() - h) // 2
        else:  # bottom-right
            x, y = geo.right() - w - margin, geo.bottom() - h - margin
        self.move(int(x), int(y))

    # ------- Live2D -------

    def _init_live2d(self):
        """创建透明 WebEngine 子窗口,加载 Live2D 页面。"""
        from PyQt5.QtWebEngineWidgets import QWebEngineView, QWebEngineSettings, QWebEnginePage

        class _Live2DPage(QWebEnginePage):
            def javaScriptConsoleMessage(self, level, message, line, source):
                try:
                    if "L2D" in message or int(level) >= 2:
                        print(f"[live2d] {message}", flush=True)
                except Exception:
                    pass

        model_dir = str(self.config.get("live2d_model_dir", "原神"))
        model_file = str(self.config.get("live2d_model_file", "Hu Tao.model3.json"))
        self._live2d_url = self._make_live2d_url(model_dir, model_file)
        web = QWebEngineView(self)
        page = _Live2DPage(web)
        web.setPage(page)
        web.setAttribute(Qt.WA_TranslucentBackground, True)
        web.setStyleSheet("background: transparent;")
        page.setBackgroundColor(Qt.transparent)
        page.settings().setAttribute(QWebEngineSettings.ShowScrollBars, False)
        web.setContextMenuPolicy(Qt.NoContextMenu)
        # 鼠标事件穿透给父窗口 AgentWindow 处理(拖拽/按钮圈)
        web.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        web.setGeometry(0, 0, self.width(), self.height())
        web.loadFinished.connect(self._on_live2d_load_finished)
        web.load(QUrl(self._live2d_url))
        self.web = web
        self._live2d_retries = 0
        self._live2d_ready_checks = 0
        QTimer.singleShot(9000, self._check_live2d_ready)

    @staticmethod
    def _make_live2d_url(model_dir: str, model_file: str) -> str:
        folder = Path(model_dir).name if model_dir else "原神"
        return (
            f"{API_URL}/static/live2d/index.html?model="
            f"/live2d-model/{quote(folder)}/{quote(model_file)}"
        )

    def _apply_live2d_skin(self, folder: str, model_file: str) -> None:
        """后端切换皮肤后由信号触发:更新配置并重载 Live2D 页面。"""
        self.config["live2d_model_dir"] = folder
        self.config["live2d_model_file"] = model_file
        self._live2d_url = self._make_live2d_url(folder, model_file)
        print(f"[live2d] switch skin -> {folder}/{model_file}", flush=True)
        if self.web is not None:
            self._live2d_retries = 0
            self._live2d_ready_checks = 0
            self.reload_live2d()

    def _on_live2d_load_finished(self, ok: bool) -> None:
        if ok:
            self._live2d_retries = 0
            QTimer.singleShot(9000, self._check_live2d_ready)
            return
        # 后端可能还未就绪,自动重试几次
        if getattr(self, "_live2d_retries", 0) < 12:
            self._live2d_retries = getattr(self, "_live2d_retries", 0) + 1
            QTimer.singleShot(1200, self.reload_live2d)

    def _check_live2d_ready(self) -> None:
        """页面加载完成但模型没渲染出来时,记录原因并自动重试。"""
        if self.web is None:
            return

        def _cb(value):
            print(f"[live2d] ready check: {value}", flush=True)
            try:
                import json as _json
                data = _json.loads(value) if isinstance(value, str) else {}
            except Exception:
                data = {}
            if not data.get("ready"):
                if getattr(self, "_live2d_ready_checks", 0) < 5:
                    self._live2d_ready_checks = getattr(self, "_live2d_ready_checks", 0) + 1
                    QTimer.singleShot(1500, self.reload_live2d)
                return
            self._live2d_ready_checks = 0

        self.web.page().runJavaScript(
            "JSON.stringify({ready: !!window.__ready, err: window.__error || ''})", 0, _cb
        )

    def reload_live2d(self) -> None:
        """后端就绪后重新加载 Live2D 页面。"""
        if self.web is not None and self._live2d_url:
            print(f"[live2d] reload {self._live2d_url}", flush=True)
            self.web.load(QUrl(self._live2d_url))
            QTimer.singleShot(9000, self._check_live2d_ready)

    def _set_pose(self, name: str) -> None:
        """切换宠物姿态/动作:normal / pat / sleep / think / happy。"""
        self._pose = name
        if name != "sleep" and hasattr(self, "sleep_timer"):
            self.sleep_timer.start()
        if self.web is not None:
            state = {
                "normal": "idle", "pat": "drag", "sleep": "sleep",
                "think": "thinking", "happy": "happy",
            }.get(name, "idle")
            self.web.page().runJavaScript(
                f"window.l2dSetState && window.l2dSetState('{state}');"
            )
        else:
            self._fallback_pix = {
                "normal": self.pix_normal, "pat": self.pix_pat, "sleep": self.pix_sleep,
            }.get(name, self.pix_normal)
        self.update()

    # ------- 浮现按钮圈 -------

    def _check_hover(self):
        # 把按钮栏画在 overlay 上:根据鼠标全局坐标算距离
        cursor = QCursor.pos()
        center_x = self.x() + self.width() / 2
        center_y = self.y() + self.height() / 2
        dist = math.hypot(cursor.x() - center_x, cursor.y() - center_y)

        near = dist <= self._hover_pixels + self.width() / 2

        # 鼠标在宠物附近移动 → 唤醒并重置闲置计时
        moved = self._last_cursor_pos is None or (cursor - self._last_cursor_pos).manhattanLength() >= 3
        self._last_cursor_pos = QPoint(cursor)
        if near and moved:
            if self._pose == "sleep":
                self._set_pose("normal")
            elif hasattr(self, "sleep_timer"):
                self.sleep_timer.start()

        if near and not self._buttons_visible:
            self._buttons_visible = True
            self._hover_action = None
            self.overlay.update()
        elif not near and self._buttons_visible:
            self._buttons_visible = False
            self._hover_action = None
            self.overlay.update()

        # 悬停到某个按钮时高亮并显示文字提示
        hovered = None
        if self._buttons_visible:
            local = self.mapFromGlobal(cursor)
            hovered = self._hit_action_raw(local.x(), local.y())
            if hovered != getattr(self, "_hover_action", None):
                self._hover_action = hovered
                self.overlay.update()

        # Live2D 视线跟随鼠标
        if self.web is not None and (near or dist < 600):
            nx = max(-1.0, min(1.0, (cursor.x() - center_x) / max(1.0, self.width() / 2)))
            ny = max(-1.0, min(1.0, (cursor.y() - center_y) / max(1.0, self.height() / 2)))
            lx, ly = self._last_look
            if abs(nx - lx) > 0.05 or abs(ny - ly) > 0.05:
                self._last_look = (nx, ny)
                self.web.page().runJavaScript(
                    f"window.l2dLook && window.l2dLook({nx:.3f}, {ny:.3f});"
                )

    def paintEvent(self, event):
        # Live2D 不可用时回退到静态帧
        if self.web is None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            if self._fallback_pix is not None and not self._fallback_pix.isNull():
                painter.drawPixmap(0, 0, self._fallback_pix)

    def _action_button_layout(self):
        """右侧竖向胶囊按钮栏:返回 [(key, icon, label, bx, by)] 及胶囊区域。"""
        btn_r = 22
        gap = 56
        cx = self.width() - 40
        cy = self.height() / 2
        n = len(self.ACTIONS)
        top_y = cy - (n - 1) * gap / 2
        items = []
        for i, (key, icon, label) in enumerate(self.ACTIONS):
            items.append((key, icon, label, cx, top_y + i * gap))
        pad_x, pad_y = 14, 18
        cap_rect = QRectF(
            cx - btn_r - pad_x,
            top_y - btn_r - pad_y,
            (btn_r + pad_x) * 2,
            (n - 1) * gap + (btn_r + pad_y) * 2,
        )
        return items, btn_r, cap_rect

    def _paint_action_buttons(self, painter: QPainter):
        items, btn_r, cap_rect = self._action_button_layout()
        hovered = getattr(self, "_hover_action", None)

        # 胶囊背景 + 柔和阴影
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 45))
        painter.drawRoundedRect(cap_rect.adjusted(2, 3, 2, 4), 30, 30)

        painter.setBrush(QColor(24, 26, 36, 210))
        painter.setPen(QPen(QColor(124, 140, 255, 80), 1.2))
        painter.drawRoundedRect(cap_rect, 30, 30)

        for key, icon, label, bx, by in items:
            is_hover = key == hovered
            if is_hover:
                painter.setBrush(QColor(124, 140, 255, 235))
                painter.setPen(QPen(QColor(180, 190, 255, 230), 1.2))
            else:
                painter.setBrush(QColor(255, 255, 255, 18))
                painter.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
            painter.drawEllipse(QPointF(bx, by), btn_r, btn_r)

            painter.setPen(QColor(245, 245, 250) if is_hover else QColor(220, 222, 235))
            painter.setFont(QFont("Segoe UI Emoji", 12))
            painter.drawText(QRectF(bx - btn_r, by - btn_r, btn_r * 2, btn_r * 2),
                             Qt.AlignCenter, icon)

            # 悬停时在按钮左侧显示名称提示
            if is_hover:
                tip_font = QFont("Microsoft YaHei UI", 9)
                painter.setFont(tip_font)
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(label) + 20
                th = 26.0
                tip = QRectF(bx - btn_r - 10 - tw, by - th / 2, tw, th)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(24, 26, 36, 230))
                painter.drawRoundedRect(tip, 13, 13)
                painter.setPen(QColor(240, 240, 250))
                painter.drawText(tip, Qt.AlignCenter, label)

    def _hit_action_raw(self, local_x: int, local_y: int) -> str | None:
        items, btn_r, _ = self._action_button_layout()
        for key, _, _, bx, by in items:
            if math.hypot(local_x - bx, local_y - by) <= btn_r:
                return key
        return None

    def _hit_action(self, local_x: int, local_y: int) -> str | None:
        """点击测试:返回 action key 或 None。"""
        if not self._buttons_visible:
            return None
        return self._hit_action_raw(local_x, local_y)

    # ------- 鼠标事件 -------

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return

        # 1. 浮现按钮圈点击
        action = self._hit_action(event.pos().x(), event.pos().y())
        if action == "type":
            self._open_chat_dialog()
            return
        elif action == "voice":
            # 按住说话:点一下启动录音,再点停止(简化 push-to-talk)
            self._toggle_voice()
            return
        elif action == "settings":
            if self._settings_win is not None:
                self._settings_win.show()
                self._settings_win.raise_()
                self._settings_win.activateWindow()
            return
        elif action == "close":
            QApplication.quit()
            return

        # 2. 拖拽形象
        self._set_pose("pat")
        self.bubble.hide()
        self.sleep_timer.stop()
        self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_offset and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        self._set_pose("normal")
        self._drag_offset = None
        self.sleep_timer.start()

    def _to_sleep(self):
        print("[pet] idle timeout -> sleep", flush=True)
        self._set_pose("sleep")

    # ------- 对话 -------

    def _open_chat_dialog(self):
        if self._pose == "sleep":
            self._set_pose("normal")
        if hasattr(self, "sleep_timer"):
            self.sleep_timer.start()
        dlg = ChatInputDialog(self)
        # 居中到宠物旁边
        dlg.adjustSize()
        dx = self.x() + self.width() / 2 - dlg.width() / 2
        dy = self.y() - dlg.height() - 10
        if dy < 0:
            dy = self.y() + self.height() + 10
        dlg.move(int(dx), int(dy))

        dlg.edit.setFocus()
        dlg.edit.selectAll()
        if dlg.exec_() == QDialog.Accepted:
            text = dlg.get_text()
            if text:
                self._send_chat(text)

    def _send_chat(self, text: str):
        # 先显示用户消息气泡
        self._show_bubble(f"你: {text}")

        # 思考姿势
        self._set_pose("think")

        self._chat_worker = ChatWorker(text, self)
        self._chat_worker.done.connect(self._on_chat_reply)
        self._chat_worker.start()

    def _on_chat_reply(self, reply: str):
        self._set_pose("happy")
        QTimer.singleShot(3000, lambda: self._set_pose("normal") if self._pose == "happy" else None)
        self._show_bubble(reply)

    # ------- 语音输入 -------

    def _toggle_voice(self):
        """点一下开始录,再点/再按快捷键停止(简化 push-to-talk)。"""
        try:
            from stt.recorder import PushToTalkRecorder
        except Exception as e:
            self._show_bubble(f"语音模块加载失败: {e}")
            return

        if self._recorder is None:
            self._recorder = PushToTalkRecorder()

        if self._recorder.is_running:
            # 停止录音 → 转写 → 发送
            self._voice_timer.stop()
            self.bubble.set_duration(self.config.get("bubble_duration", 8))
            self._show_bubble("语音识别中...")
            wav_path = self._recorder.stop()
            if not wav_path:
                err = self._recorder.error or "没录到声音,再说一次~"
                self._show_bubble(err)
                return
            model = self.config.get("stt_model", "tiny")
            lang = self.config.get("stt_language", "zh")
            engine = self.config.get("stt_engine", "sensevoice")
            model_dir = self.config.get("stt_model_dir", "")
            self._voice_worker = VoiceWorker(
                wav_path, self, model_name=model, language=lang,
                engine=engine, model_dir=model_dir,
            )
            self._voice_worker.done.connect(self._on_voice_result)
            self._voice_worker.start()
        else:
            self._recorder.start()
            if self._recorder.error:
                self._show_bubble(self._recorder.error)
                return
            self._voice_start_ts = time.time()
            # 录音提示常驻气泡
            self.bubble.set_duration(0)
            self._show_bubble("🎤 正在录音... 再点 🎤 或按 Ctrl+Shift+V 停止")
            self._voice_timer.start()

    def _update_voice_timer(self):
        if self._recorder is None or not self._recorder.is_running:
            self._voice_timer.stop()
            if self._recorder is not None and self._recorder.error:
                self.bubble.set_duration(self.config.get("bubble_duration", 8))
                self._show_bubble(self._recorder.error)
            return
        sec = int(time.time() - self._voice_start_ts)
        self._show_bubble(f"🎤 正在录音 {sec}s... 再点 🎤 或按 Ctrl+Shift+V 停止")

    def _on_voice_result(self, text: str):
        self.bubble.set_duration(self.config.get("bubble_duration", 8))
        if not text or not text.strip():
            self._show_bubble("没识别到内容,换个地方试试~")
            return
        if text.startswith("(语音识别失败"):
            self._show_bubble(text)
            return
        self._send_chat(text.strip())

    def _show_bubble(self, text: str):
        text = str(text or "").strip() or "…"
        self.bubble.setText(text)
        fm = self.bubble.fontMetrics()
        b = self.bubble
        margin = b.MARGIN
        tail = b.TAIL_H
        pad_w = b.PAD_LEFT + b.PAD_RIGHT
        pad_h = b.PAD_TOP + b.PAD_BOTTOM
        flags = Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop

        # 自适应宽度:短句收窄,长句自动加宽到上限,再按换行计算所需高度
        natural = fm.boundingRect(0, 0, 4000, 10000, Qt.TextWordWrap, text).width()
        min_text_w = 250
        max_text_w = 520
        text_w = max(min_text_w, min(max_text_w, natural + 6))

        # 用与绘制完全一致的宽度测量高度,避免裁切
        rect = fm.boundingRect(0, 0, int(text_w), 10000, flags, text)
        if rect.height() > 420 and text_w < max_text_w:
            text_w = max_text_w
            rect = fm.boundingRect(0, 0, int(text_w), 10000, flags, text)
        text_h = max(int(rect.height()), fm.height()) + fm.descent() + 4

        bubble_w = int(text_w + pad_w + margin * 2)
        bubble_h = int(text_h + pad_h + tail + margin * 2 + 4)
        self.bubble.resize(bubble_w, bubble_h)

        screen = QApplication.primaryScreen().availableGeometry()
        bx = self.x() + self.width() // 2 - self.bubble.width() // 2
        by = self.y() - self.bubble.height() + self.bubble.MARGIN
        tail_side = "bottom"

        if by < screen.top() + 4:
            by = self.y() + self.height() - self.bubble.MARGIN
            tail_side = "top"

        bx = max(screen.left() + 4, min(bx, screen.right() - self.bubble.width() - 4))
        by = max(screen.top() + 4, min(by, screen.bottom() - self.bubble.height() - 4))

        self.bubble.set_tail_side(tail_side)
        self.bubble.move(bx, by)
        self.bubble.show()
        self.bubble.raise_()
        self.bubble.show_bubble()


# ============== 全局快捷键 ==============

def setup_global_hotkeys(win: AgentWindow) -> None:
    """用 pynput 监听全局快捷键,唤起打字对话框 / 语音开关。"""
    try:
        from pynput import keyboard
    except ImportError:
        print("[hotkeys] pynput not installed, skipping", flush=True)
        return

    def on_type():
        # 切到主线程
        QApplication.postEvent(win, _HotkeyEvent("type"))

    def on_voice():
        QApplication.postEvent(win, _HotkeyEvent("voice"))

    # Ctrl+Shift+A: 打字
    # Ctrl+Shift+V: 开始/停止语音输入
    try:
        hotkey = keyboard.GlobalHotKeys({
            "<ctrl>+<shift>+a": on_type,
            "<ctrl>+<shift>+v": on_voice,
        })
        hotkey.start()
        print("[hotkeys] Ctrl+Shift+A → 打字框 | Ctrl+Shift+V → 语音输入", flush=True)
    except Exception as e:
        print(f"[hotkeys] failed: {e}", flush=True)


class _HotkeyEvent(QEvent):
    """自定义 Qt 事件:让 pynput 线程可以安全切回主线程。"""
    EVENT_TYPE = QEvent.Type(QEvent.registerEventType())

    def __init__(self, kind: str):
        super().__init__(self.EVENT_TYPE)
        self.kind = kind


# 为了让 postEvent 能被覆盖,给 AgentWindow 加自定义事件处理
_orig_event = AgentWindow.event


def _event_dispatch(self, event):
    if isinstance(event, _HotkeyEvent):
        if event.kind == "type":
            self._open_chat_dialog()
            return True
        if event.kind == "voice":
            self._toggle_voice()
            return True
    return _orig_event(self, event)


AgentWindow.event = _event_dispatch


# ============== main ==============

if __name__ == '__main__':
    from PyQt5.QtCore import QCoreApplication
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    win = AgentWindow()
    win.show()
    setup_global_hotkeys(win)
    print('[main] agent is running', flush=True)
    sys.exit(app.exec_())
