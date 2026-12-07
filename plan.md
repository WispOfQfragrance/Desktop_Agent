# AI 动漫形象桌面助手 · 实现计划书

> 本计划书面向 AI 编码代理，目标是在现有手势识别能力基础上，实现一个桌面常驻的动漫形象 AI 助手：用户通过手势光标捏合点击形象将其唤醒，形象即时给出任务选项，用户用手势选择后由 LLM 规划并执行桌面任务。计划书包含架构、模块、接口协议、状态机、配置、开发阶段与验收标准，可直接作为编码规格使用。

---

## 1. 项目概述

### 1.1 目标

构建一个跨平台（优先 Windows）桌面应用：

- 桌面常驻一个透明置顶的 Live2D 动漫形象，具备待机、唤醒、思考、工作、完成等动画状态。
- 用户通过摄像头手势控制系统光标；捏合点击形象即可唤醒。
- 唤醒后 200ms 内显示 3–5 个任务选项（先本地快捷项，后异步 LLM 个性化项）。
- 用户用手势光标悬停选项、捏合确认。
- 选中后由 LLM 生成 JSON 任务计划，执行器调用桌面工具完成操作，形象同步播放工作动画。
- 再次点击形象可打断/召回。

### 1.2 MVP 范围

- 平台：Windows 10/11。
- 命中检测：形象屏幕包围盒矩形判定（后续可扩展像素级/轮廓级）。
- 菜单：DOM 径向菜单，前端负责选项命中。
- LLM：OpenAI 兼容 API，可配置关闭；关闭时仅使用本地快捷项与硬编码宏。
- 语音：MVP 不做 TTS，仅气泡文字；预留接口。

### 1.3 非目标

- 不实现多用户、多手同时操作。
- 不实现复杂的自然语言对话，任务入口以菜单选择为主。
- 不实现 Linux/Wayland 下的透明窗口兼容。

---

## 2. 技术栈与依赖

### 2.1 后端（Python）

| 依赖 | 用途 |
|---|---|
| Python 3.10+ | 运行时 |
| `mediapipe` | 手部 21 关键点检测 |
| `opencv-python` | 摄像头采集与预览 |
| `numpy` | 坐标计算 |
| `pyautogui` | 系统光标移动、点击、按键 |
| `websockets` | 本地 WebSocket 服务 |
| `pyyaml` | 配置文件 |
| `httpx` | 异步调用 LLM API |
| `screeninfo`（可选） | 多显示器尺寸 |

### 2.2 前端（Electron）

| 依赖 | 用途 |
|---|---|
| `electron` | 透明置顶窗口、主进程 |
| `pixi.js` | Live2D 渲染底层 |
| `pixi-live2d-display` | Live2D Cubism 4 模型加载与动画 |
| Live2D Cubism Core | 手动放置 `live2dcubismcore.min.js` |

### 2.3 通信

- 本地 WebSocket，默认端口 `8765`。
- Python 作为 WS 服务端，Electron 作为客户端。
- 消息格式：JSON 文本帧，单条消息一个 JSON 对象，含 `type` 字段。

---

## 3. 系统架构

```text
┌─────────────────────────────────────────────────────────────┐
│                        Electron 前端                         │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │ Live2D 渲染  │  │ 径向菜单 DOM │  │ 透明窗口/点击穿透控制 │  │
│  └─────────────┘  └─────────────┘  └─────────────────────┘  │
│         ▲                ▲                    │              │
│         │ WebSocket JSON │                    │ 屏幕坐标      │
└─────────┼────────────────┼────────────────────┼──────────────┘
          │                │                    ▼
┌─────────┴────────────────┴──────────────────────────────────┐
│                        Python 后端                           │
│  ┌──────────┐  ┌──────────────┐  ┌───────────────────────┐  │
│  │ 摄像头/   │→ │ 手势状态机    │→ │ 编排器 Orchestrator    │  │
│  │ MediaPipe│  │ 点击/命中检测 │  │ 状态权威 / 消息分发     │  │
│  └──────────┘  └──────────────┘  └───────────┬───────────┘  │
│                                               │              │
│  ┌──────────────┐  ┌──────────────┐  ┌───────▼───────────┐  │
│  │ 快捷选项规则  │  │ LLM 选项生成  │  │ 规划器 + 执行器     │  │
│  └──────────────┘  └──────────────┘  │ 工具集 Tools        │  │
│                                       └───────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```

**职责边界**：

- Python 是**状态权威**，维护 `DORMANT/WAKING/MENU/PLANNING/EXECUTING/DONE/ERROR`。
- 前端只负责渲染与前端侧命中（菜单选项、窗口点击穿透），通过消息驱动状态变化。
- 手势光标移动始终由 Python 调用 PyAutoGUI 完成；前端不直接移动系统光标。

---

## 4. 目录结构

```text
gesture-companion/
├── backend/
│   ├── main.py                     # 入口：启动摄像头、WS 服务、编排器
│   ├── config.yaml                 # 用户配置
│   ├── requirements.txt
│   ├── perception/
│   │   ├── camera.py               # 摄像头采集线程
│   │   ├── hand_tracker.py         # MediaPipe 封装，输出关键点
│   │   └── gesture_state.py        # 平滑、捏合检测、点击事件生成
│   ├── agent/
│   │   ├── orchestrator.py         # 状态机、消息分发、生命周期
│   │   ├── quick_options.py        # 本地规则生成快捷选项
│   │   ├── llm_options.py          # 异步 LLM 个性化选项
│   │   ├── planner.py              # LLM 生成 JSON 计划
│   │   ├── executor.py             # 逐步执行计划
│   │   └── tools.py                # 工具集实现
│   ├── comm/
│   │   └── ws_server.py            # WebSocket 服务端
│   └── utils/
│       ├── screen.py               # 屏幕尺寸/DPI 换算
│       └── logger.py
├── frontend/
│   ├── package.json
│   ├── main.js                     # Electron 主进程：窗口、穿透、IPC
│   ├── preload.js                  # 暴露 IPC 与 WS 连接
│   ├── renderer/
│   │   ├── index.html
│   │   ├── app.js                  # WS 客户端、状态渲染入口
│   │   ├── live2d.js               # Live2D 加载与动画状态
│   │   ├── menu.js                 # 径向菜单布局与命中
│   │   └── style.css
│   └── assets/
│       ├── live2d/                 # 用户放置模型目录
│       │   └── <model>/
│       │       ├── *.model3.json
│       │       └── ...
│       └── lib/
│           └── live2dcubismcore.min.js
└── README.md
```

---

## 5. 通信协议

### 5.1 通用约定

- 所有坐标均为**屏幕物理像素坐标**，原点左上角。
- 前端启动后发送 `ready`，并定期（每 2s 或窗口移动时）发送 `hit_area`。
- Python 收到 `ready` 后开始推送 `state` 与 `cursor`。

### 5.2 Python → Electron

| `type` | 字段 | 说明 |
|---|---|---|
| `state` | `value`: `DORMANT`/`WAKING`/`MENU`/`PLANNING`/`EXECUTING`/`DONE`/`ERROR` | 状态切换 |
| `cursor` | `x`, `y` | 手势光标屏幕坐标，用于视线跟随与菜单高亮 |
| `menu` | `source`: `quick`/`llm`，`options`: `[{id,label}]` | 菜单选项内容；前端负责布局 |
| `click` | `x`, `y` | 捏合点击事件；前端在 `MENU` 状态下做选项命中 |
| `step` | `index`, `total`, `label` | 执行进度 |
| `bubble` | `text` | 形象气泡文字 |
| `speak` | `text` | 预留 TTS |
| `error` | `message` | 错误提示 |

### 5.3 Electron → Python

| `type` | 字段 | 说明 |
|---|---|---|
| `ready` | — | 前端就绪 |
| `hit_area` | `rect: {x,y,w,h}` | 形象在屏幕上的包围盒（含窗口位置与缩放） |
| `menu_selected` | `optionId`, `label` | 用户选中菜单项 |
| `menu_cancelled` | — | 点击空白/超时取消 |
| `interrupt` | — | 用户点击形象打断执行 |

### 5.4 关键时序

```text
用户捏合点击形象
  → Python 命中 hit_area，发 state:WAKING
  → 前端播放唤醒动画
  → Python 立即发 menu{source:"quick"}（<100ms）
  → Python 异步请求 LLM，返回后发 menu{source:"llm"} 替换
  → 用户移动手势，Python 持续发 cursor
  → 用户捏合，Python 发 click{x,y}
  → 前端在 MENU 状态命中选项，发 menu_selected
  → Python 发 state:PLANNING，调用规划器
  → 执行器逐步执行，每步发 step + state:EXECUTING
  → 完成发 state:DONE，1.5s 后 state:DORMANT
```

---

## 6. 模块详细设计

### 6.1 感知层：摄像头与手部追踪

**`camera.py`**

- 使用 `cv2.VideoCapture(config.camera_index)`，分辨率 640×480，30fps。
- 在独立线程中读取帧，放入 `queue.Queue(maxsize=1)`，避免阻塞。
- 可选：本地预览窗口，配置 `show_preview`。

**`hand_tracker.py`**

- 封装 `mediapipe.solutions.hands.Hands`：
  - `max_num_hands=1`
  - `min_detection_confidence=0.7`
  - `min_tracking_confidence=0.7`
- 输入 BGR 帧，输出 `HandResult`：
  ```python
  @dataclass
  class HandResult:
      detected: bool
      landmarks: list[tuple[float, float, float]]  # 归一化 0-1，21 点
      handedness: str
  ```
- 关键点索引：拇指尖 4，食指尖 8，中指 12，无名指 16，小指 20，掌心 9。

**`gesture_state.py`**

职责：平滑、捏合检测、点击事件生成、光标控制。

```python
class GestureState:
    def __init__(self, config, screen_size):
        self.smooth_alpha = config["smooth_alpha"]          # 默认 0.25
        self.pinch_threshold = config["pinch_threshold"]    # 默认 0.04 归一化
        self.click_cooldown_ms = config["click_cooldown_ms"] # 默认 400
        self.sm_x, self.sm_y = None, None
        self.prev_pinching = False
        self.last_click_ts = 0

    def update(self, hand: HandResult) -> Optional[GestureEvent]:
        """返回 None 或 GestureEvent(type="move"|"click", x, y, pinching)"""
```

实现要点：

1. 光标位置：取食指尖 `landmarks[8]`，映射到屏幕坐标：
   ```python
   tx = int(landmarks[8].x * screen_w)
   ty = int(landmarks[8].y * screen_h)
   ```
2. EMA 平滑：
   ```python
   if self.sm_x is None: self.sm_x, self.sm_y = tx, ty
   else:
       self.sm_x += self.smooth_alpha * (tx - self.sm_x)
       self.sm_y += self.smooth_alpha * (ty - self.sm_y)
   ```
3. 捏合距离：`d = hypot(lm[4].x - lm[8].x, lm[4].y - lm[8].y)`。
4. 点击判定：`d < pinch_threshold` 且 `prev_pinching == False`，且距上次点击 > `click_cooldown_ms`。
5. 点击发生时发送 `GestureEvent(type="click", x=int(sm_x), y=int(sm_y))`。
6. 移动时调用 `pyautogui.moveTo(int(sm_x), int(sm_y))`（可配置 `control_cursor: true/false`）。
7. 手部丢失超过 500ms 时重置平滑状态，避免下次出现跳变。

**命中检测**：在 `orchestrator.py` 中，收到点击事件且状态为 `DORMANT` 时，判断 `(x,y)` 是否在最新 `hit_area` 矩形内。是则进入唤醒流程；否则忽略或透传给前端（状态为 `MENU` 时发 `click` 给前端）。

### 6.2 编排器与状态机

**`orchestrator.py`**

```python
class Orchestrator:
    def __init__(self, ws_server, config):
        self.state = "DORMANT"
        self.hit_area = None
        self.pending_options = []

    async def on_gesture_event(self, event): ...
    async def on_ws_message(self, msg): ...
    async def set_state(self, new_state): 
        self.state = new_state
        await self.ws.send({"type": "state", "value": new_state})
```

状态转换规则：

| 当前 | 事件 | 下一状态 | 动作 |
|---|---|---|---|
| DORMANT | 点击命中 hit_area | WAKING | 发 state:WAKING；启动唤醒流程 |
| WAKING | 快捷菜单已生成 | MENU | 发 menu quick；异步 LLM |
| MENU | 收到 menu_selected | PLANNING | 发 state:PLANNING；调用规划器 |
| MENU | menu_cancelled / 10s 超时 | DORMANT | 隐藏菜单；发 state:DORMANT |
| MENU | 点击命中形象 | DORMANT | 收起菜单 |
| PLANNING | 计划就绪 | EXECUTING | 发 state:EXECUTING；执行器运行 |
| PLANNING | 规划失败/超时 5s | DORMANT | 发 error；发 state:DORMANT |
| EXECUTING | 全部步骤完成 | DONE | 发 state:DONE；1.5s 后 DORMANT |
| EXECUTING | 执行失败 | ERROR | 发 error；2s 后 DORMANT |
| EXECUTING | 点击命中形象/interrupt | DORMANT | 终止执行；发 state:DORMANT |
| 任意 | 收到 hit_area | 不变 | 更新 self.hit_area |

**唤醒流程**：

```python
async def wake(self):
    await self.set_state("WAKING")
    quick = quick_options.generate(self.context())
    self.pending_options = quick
    await self.ws.send({"type": "menu", "source": "quick", "options": quick})
    await self.set_state("MENU")
    asyncio.create_task(self._load_llm_options())

async def _load_llm_options(self):
    try:
        opts = await llm_options.generate(self.context(), timeout=3.0)
        if opts and self.state == "MENU":
            self.pending_options = opts
            await self.ws.send({"type": "menu", "source": "llm", "options": opts})
    except Exception as e:
        logger.warning("LLM options failed: %s", e)
```

### 6.3 快捷选项规则

**`quick_options.py`**

```python
def generate(ctx: dict) -> list[dict]:
    """返回 [{id,label}]，最多 4 项，必须 <100ms。"""
```

上下文 `ctx`：

```python
{
  "active_window": "Code",          # 通过 pygetwindow 获取，失败则空
  "time": "14:30",
  "cursor": {"x": 1200, "y": 600},
  "recent_actions": []              # MVP 可空
}
```

规则示例：

```python
opts = []
win = ctx["active_window"].lower()
if "code" in win or "vscode" in win:
    opts += [{"id": "explain_file", "label": "解释当前文件"},
             {"id": "run_tests", "label": "运行测试"},
             {"id": "tidy_todos", "label": "整理 TODO"}]
if "chrome" in win or "edge" in win or "firefox" in win:
    opts += [{"id": "summarize_page", "label": "总结当前页面"},
             {"id": "extract_table", "label": "提取表格"}]
opts += [{"id": "today_schedule", "label": "打开今日日程"},
         {"id": "chat", "label": "随便聊聊"}]
return opts[:4]
```

每个 `id` 需在 `planner.py` 中有对应的**硬编码宏**作为 LLM 不可用时的回退。

### 6.4 LLM 选项生成

**`llm_options.py`**

- 使用 `httpx.AsyncClient` 调用 OpenAI 兼容 `/v1/chat/completions`。
- 超时 3s，失败静默返回空列表。
- 系统提示：

```text
你是桌面助手的选项生成器。根据上下文生成 3-5 个用户可能想执行的任务选项。
只输出 JSON：{"options":[{"id":"短英文id","label":"中文选项"}]}
不要输出解释、Markdown 或多余文字。
```

- 用户消息：`json.dumps(ctx, ensure_ascii=False)`。
- 解析时先 `json.loads`，失败则用正则提取第一个 `{...}` 再解析；仍失败返回空。
- 对 `label` 长度限制 12 个中文字符，`id` 限制 `[a-z0-9_]{1,32}`。

### 6.5 规划器

**`planner.py`**

- 输入：`intent_label: str`、`ctx: dict`。
- 输出：`list[dict]`，每个 `{tool, args}`，最多 5 步。
- 超时 5s；失败返回 `None`。
- 若 `config.llm_enabled == false`，直接使用 `MACROS[intent_id]` 返回硬编码计划。

系统提示：

```text
你是桌面任务规划器。根据用户意图和上下文，输出一个 JSON 数组作为执行计划。
每个元素格式：{"tool":"工具名","args":{...}}。最多 5 步。
可用工具：
- move_cursor: {"x":int,"y":int}
- click_at: {"x":int,"y":int}
- type_text: {"text":str}
- press_keys: {"keys":[str,...]}
- open_app: {"name":str}
- wait: {"ms":int}
- bubble: {"text":str}
只输出 JSON 数组，不要输出解释或 Markdown。
```

用户消息：

```json
{"intent": "解释当前文件", "context": {"active_window": "Code", "cursor": {"x":1200,"y":600}}}
```

硬编码宏示例：

```python
MACROS = {
  "explain_file": [
    {"tool": "press_keys", "args": {"keys": ["ctrl", "shift", "p"]}},
    {"tool": "type_text", "args": {"text": "Explain this file"}},
    {"tool": "press_keys", "args": {"keys": ["enter"]}},
  ],
  "run_tests": [
    {"tool": "press_keys", "args": {"keys": ["ctrl", "`"]}},
    {"tool": "type_text", "args": {"text": "pytest -q"}},
    {"tool": "press_keys", "args": {"keys": ["enter"]}},
  ],
}
```

### 6.6 执行器与工具集

**`tools.py`**

每个工具为 `async def tool_xxx(args) -> bool`，失败抛异常或返回 `False`。

| 工具 | 实现 | 安全级别 |
|---|---|---|
| `move_cursor` | `pyautogui.moveTo(x,y,duration=0.2)` | 安全 |
| `click_at` | `pyautogui.click(x,y)` | 安全 |
| `type_text` | `pyautogui.typewrite(text, interval=0.02)` | 需确认（配置） |
| `press_keys` | `pyautogui.hotkey(*keys)` | 需确认（配置） |
| `open_app` | `subprocess.Popen([name], shell=True)` | 需确认 |
| `wait` | `asyncio.sleep(ms/1000)` | 安全 |
| `bubble` | 发 `{type:"bubble", text}` | 安全 |

**`executor.py`**

```python
async def execute(plan, ws, config) -> bool:
    for i, step in enumerate(plan):
        await ws.send({"type":"step","index":i+1,"total":len(plan),"label":step["tool"]})
        if step["tool"] in config["confirm_tools"] and config["confirm_enabled"]:
            # MVP：跳过确认，记录日志；完整版可发确认请求
            pass
        ok = await TOOL_MAP[step["tool"]](step["args"])
        if not ok:
            return False
        await asyncio.sleep(config["step_interval_ms"] / 1000)
    return True
```

**安全边界**：`confirm_tools` 默认包含 `type_text`、`press_keys`、`open_app`。MVP 可配置 `confirm_enabled: false` 以简化，但代码需保留分支。涉及删除/关闭窗口的工具不加入工具集。

### 6.7 WebSocket 服务

**`ws_server.py`**

- 使用 `websockets.serve(handler, "127.0.0.1", config["ws_port"])`。
- 维护单个客户端连接 `self.client`；新连接替换旧连接。
- `send(msg: dict)`：若客户端存在则 `await client.send(json.dumps(msg))`，异常时置空。
- 接收循环：解析 JSON，交给 `orchestrator.on_ws_message(msg)`。

### 6.8 前端：Electron 透明窗口

**`main.js`**

```javascript
const win = new BrowserWindow({
  width: 400, height: 600,
  transparent: true,
  frame: false,
  alwaysOnTop: true,
  skipTaskbar: true,
  hasShadow: false,
  resizable: false,
  webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true }
});
win.setAlwaysOnTop(true, 'screen-saver');
win.setIgnoreMouseEvents(true, { forward: true });
```

- 默认全窗口点击穿透；渲染进程检测鼠标是否在形象/菜单上，通过 IPC 切换穿透：
  ```javascript
  ipcMain.on('set-ignore-mouse', (_, ignore) => {
    win.setIgnoreMouseEvents(ignore, { forward: true });
  });
  ```
- 窗口位置默认右下角，可通过配置 `window_position` 调整。
- 定时（2s）或窗口移动时，渲染进程计算形象屏幕包围盒，经 IPC 转发给 WS：
  ```javascript
  ipcMain.on('hit-area', (_, rect) => wsSend({ type: 'hit_area', rect }));
  ```
- 主进程不直接处理 WS，WS 连接放在渲染进程或 preload 中。推荐渲染进程用原生 `WebSocket` 连接 `ws://127.0.0.1:8765`。

**`preload.js`**：暴露 `window.api = { onWsMessage, sendWs, setIgnoreMouse, getWindowBounds }`。

### 6.9 前端：Live2D 与动画状态

**`live2d.js`**

- 加载 `live2dcubismcore.min.js`，初始化 PIXI Application（透明背景）。
- 使用 `pixi-live2d-display` 的 `Live2DModel.from(model3JsonPath)`。
- 模型缩放适配窗口，底部对齐。
- 动画状态映射：

| 状态 | 表现 |
|---|---|
| DORMANT | 呼吸、眨眼；每 8–15s 随机待机动作 |
| HOVER | 视线看向光标，轻微前倾 |
| WAKING | 播放一次唤醒动作（抬头/挥手），若模型无对应 motion 则用缩放弹跳替代 |
| MENU | 侧头，视线跟随光标 |
| PLANNING | 播放“思考”动作或显示气泡“让我想想…” |
| EXECUTING | 点头/打字小动作；显示进度环 |
| DONE | 微笑/点头，1.5s 后恢复 |
| ERROR | 摊手/摇头，2s 后恢复 |

- 视线跟随：`model.focus(x, y)`，坐标由 `cursor` 消息换算到窗口内坐标。
- 无对应 motion 时，用 `model.scale` 或 `model.position` 的 tween 兜底，保证状态可感知。

### 6.10 前端：径向菜单

**`menu.js`**

- 收到 `menu` 消息后，在形象周围布局选项。布局算法：
  - 以形象中心为圆心，半径 `R = 120px`。
  - `N` 个选项均匀分布在圆弧上（优先右半侧，避免超出屏幕）。
  - 每个选项为 `div.option`，包含 `data-option-id` 和 `data-label`。
- 菜单显示时，主进程需关闭点击穿透（菜单区域不可穿透），菜单隐藏后恢复。
- 收到 `cursor` 消息时，计算光标在窗口内坐标，判断落在哪个选项矩形内，添加 `.highlight` 类。使用 `getBoundingClientRect()`。
- 收到 `click` 消息且当前状态为 `MENU` 时，根据点击坐标做 `document.elementFromPoint` 或遍历选项矩形，命中则 `sendWs({type:'menu_selected', optionId, label})`；未命中则 `sendWs({type:'menu_cancelled'})`。
- 10s 无操作自动 `menu_cancelled`。
- 收到 `state:PLANNING/EXECUTING/DONE/DORMANT` 时隐藏菜单。

### 6.11 前端：点击穿透与命中区域同步

- 渲染进程监听 `mousemove`，判断鼠标是否在形象 canvas 的非透明像素或菜单 DOM 上；是则 `setIgnoreMouse(false)`，否则 `true`。
- 形象包围盒计算：
  ```javascript
  const rect = model.getBounds(); // PIXI 全局坐标
  const winPos = await getWindowBounds(); // 主进程返回窗口屏幕位置
  const hitArea = {
    x: winPos.x + rect.x,
    y: winPos.y + rect.y,
    w: rect.width,
    h: rect.height
  };
  sendWs({ type: 'hit_area', rect: hitArea });
  ```
- 窗口移动、模型缩放、状态切换后重新计算并发送。MVP 可每 2s 定时发送。

---

## 7. 配置文件

**`backend/config.yaml`**

```yaml
camera_index: 0
show_preview: false

smooth_alpha: 0.25
pinch_threshold: 0.04
click_cooldown_ms: 400
hand_lost_reset_ms: 500
control_cursor: true

ws_port: 8765

llm_enabled: true
llm_base_url: "https://api.openai.com/v1"
llm_api_key: "sk-..."
llm_model: "gpt-4o-mini"
llm_options_timeout_s: 3.0
llm_planner_timeout_s: 5.0

step_interval_ms: 350
confirm_enabled: false
confirm_tools: ["type_text", "press_keys", "open_app"]

menu_timeout_s: 10
wake_animation_ms: 600
done_display_ms: 1500
error_display_ms: 2000

window_position: "bottom-right"   # 前端读取，或前端独立配置
```

**前端配置**：可在 `frontend/config.json` 中配置 WS 地址、模型路径、窗口宽高。AI 实现时可将二者合并为一份 `config.json` 由两端读取，但 MVP 允许两份。

---

## 8. 开发阶段与里程碑

### 阶段一：透明窗口 + Live2D 待机（1–2 天）

- 完成 Electron 透明置顶窗口、点击穿透、Live2D 模型加载与待机动画。
- 验收：形象站在桌面右下角，呼吸眨眼，窗口其余区域可正常点击桌面。

### 阶段二：手势光标 + 点击命中唤醒（2–3 天）

- 完成后端摄像头、MediaPipe、EMA 平滑、捏合点击检测。
- 完成 `hit_area` 同步与 DORMANT→WAKING 唤醒。
- 验收：手势移动光标平滑；捏合点击形象 200ms 内播放唤醒动画；点击桌面其他位置不唤醒。

### 阶段三：快捷菜单 + 手势选择（2 天）

- 完成本地快捷选项生成、径向菜单布局、光标悬停高亮、捏合选择。
- 验收：唤醒后 100ms 内出现菜单；悬停高亮；选择后菜单消失并进入 PLANNING；点击空白取消；10s 超时收起。

### 阶段四：LLM 选项 + 规划器 + 执行器（3–4 天）

- 接入 LLM 选项生成与 JSON 规划器；实现工具集与执行器；形象播放思考/工作/完成动画。
- 验收：选中“运行测试”后，形象显示思考动画，LLM 返回计划并执行，VS Code 中实际运行命令；每步有进度反馈；完成后 1.5s 回到待机。

### 阶段五：打磨与异常处理（2 天）

- 打断/召回、错误提示、手部丢失重置、DPI 缩放、日志。
- 验收：执行中点击形象可中断；LLM 失败时回退硬编码宏；摄像头断开时形象显示错误气泡并保持待机。

---

## 9. 验收标准（功能测试用例）

| 编号 | 用例 | 预期 |
|---|---|---|
| T1 | 启动应用，无手势 | 形象待机动画，窗口可穿透，真实鼠标可正常操作 |
| T2 | 手进入摄像头，移动食指 | 系统光标平滑跟随，无明显抖动 |
| T3 | 捏合点击形象 | 200ms 内播放唤醒动画，出现快捷菜单 |
| T4 | 捏合点击桌面空白 | 不唤醒；若在 MENU 状态则取消菜单 |
| T5 | 光标悬停菜单项 | 选项高亮，形象视线跟随 |
| T6 | 悬停选项后捏合 | 菜单消失，进入 PLANNING，形象播放思考动画 |
| T7 | LLM 返回计划 | 执行器逐步执行，每步前端收到 `step`，形象工作动画 |
| T8 | 执行完成 | 形象播放完成动画，1.5s 后回 DORMANT |
| T9 | 执行中捏合点击形象 | 执行终止，回 DORMANT，形象播放召回动画 |
| T10 | LLM 不可用/超时 | 使用硬编码宏或提示错误，不卡死 |
| T11 | 菜单 10s 无操作 | 自动取消，回 DORMANT |
| T12 | 手部离开画面 >500ms 后返回 | 光标不跳变，平滑重新初始化 |
| T13 | 前端重启/WS 断开 | 后端不崩溃；前端重连后同步当前状态 |
| T14 | 多显示器/DPI 缩放 | 光标与 hit_area 坐标一致，点击命中正确 |

---

## 10. 风险与规避

| 风险 | 影响 | 规避 |
|---|---|---|
| Electron 透明窗口跨平台差异 | macOS/Linux 表现不一致 | MVP 锁定 Windows；代码隔离平台分支 |
| `setIgnoreMouseEvents` forward 不生效 | 菜单无法点击 | 菜单显示时显式 `setIgnoreMouse(false)`；形象区域用 Python 命中兜底 |
| MediaPipe 光照敏感 | 识别抖动/丢失 | 建议用户光照充足；手部丢失 500ms 重置；EMA 平滑 |
| LLM 延迟破坏唤醒体验 | 唤醒后空白 | 快捷菜单 <100ms 先出；LLM 选项异步替换；思考动画掩盖规划延迟 |
| LLM 输出格式错误 | 规划失败 | 严格提示词 + JSON 提取兜底 + 超时；失败回退硬编码宏 |
| PyAutoGUI 多显示器/DPI 坐标偏差 | 点击错位 | 使用 `pyautogui.size()` 与屏幕物理像素；必要时用 `ctypes` 获取 DPI 缩放并换算 |
| Live2D 模型版权 | 无法分发 | 用户自备模型；代码只提供加载逻辑，不内置受版权模型 |
| 手势光标与真实鼠标冲突 | 两套输入打架 | 配置 `control_cursor`；或仅在检测到手部持续出现时接管，手离开 1s 后释放 |

---

## 11. 交给 AI 实现时的提示词建议

将本计划书作为系统规格交给编码代理时，建议附加以下约束：

```text
请严格按照本计划书的目录结构、消息协议、状态机和验收标准实现。
优先完成 MVP 阶段一至阶段三，确保可运行后再进入阶段四。
所有 LLM 调用必须可配置关闭，关闭时使用硬编码宏。
不要引入计划书之外的大型框架；不要修改消息协议字段名。
每完成一个阶段，输出可运行的启动命令和自测步骤。
```

---

## 12. 附录：关键接口签名汇总

```python
# perception/gesture_state.py
@dataclass
class GestureEvent:
    type: str          # "move" | "click"
    x: int
    y: int
    pinching: bool

class GestureState:
    def update(self, hand: HandResult) -> Optional[GestureEvent]: ...

# agent/orchestrator.py
class Orchestrator:
    async def on_gesture_event(self, event: GestureEvent) -> None: ...
    async def on_ws_message(self, msg: dict) -> None: ...
    async def set_state(self, state: str) -> None: ...

# agent/planner.py
async def plan(intent_label: str, ctx: dict, config: dict) -> Optional[list[dict]]: ...

# agent/executor.py
async def execute(plan: list[dict], ws, config: dict) -> bool: ...

# comm/ws_server.py
class WSServer:
    async def start(self) -> None: ...
    async def send(self, msg: dict) -> None: ...
```

```javascript
// frontend/renderer/app.js
const ws = new WebSocket('ws://127.0.0.1:8765');
ws.onmessage = (e) => handleMessage(JSON.parse(e.data));

function handleMessage(msg) {
  switch (msg.type) {
    case 'state': setCharacterState(msg.value); break;
    case 'cursor': updateCursor(msg.x, msg.y); break;
    case 'menu': renderMenu(msg.options, msg.source); break;
    case 'click': handleMenuClick(msg.x, msg.y); break;
    case 'step': showProgress(msg.index, msg.total); break;
    case 'bubble': showBubble(msg.text); break;
    case 'error': showError(msg.message); break;
  }
}
```

---

以上计划书可直接作为 AI 编码代理的输入规格。建议先让 AI 实现阶段一至阶段三并跑通验收用例 T1–T6、T11，再迭代接入 LLM 规划与执行。