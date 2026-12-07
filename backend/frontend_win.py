import sys
import math
import asyncio
import yaml
from pathlib import Path

from PyQt5.QtWidgets import (QApplication, QLabel, QDialog, QVBoxLayout, QHBoxLayout,
                              QComboBox, QCheckBox, QPushButton, QFormLayout, QFrame,
                              QWidget)
from PyQt5.QtGui import (QPixmap, QPainter, QColor, QFont, QPen, QPainterPath,
                          QBrush, QLinearGradient, QPolygon, QIcon)
from PyQt5.QtCore import (Qt, QTimer, QThread, pyqtSignal, QPropertyAnimation,
                           QEasingCurve, QPoint, QRect, QRectF)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from perception.desktop import get_windows_near, capture_region
from agent.advisor import suggest


# ===== 语音开关：True = 强制静音（不调用任何 TTS）；False = 正常朗读 =====
AUDIO_MUTED = False


def load_config():
    cfg_path = Path(__file__).resolve().parent / "config.yaml"
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    cfg.setdefault("bubble_style", "white")
    cfg.setdefault("voice_enabled", False)
    cfg.setdefault("bubble_duration", 8)
    return cfg


def save_config(cfg: dict):
    cfg_path = Path(__file__).resolve().parent / "config.yaml"
    with open(cfg_path, "w", encoding="utf-8") as f:
        yaml.dump(cfg, f, allow_unicode=True, default_flow_style=False)


class AdvisorWorker(QThread):
    result = pyqtSignal(str)

    def __init__(self, context: dict, config: dict, parent=None):
        super().__init__(parent)
        self._ctx = context
        self._cfg = config

    def run(self):
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            advice = loop.run_until_complete(suggest(self._ctx, self._cfg))
            loop.close()
            self.result.emit(advice)
        except Exception as e:
            print(f"[advisor] error: {e}", flush=True)
            self.result.emit("")


class SpeechWorker(QThread):
    """用 Windows 自带 TTS（System.Speech）把文字念出来。

    注意：脚本用 -EncodedCommand（UTF-16LE + Base64）传给 PowerShell，
    不再写临时 .ps1 文件——Windows PowerShell 5.1 对无 BOM 的 UTF-8 脚本
    会按系统 ANSI(GBK) 解码，中文会变成乱码念不出来。
    同时优先挑选 zh-CN 语音包，保证中文念得标准。
    """

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._text = text

    def run(self):
        try:
            import base64
            import subprocess

            safe = (self._text or "").replace("'", "''").replace("\r\n", " ").replace("\n", " ")
            ps = (
                "Add-Type -AssemblyName System.Speech\n"
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
                "$s.Rate = 0\n"
                "$s.Volume = 100\n"
                "$zh = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh*' } | Select-Object -First 1\n"
                "if ($zh) { $s.SelectVoice($zh.VoiceInfo.Name) }\n"
                "$s.Speak('" + safe + "')\n"
            )
            encoded = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
            result = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-EncodedCommand", encoded],
                timeout=60,
                capture_output=True,
                creationflags=0x08000000,
            )
            if result.returncode != 0:
                print(f"[speech] rc={result.returncode} stderr: "
                      f"{result.stderr.decode('utf-8', errors='ignore')[:200]}", flush=True)
            else:
                print(f"[speech] said: {self._text}", flush=True)
        except Exception as e:
            print(f"[speech] error: {e}", flush=True)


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

    def set_style(self, name: str):
        if name in STYLES:
            self._style = name
            self.update()

    def set_duration(self, seconds: int):
        if seconds <= 0:
            self._hide_timer.stop()
        else:
            self._hide_timer.setInterval(seconds * 1000)

    def show_bubble(self):
        self._anim.stop()
        self._anim.start()
        if self._hide_timer.interval() > 0:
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


class SettingsDialog(QDialog):
    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("角色设置")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setMinimumWidth(300)
        self._cfg = dict(config)

        form = QFormLayout()

        self.style_combo = QComboBox()
        self.style_combo.addItem("简约白", "white")
        self.style_combo.addItem("深夜黑", "dark")
        self.style_combo.addItem("少女粉", "pink")
        idx = self.style_combo.findData(self._cfg.get("bubble_style", "white"))
        if idx >= 0:
            self.style_combo.setCurrentIndex(idx)
        form.addRow("气泡风格：", self.style_combo)

        self.voice_check = QCheckBox("开启语音朗读")
        self.voice_check.setChecked(False if AUDIO_MUTED else self._cfg.get("voice_enabled", False))
        self.voice_check.setEnabled(not AUDIO_MUTED)
        if AUDIO_MUTED:
            self.voice_check.setToolTip("当前被强制静音：frontend_win.py 中 AUDIO_MUTED = True")
        form.addRow("", self.voice_check)

        self.duration_combo = QComboBox()
        self.duration_combo.addItem("不自动消失", 0)
        for s in [4, 6, 8, 12, 20]:
            self.duration_combo.addItem(f"{s} 秒", s)
        cur = self._cfg.get("bubble_duration", 8)
        idx = self.duration_combo.findData(cur)
        if idx >= 0:
            self.duration_combo.setCurrentIndex(idx)
        form.addRow("气泡显示：", self.duration_combo)

        btn_row = QHBoxLayout()
        ok = QPushButton("确定")
        cancel = QPushButton("取消")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        btn_row.addStretch()
        btn_row.addWidget(ok)
        btn_row.addWidget(cancel)

        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addLayout(btn_row)

    def result_config(self) -> dict:
        self._cfg["bubble_style"] = self.style_combo.currentData()
        self._cfg["voice_enabled"] = self.voice_check.isChecked()
        self._cfg["bubble_duration"] = self.duration_combo.currentData()
        return self._cfg


class AgentWindow(QLabel):
    SCAN_RADIUS = 400
    SNAP_MARGIN = 150
    GEAR_SIZE = 44
    GEAR_MARGIN = 6

    def __init__(self):
        super().__init__()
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
        self.pix_shock = scale(str(assets / "frames" / "frame-shock.png"))
        self.setPixmap(self.pix_normal)

        self._drag_offset = None
        self._last_scan_key = None
        self._worker = None
        self._speech = None
        self._speaking = False

        self.config = load_config()
        cfg_base = self.config.get("llm_base_url", "")
        if "deepseek" not in cfg_base:
            self.config["llm_base_url"] = "https://api.deepseek.com/v1"
            self.config["llm_model"] = "deepseek-chat"

        self.bubble = BubbleLabel()
        self.bubble.set_style(self.config.get("bubble_style", "white"))
        self.bubble.set_duration(self.config.get("bubble_duration", 8))
        self.bubble.hide()

        self.sleep_timer = QTimer(self)
        self.sleep_timer.setSingleShot(True)
        self.sleep_timer.setInterval(6000)
        self.sleep_timer.timeout.connect(self._to_sleep)

        self.rescan_timer = QTimer(self)
        self.rescan_timer.setInterval(3000)
        self.rescan_timer.timeout.connect(self._scan)
        self.rescan_timer.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        gx = self.width() - self.GEAR_SIZE - self.GEAR_MARGIN
        gy = self.height() - self.GEAR_SIZE - self.GEAR_MARGIN
        cx = gx + self.GEAR_SIZE / 2
        cy = gy + self.GEAR_SIZE / 2
        outer_r = self.GEAR_SIZE / 2 - 2
        inner_r = outer_r * 0.45
        tooth_count = 8

        painter.setBrush(QColor(255, 255, 255, 210))
        painter.setPen(QPen(QColor(120, 120, 140, 200), 1.5))

        path = QPainterPath()
        for i in range(tooth_count * 2):
            angle = (i / (tooth_count * 2)) * 360
            r = outer_r if i % 2 == 0 else outer_r * 0.78
            rad = angle * 3.14159 / 180
            x = cx + r * math.cos(rad)
            y = cy + r * math.sin(rad)
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        path.closeSubpath()
        painter.drawPath(path)

        painter.setBrush(QColor(30, 30, 40))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPoint(int(cx), int(cy)), int(inner_r), int(inner_r))

    def _gear_rect(self) -> QRect:
        gx = self.width() - self.GEAR_SIZE - self.GEAR_MARGIN
        gy = self.height() - self.GEAR_SIZE - self.GEAR_MARGIN
        return QRect(gx, gy, self.GEAR_SIZE, self.GEAR_SIZE)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._gear_rect().contains(event.pos()):
            dlg = SettingsDialog(self.config, self)
            if dlg.exec_() == QDialog.Accepted:
                self.config = dlg.result_config()
                save_config(self.config)
                self.bubble.set_style(self.config.get("bubble_style", "white"))
                self.bubble.set_duration(self.config.get("bubble_duration", 8))
            return

        if event.button() == Qt.LeftButton:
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
        self._scan()

    def _to_sleep(self):
        self.setPixmap(self.pix_sleep)

    def _scan(self):
        center = self.rect().center()
        abs_x = self.x() + center.x()
        abs_y = self.y() + center.y()

        nearby = get_windows_near(abs_x, abs_y, self.SCAN_RADIUS)
        nearby = [w for w in nearby if w["category"] not in ("桌面", "未知")]

        if not nearby:
            self._last_scan_key = None
            return

        key = "|".join(f"{w['category']}:{w['title'][:20]}" for w in nearby[:3])
        if key == self._last_scan_key:
            return
        self._last_scan_key = key

        snap_left = max(0, self.x() - self.SNAP_MARGIN)
        snap_top = max(0, self.y() - self.SNAP_MARGIN)
        snap_right = self.x() + self.width() + self.SNAP_MARGIN
        snap_bottom = self.y() + self.height() + self.SNAP_MARGIN
        snap_w = snap_right - snap_left
        snap_h = snap_bottom - snap_top
        snap_b64 = capture_region(snap_left, snap_top, snap_w, snap_h)

        print(f"[scan] near={len(nearby)} snap={'ok' if snap_b64 else 'none'}", flush=True)
        for w in nearby[:5]:
            print(f"  - {w['category']}: {w['title']}", flush=True)

        self.setPixmap(self.pix_shock)

        context = {
            "nearby_windows": [
                {"category": w["category"], "title": w["title"]} for w in nearby[:6]
            ],
            "screenshot_b64": snap_b64,
        }

        self._worker = AdvisorWorker(context, self.config)
        self._worker.result.connect(self._on_advice)
        self._worker.start()

    def _on_advice(self, text: str):
        if not text:
            self.setPixmap(self.pix_normal)
            return

        print(f"[advisor] {text}", flush=True)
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
        self.setPixmap(self.pix_normal)
        self.sleep_timer.start()

        if self.config.get("voice_enabled", False) and not AUDIO_MUTED:
            if getattr(self, "_speaking", False):
                return  # 上一句还没念完，不叠着念
            self._speaking = True
            # 用 parent=self 保住线程对象，避免朗读中途被 GC 掉
            self._speech = SpeechWorker(text, self)
            self._speech.finished.connect(self._on_speech_finished)
            self._speech.start()

    def _on_speech_finished(self):
        self._speaking = False
        if self._speech is not None:
            self._speech.deleteLater()
            self._speech = None


if __name__ == '__main__':
    app = QApplication(sys.argv)
    win = AgentWindow()
    win.show()
    print('[main] agent is running', flush=True)
    sys.exit(app.exec_())