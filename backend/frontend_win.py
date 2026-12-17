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

from PyQt5.QtWidgets import (QApplication, QLabel, QLineEdit, QVBoxLayout, QHBoxLayout,
                              QPushButton, QDialog)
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
        "bg_top": QColor(255, 255, 255, 248),
        "bg_bot": QColor(240, 240, 245, 248),
        "border": QColor(180, 180, 195, 200),
        "text": QColor(40, 40, 50),
        "shadow": QColor(0, 0, 0, 25),
    },
    "dark": {
        "bg_top": QColor(55, 60, 75, 245),
        "bg_bot": QColor(40, 45, 60, 245),
        "border": QColor(100, 110, 130, 200),
        "text": QColor(240, 240, 245),
        "shadow": QColor(0, 0, 0, 60),
    },
    "pink": {
        "bg_top": QColor(255, 235, 240, 248),
        "bg_bot": QColor(255, 215, 225, 248),
        "border": QColor(230, 160, 180, 200),
        "text": QColor(120, 40, 60),
        "shadow": QColor(180, 80, 110, 30),
    },
}


class BubbleLabel(QLabel):
    TAIL_LEFT = 45
    TAIL_W = 24
    TAIL_H = 14
    MARGIN = 20

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFont(QFont("Microsoft YaHei UI", 11, QFont.Bold))
        self.setWordWrap(True)
        self.setMinimumWidth(320)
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

        shadow_path = QPainterPath()
        r = 18
        shadow_rect = self.rect().adjusted(self.MARGIN - 2, self.MARGIN - 2,
                                           -self.MARGIN + 2, -self.MARGIN - self.TAIL_H + 2)
        shadow_path.addRoundedRect(QRectF(shadow_rect), r + 2, r + 2)
        painter.setBrush(s["shadow"])
        painter.setPen(Qt.NoPen)
        painter.drawPath(shadow_path)

        path = QPainterPath()
        rect = self.rect().adjusted(self.MARGIN, self.MARGIN, -self.MARGIN, -self.MARGIN - self.TAIL_H)
        path.addRoundedRect(QRectF(rect), r, r)

        if self._tail_side == "bottom":
            tx = rect.left() + self.TAIL_LEFT
            ty = rect.bottom()
            path.moveTo(tx, ty)
            path.lineTo(tx + self.TAIL_W / 2, ty + self.TAIL_H)
            path.lineTo(tx + self.TAIL_W, ty)
            path.closeSubpath()
        elif self._tail_side == "top":
            tx = rect.left() + self.TAIL_LEFT
            ty = rect.top()
            path.moveTo(tx, ty)
            path.lineTo(tx + self.TAIL_W / 2, ty - self.TAIL_H)
            path.lineTo(tx + self.TAIL_W, ty)
            path.closeSubpath()

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, s["bg_top"])
        grad.setColorAt(1.0, s["bg_bot"])

        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(s["border"], 1.5))
        painter.drawPath(path)

        text_rect = rect.adjusted(18, 14, -18, -14)
        painter.setPen(s["text"])
        painter.drawText(text_rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, self.text())


# ============== 输入对话框 ==============

class ChatInputDialog(QDialog):
    """小型输入框,全局快捷键或点按钮唤起。"""

    QSS = """
    QDialog {
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1,
            stop:0 #20232c, stop:1 #161820);
        border: 1px solid #2e3142;
        border-radius: 10px;
    }
    QLineEdit {
        background: #0f1118;
        border: 1px solid #2e3142;
        border-radius: 6px;
        padding: 10px 14px;
        color: #e6e6ea;
        font-size: 14px;
        selection-background-color: #7c8cff;
    }
    QLineEdit:focus { border-color: #5a68cc; }
    QPushButton {
        background: #7c8cff; color: white; border: none;
        padding: 7px 18px; border-radius: 6px; font-weight: 600;
    }
    QPushButton:hover { background: #6a78e8; }
    QPushButton#cancel { background: transparent; border: 1px solid #2e3142; color: #9a9fb0; }
    QPushButton#cancel:hover { border-color: #e36b6b; color: #e36b6b; }
    QLabel#hint { color: #6a6e80; font-size: 11px; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("和 Agent 说话")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setMinimumWidth(460)
        self.setWindowModality(Qt.ApplicationModal)
        self.setStyleSheet(self.QSS)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)

        # 标题
        title = QLabel("💬  打字告诉我你想做什么")
        title.setStyleSheet("color: #e6e6ea; font-size: 13px; font-weight: 600;")
        layout.addWidget(title)

        # 输入框
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText("Enter 发送  |  Esc 取消")
        self.edit.setFont(QFont("Microsoft YaHei UI", 13))
        layout.addWidget(self.edit)

        # 按钮行(必须先建 ok_btn,才能 textChanged 里引用)
        btn_row = QHBoxLayout()
        hint = QLabel("Ctrl+Shift+A 全局唤起")
        hint.setObjectName("hint")
        btn_row.addWidget(hint)
        btn_row.addStretch()

        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.ok_btn = QPushButton("发送")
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

    def keyPressEvent(self, event):
        # Esc 取消(虽然 QDialog 默认就有,确保一下)
        if event.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)


# ============== 宠物窗口 ==============

class AgentWindow(QLabel):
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

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - 400, screen.bottom() - 400)

        scale = lambda p: QPixmap(p).scaled(360, 360, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        assets = Path(__file__).resolve().parent.parent / "frontend" / "assets"
        self.pix_normal = scale(str(assets / "character.png"))
        self.pix_pat = scale(str(assets / "frames" / "frame-pat.png"))
        self.pix_sleep = scale(str(assets / "frames" / "frame-sleep.png"))
        self.setPixmap(self.pix_normal)

        self._drag_offset = None

        self.config = load_config()

        self.bubble = BubbleLabel()
        self.bubble.set_style(self.config.get("bubble_style", "white"))
        self.bubble.set_duration(self.config.get("bubble_duration", 8))
        self.bubble.hide()

        self.sleep_timer = QTimer(self)
        self.sleep_timer.setSingleShot(True)
        self.sleep_timer.setInterval(6000)
        self.sleep_timer.timeout.connect(self._to_sleep)

        # 鼠标靠近检测(用全局坐标轮询)
        self._hover_pixels = self.config.get("hover_pixels", 80)
        self._buttons_visible = False
        self._check_timer = QTimer(self)
        self._check_timer.setInterval(120)
        self._check_timer.timeout.connect(self._check_hover)
        self._check_timer.start()

        # ChatWorker 引用
        self._chat_worker = None

        # 语音录制状态计时器
        self._recorder = None
        self._voice_worker = None
        self._voice_start_ts = 0.0
        self._voice_timer = QTimer(self)
        self._voice_timer.setInterval(500)
        self._voice_timer.timeout.connect(self._update_voice_timer)

    # ------- 浮现按钮圈 -------

    def _check_hover(self):
        # 把按钮圈画在 self 上:根据鼠标全局坐标算距离
        cursor = QCursor.pos()
        center_x = self.x() + self.width() / 2
        center_y = self.y() + self.height() / 2
        dist = math.hypot(cursor.x() - center_x, cursor.y() - center_y)

        near = dist <= self._hover_pixels + self.width() / 2
        if near and not self._buttons_visible:
            self._buttons_visible = True
            self.update()
        elif not near and self._buttons_visible:
            self._buttons_visible = False
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # 浮现按钮圈(鼠标靠近时)
        if self._buttons_visible:
            self._paint_action_buttons(painter)

    def _paint_action_buttons(self, painter: QPainter):
        cx = self.width() / 2
        cy = self.height() / 2
        ring_r = 140  # 按钮圈半径
        btn_r = 28    # 按钮半径

        n = len(self.ACTIONS)
        for i, (key, icon, label) in enumerate(self.ACTIONS):
            angle = -math.pi / 2 + (i / n) * 2 * math.pi
            bx = cx + ring_r * math.cos(angle)
            by = cy + ring_r * math.sin(angle)

            # 按钮圆
            painter.setBrush(QColor(30, 32, 42, 230))
            painter.setPen(QPen(QColor(124, 140, 255, 200), 1.5))
            painter.drawEllipse(QPointF(bx, by), btn_r, btn_r)

            # 图标
            painter.setPen(QColor(230, 230, 240))
            painter.setFont(QFont("Segoe UI Emoji", 14))
            painter.drawText(QRectF(bx - btn_r, by - btn_r, btn_r * 2, btn_r * 2),
                             Qt.AlignCenter, icon)

    def _hit_action(self, local_x: int, local_y: int) -> str | None:
        """点击测试:返回 action key 或 None。"""
        if not self._buttons_visible:
            return None
        cx = self.width() / 2
        cy = self.height() / 2
        ring_r = 140
        btn_r = 28
        n = len(self.ACTIONS)
        for i, (key, _, _) in enumerate(self.ACTIONS):
            angle = -math.pi / 2 + (i / n) * 2 * math.pi
            bx = cx + ring_r * math.cos(angle)
            by = cy + ring_r * math.sin(angle)
            if math.hypot(local_x - bx, local_y - by) <= btn_r:
                return key
        return None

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
        self.setPixmap(self.pix_pat)
        self.bubble.hide()
        self.sleep_timer.stop()
        self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_offset and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        self.setPixmap(self.pix_normal)
        self._drag_offset = None
        self.sleep_timer.start()

    def _to_sleep(self):
        self.setPixmap(self.pix_sleep)

    # ------- 对话 -------

    def _open_chat_dialog(self):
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

        # 打字姿势
        self.setPixmap(self.pix_pat)

        self._chat_worker = ChatWorker(text, self)
        self._chat_worker.done.connect(self._on_chat_reply)
        self._chat_worker.start()

    def _on_chat_reply(self, reply: str):
        self.setPixmap(self.pix_normal)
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
        self.bubble.setText(text)
        fm = self.bubble.fontMetrics()
        inner_w = self.bubble.minimumWidth() - self.bubble.MARGIN * 2 - 36
        text_rect = fm.boundingRect(0, 0, inner_w, 0, Qt.TextWordWrap, text)
        bubble_w = self.bubble.minimumWidth()
        bubble_h = text_rect.height() + self.bubble.MARGIN * 2 + self.bubble.TAIL_H + 28
        self.bubble.resize(bubble_w, bubble_h)

        screen = QApplication.primaryScreen().availableGeometry()
        bx = self.x() + self.width() // 2 - self.bubble.width() // 2
        by = self.y() - self.bubble.height() + self.bubble.MARGIN
        tail_side = "bottom"

        if bx < screen.left() + 4:
            bx = screen.left() + 4
        if bx + self.bubble.width() > screen.right() - 4:
            bx = screen.right() - self.bubble.width() - 4
        if by < screen.top() + 4:
            by = self.y() + self.height() - self.bubble.MARGIN
            tail_side = "top"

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
    app = QApplication(sys.argv)
    win = AgentWindow()
    win.show()
    setup_global_hotkeys(win)
    print('[main] agent is running', flush=True)
    sys.exit(app.exec_())
