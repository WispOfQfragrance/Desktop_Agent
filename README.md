# Desktop Agent（桌面 Live2D 智能助手）

一个参考 Coopanion / MyAgent 架构、使用 Python 从零实现的桌面 Agent。
它常驻桌面，以 Live2D 角色作为交互入口，能听懂语音、看懂屏幕、操作电脑、读写文件、做文档/PPT、写代码、控制摄像头、用浏览器查资料，也可以通过设置面板自由调整自己的外观、习惯与角色人设。

> 定位：**本地优先、可扩展、真正能动手操作电脑的桌面伙伴**。

---

## ✨ 功能总览

### 1. 桌面宠物与 Live2D 交互

- **Live2D 真实角色渲染**：基于 Qt WebEngine + PIXI + `pixi-live2d-display` 渲染 Cubism 模型，无边框、透明背景、置顶悬浮。
- **多皮肤切换**：自动扫描 `Desktop_Agent` 下所有包含 `*.model3.json` 的目录，当前内置支持：
  - `原神` → 胡桃
  - `大肥鱼-B站` → 大肥鱼
  - 可通过对话切换，也可在设置面板点击卡片即时切换，无需重启。
- **角色状态与动作**：
  - 待机呼吸、身体轻摆、定时眨眼、视线跟随鼠标
  - 拖拽时的互动姿态
  - 对话回复时的开心表情与口型动作
  - 闲置后进入睡眠姿态（闭眼、低头），鼠标靠近移动、打字或语音时自动唤醒
- **悬浮工具栏**：鼠标靠近角色时在右侧浮现竖向胶囊工具栏：打字、语音、设置、关闭。
- **自适应对话气泡**：根据字数自动调整宽高与换行，支持樱花粉 / 奶霜白 / 夜空黑三套主题，多层阴影、玻璃高光、圆角与曲线尾巴，带出现/消失动画。
- **宠物拖拽**：按住角色任意位置可拖动，松手带轻微弹跳反馈，位置自动按桌面配置落位。

### 2. 语音与文字输入

- **离线语音识别**：使用 `sherpa-onnx` + 本地 `SenseVoiceSmall` int8 模型，完全离线，不依赖网络，中文识别效果好。
- **语音快捷键**：`Ctrl+Shift+V` 开始/停止录音，录音过程中有计时提示气泡，识别失败有明确提示。
- **文字输入**：`Ctrl+Shift+A` 打开桌面输入框，无边框圆角卡片、支持多行输入、`Enter` 发送、`Esc` 关闭，可拖动窗口。
- **语音/文字统一走 Agent**：都进入同一套「规划 → 执行工具 → 总结回复」流程。

### 3. 对话、记忆与角色设定

- **Persona 系统**：内置角色 + 可自定义角色，支持在设置页切换当前角色。
- **结构化角色设定表**：在「Persona」页通过预设字段填写当前角色：
  - 角色名称
  - 性格特点
  - 喜欢做的事
  - 说话风格
  - 口头禅
  - 背景设定
  - 保存后自动生成结构化人设提示词，用于后续对话与任务规划；若当前是内置角色，会基于它创建一个自定义副本并切换过去。
- **短期上下文**：每次对话携带最近的聊天历史，并把工具执行结果压缩成摘要一起传给模型，保证它能记得「上一步做了什么、文件存到了哪里」。
- **长期记忆**：对话结束后自动生成不超过 300 字的长期记忆摘要，存入 SQLite，下次对话自动注入。
- **会话持久化**：启动时恢复最近一个有内容的会话；只有明确清空对话才会开启新会话。
- **LLM Provider**：兼容 OpenAI Chat Completions 协议，默认接入 DeepSeek，可切换兼容接口的其他模型服务。

### 4. 多模态视觉识别

- **拍照 + 图像理解**：`camera_capture(analyze=True)` 在拍照后可自动调用多模态模型识别画面，包括人数、物体、场景、文字等；也支持 `describe_image` 单独分析本地图片。
- **视觉配置回退**：未单独配置 `vision_model` / `vision_base_url` / `vision_api_key` 时，自动复用当前 LLM 的配置；当前 DeepSeek 配置已验证可直接接受图片输入。
- **结果落盘**：`camera_capture` 支持 `result_path`，可直接把识别结果写入桌面文本文件，照片与文字结果同时保留。

### 5. 电脑操作与外设控制

通过统一工具注册表 `TOOL_MAP` 注册，Planner 会自动决定是否调用：

| 分类 | 工具 | 能力 |
|---|---|---|
| 鼠标键盘 | `move_cursor` `click_at` `type_text` `press_keys` `wait` | 移动鼠标、点击、输入文字、按键、延时 |
| 应用 | `open_app` | 启动本机应用 |
| 屏幕 | `take_screenshot` | 截屏并保存（Pillow 优先，兼容处理） |
| 文件 | `write_file` `append_file` `read_file` `list_files` `search_files` `delete_file` | 读写、追加、列举、递归搜索、删除 |
| 文档 | `write_document` | 生成 `.docx` / `.md` / `.txt` 文档 |
| 演示 | `create_pptx` | 生成 `.pptx` 演示文稿，支持标题、副标题、多页内容 |
| 代码 | `write_code` | 写出代码文件，`.py` 自动做 `ast.parse` 语法检查，可选执行 |
| 摄像头 | `camera_capture` `describe_image` | 拍照保存、图像分析、结果写文件 |
| 外设 | `clipboard_get` `clipboard_set` `media_control` `list_windows` `open_url` `lock_screen` | 剪贴板读写、媒体播放/切歌/音量、窗口枚举、打开网址、锁屏 |
| 浏览器 | `browser_open` `browser_read` `browser_click` `browser_type` `browser_press` `browser_scroll` `browser_screenshot` `browser_close` | Playwright 驱动可见浏览器窗口，保持登录态，读取页面文字、点击、输入、滚动、截图 |
| Live2D | `switch_live2d` | 切换皮肤/查看可用皮肤，切换后桌宠即时重载 |
| 命令 | `run_command` | 执行 PowerShell / 系统命令并返回输出 |

### 6. 浏览器自动化

- 使用 **Playwright + 本机 Edge 可见窗口**，登录状态保存在 `backend/data/browser_profile`。
- 支持打开/跳转网页、读取当前页面文字、点击元素、输入文本、按键、滚动、截图、关闭。
- 适合需要登录后才能查看的页面（如 B 站消息、个人中心等）：首次由用户在弹出窗口中手动扫码登录，之后 Agent 可以复用登录态读取页面内容。
- 所有浏览器操作都真实反映在用户可见的浏览器窗口中，方便观察和接管。

### 7. 设置面板与控制台

设置窗口是一个独立的 Web 控制台（Qt WebEngine 加载，后端 ready 后自动加载，避免白屏）：

- **聊天页**：查看/清空对话，直接与 Agent 交互。
- **习惯页**：
  - 界面外观：字体（Noto Sans SC / 微软雅黑 / 等线 / 黑体 / 宋体）、整体缩放 0.85×～1.70×、图标大小 14～36px，实时预览
  - Live2D 皮肤装扮：卡片式选择，点击即时切换
  - 闲置睡觉时间
  - 鼠标唤醒距离
  - 气泡风格、气泡显示时长
  - 宠物默认位置（右下 / 其他角落）
- **Persona 页**：角色切换 + 结构化角色设定表。
- **工具页**：查看已注册工具及说明。
- 配置实时同步到 `backend/config.yaml`，界面外观类设置立即生效，部分桌宠行为设置重启后生效。

### 8. 控制台接口

- `GET /api/status`：运行状态、当前角色、WS 连接数
- `GET/PUT /api/config`、`GET/PUT /api/config/{key}`：读写配置
- `GET /api/persona`、`GET/PUT/DELETE /api/persona/...`、`PUT /api/persona/profile`：角色管理
- `POST /api/chat`：对话（规划 + 执行 + 总结）
- `POST /api/tool`：直接调用单个工具
- `GET /api/live2d/models`、`POST /api/live2d/switch`：Live2D 皮肤查询与切换
- `WS /ws`：桌宠窗口事件订阅
- `/static`：控制台与 Live2D 前端资源
- `/live2d-model/{folder}/{path}`：动态提供模型目录资源，支持运行时切换皮肤

### 9. 快捷键

| 快捷键 | 功能 |
|---|---|
| `Ctrl+Shift+A` | 打开桌面文字输入框 |
| `Ctrl+Shift+V` | 开始 / 停止语音录音（本地离线识别） |

---

## 🚀 快速开始

### 环境要求

- Windows 10/11（开发与验证环境为 Windows）
- Python 3.11
- 依赖安装（`.venv`）：

```powershell
cd d:\demo\Agent\Desktop_Agent
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
```

主要依赖：`fastapi`、`uvicorn`、`httpx`、`PyQt5`、`PyQtWebEngine`、`pyyaml`、`Pillow`、`opencv-python`、`numpy`、`sherpa-onnx`、`sounddevice`、`python-docx`、`python-pptx`、`playwright`、`pyautogui`、`pyperclip` 等。

### 启动

推荐使用启动脚本：

```powershell
cd d:\demo\Agent\Desktop_Agent
.\start_agent.ps1
```

启动脚本会读取 `.venv\pyvenv.cfg` 找到系统基础 Python，并用 `PYTHONPATH` 复用 `.venv` 中的依赖启动应用。这样做是为了避开本机环境中「工作区内的 venv 解释器打开摄像头失败」的问题，保证拍照/视觉识别链路可用。

> 首次运行 PowerShell 若提示脚本安全警告，可选择 `R`（运行一次），或先执行 `Unblock-File .\start_agent.ps1`。

启动成功后终端会输出：

```text
[hotkeys] Ctrl+Shift+A → 打字框 | Ctrl+Shift+V → 语音输入
Memory store ready at ...\backend\data\agent.db
HTTP+WS ASGI listening on http://127.0.0.1:8765
[live2d] L2D_LOADED
[live2d] ready check: {"ready":true,"err":""}
```

### 配置

配置文件位于 `backend/config.yaml`，首次使用请至少配置 LLM：

```yaml
ws_port: 8765
llm_provider: deepseek
llm_api_key: "你的 API Key"
llm_base_url: https://api.deepseek.com/v1
llm_model: deepseek-chat
llm_enabled: true

# 视觉分析配置(留空则自动复用上面的 LLM 配置)
vision_model: deepseek-chat
vision_base_url: ""
vision_api_key: ""

# 本地语音识别
stt_engine: sensevoice
stt_model_dir: models/sensevoice-small-int8-2024-07-17
stt_language: zh

# Live2D 皮肤
live2d_enabled: true
live2d_model_dir: 原神
live2d_model_file: Hu Tao.model3.json

# 桌宠习惯
idle_sleep_s: 6
hover_pixels: 80
bubble_style: pink
bubble_duration: 0
window_position: bottom-right
```

> 更换皮肤目录后，助手会自动扫描新模型；也支持在对话里直接说“换个大肥鱼的皮肤”。

---

## 🏗 架构设计

整体采用「桌宠前端 + 后端 Agent 服务 + Web 控制台」三部分，运行在同一个 Python 进程中，通过 Qt 信号 / HTTP / WebSocket 协作：

```text
┌─────────────────────────────────────────────────────────────┐
│                     PyQt5 主线程 (UI)                        │
│  ┌──────────────────────┐      ┌─────────────────────────┐  │
│  │ AgentWindow          │      │ SettingsWindow          │  │
│  │ 透明 Live2D 桌宠窗口  │      │ Web 控制台(配置/习惯/   │  │
│  │ 气泡 / 按钮圈 / 拖拽  │      │ Persona / 皮肤 / 聊天)  │  │
│  │ QWebEngineView       │      │ QWebEngineView          │  │
│  └──────────────────────┘      └─────────────────────────┘  │
└───────────────▲──────────────────────────▲──────────────────┘
                │ Qt Signal / 重载页面      │ HTTP + WS
┌───────────────┴──────────────────────────┴──────────────────┐
│              BackendThread (QThread + asyncio)              │
│  FastAPI + Uvicorn :8765                                    │
│  ├── /api/chat   ──►  Planner → Executor → Summarizer       │
│  ├── /api/config /api/persona /api/live2d/...              │
│  ├── /ws         ──►  事件推送                               │
│  └── /static     ──►  console/ + live2d/ 前端资源            │
│                                                             │
│  Agent 核心                                                  │
│  ├── PersonaManager   角色与结构化人设                        │
│  ├── MemoryStore      SQLite 会话 / 消息 / 长期摘要           │
│  ├── LLM Provider     OpenAI 兼容接口                        │
│  ├── Planner          生成 JSON 工具计划                      │
│  ├── Executor/Tools   工具注册表 + 隔离执行                    │
│  └── Summarizer       把工具结果汇总成自然语言回复              │
│                                                             │
│  多模态与专项能力                                             │
│  ├── stt/             SenseVoice 离线语音                     │
│  ├── agent/camera.py  OpenCV 拍照 + 基础 Python 子进程回退     │
│  ├── agent/vision.py  视觉理解(LLM 多模态回退)                │
│  ├── agent/browser.py Playwright 浏览器自动化                 │
│  ├── agent/live2d.py  模型发现 / 切换 / 配置写回               │
│  ├── agent/office.py  文档 / PPT / 代码生成                   │
│  └── agent/peripherals.py 剪贴板 / 媒体 / 窗口 / 锁屏          │
└─────────────────────────────────────────────────────────────┘
```

### 核心流程：Plan → Execute → Summarize

1. **上下文构建**：读取 Persona 系统提示 + 最近会话消息 + 工具结果摘要 + 长期记忆摘要。
2. **Planner 规划**：要求模型输出严格 JSON 工具计划（最多 8 步），包括工具名和参数；对不需要工具的问题走普通对话。
3. **工具执行**：按计划逐步执行，记录每步结果；单个工具异常会被捕获，不会炸掉整个请求。
4. **Summarizer 总结**：把用户问题、工具执行结果一起发给模型，生成最终自然语言回复；工具结果和总结都会写回会话记忆。
5. **记忆更新**：后台生成长期摘要并写入 SQLite，同时持久化当前会话。

### 架构特征

- **分层清晰、职责单一**：`persona / memory / providers / agent / webapi / comm / console / stt` 各自独立，`frontend_win.py` 只负责 Qt 窗口交互，业务逻辑集中在后端模块。
- **工具即插即用**：新增能力只需要在 `backend/agent/tools.py` 中实现一个 `async def tool_xxx(args)`、加入 `TOOL_MAP` 与 `TOOL_DESCRIPTIONS`，Planner 就能自动发现并调用；复杂工具可以拆分为独立模块（如 `browser.py`、`live2d.py`）。
- **统一 Provider 抽象**：LLM 通过 OpenAI 兼容协议接入，切换模型服务只需改 `config.yaml`；Planner、Summary、Vision 共用同一套配置体系。
- **跨线程安全通信**：Qt 主线程负责 UI，后端在独立 QThread 中运行 asyncio/uvicorn；Live2D 皮肤切换等跨线程操作通过 Qt Signal 队列通知主线程重载页面，避免直接跨线程操作 WebEngine。
- **配置与状态分离**：`config.yaml` 保存用户配置；SQLite（`backend/data/agent.db`）保存会话、消息与长期记忆；设置页写入配置后通过回调即时同步内存配置与桌宠显示。
- **可观测与可恢复**：关键链路都有日志（规划、工具执行、Live2D 加载、睡眠超时等）；Live2D 页面加载失败自动重试；摄像头失败自动切换基础 Python 子进程回退；LLM 请求带重试与超时控制。
- **本地优先与隐私**：语音识别完全在本地 SenseVoice 模型完成；会话与记忆存储在本地 SQLite；仅 LLM / 视觉 / 浏览器需要联网。
- **视觉与形象解耦**：桌宠显示层支持静态图片回退与 Live2D WebEngine 两种形态；Live2D 模型自动发现、自动切换、资源动态路由，不把模型文件耦合进代码或 git（`.gitignore` 已忽略模型目录）。

---

## 📁 目录结构

```text
Desktop_Agent/
├─ start_agent.ps1              # 推荐启动脚本(基础 Python + venv 依赖)
├─ README.md
├─ 原神/                        # Live2D 模型目录(胡桃)
├─ 大肥鱼-B站/                  # Live2D 模型目录(大肥鱼)
├─ frontend/                    # 静态宠物素材(备用回退)
└─ backend/
   ├─ run_app.py                # 一键启动:Qt UI + 后端线程
   ├─ main.py                   # 独立后端入口
   ├─ config.yaml               # 用户配置
   ├─ requirements.txt          # Python 依赖
   ├─ settings_window.py        # 设置窗口(WebEngine)
   ├─ frontend_win.py           # 桌宠窗口 / 气泡 / 输入框 / 快捷键 / 语音
   ├─ agent/                    # 规划、执行、工具、Live2D、浏览器、视觉、办公...
   ├─ persona/                  # 角色定义与 PersonaManager
   ├─ memory/                   # SQLite 会话与记忆
   ├─ providers/                # LLM Provider 抽象与 OpenAI 兼容实现
   ├─ stt/                      # 本地 SenseVoice 语音识别与录音
   ├─ webapi/                   # FastAPI REST + WebSocket + 静态资源
   ├─ comm/                     # 通信辅助
   ├─ console/                  # 设置控制台前端(HTML/CSS/JS + live2d)
   ├─ models/                   # 本地 SenseVoice 模型
   └─ data/                     # 运行时数据(SQLite、浏览器登录态、临时文件)
```

---

## ✅ 优点总结

1. **真正能操作电脑**：不只是聊天，而是能截图、读写文件、做文档/PPT、写代码、控制摄像头、调用浏览器、控制外设、定时命令。
2. **能看、能听、能说人设**：本地离线语音识别 + 多模态视觉识别 + 结构化 Persona，交互自然。
3. **桌面表现力强**：真实 Live2D 角色、多皮肤切换、待机/拖拽/思考/开心/睡眠等状态，以及自适应气泡与可定制 UI 字体/缩放。
4. **架构可扩展**：工具注册表 + Provider 抽象 + 配置驱动，新增能力和切换模型成本低。
5. **上下文与记忆完整**：会话持久化、工具结果回传、长期摘要，能记住之前交代的任务与结果。
6. **工程健壮性**：工具异常隔离、Live2D 加载重试、摄像头子进程回退、LLM 请求重试、线程安全信号通信。

---

## ⚠️ 注意事项与已知限制

- **摄像头启动方式**：本机环境中，直接使用项目 `.venv` 的 Python 启动时 OpenCV 可能无法打开摄像头；请始终使用 `start_agent.ps1`（或基础 Python + `PYTHONPATH` 指向 `.venv\Lib\site-packages`）启动。
- **B 站等网站登录**：首次使用浏览器自动化访问需要登录的页面时，需要你在弹出的浏览器窗口中手动登录一次，之后登录态会自动保存复用。
- **Live2D 动作**：当前模型 `model3.json` 未包含现成 motion 文件，动作由参数实时驱动（呼吸、眨眼、视线跟随、闭眼睡眠、开心/思考姿态等）；未来补充 motion 文件后可进一步扩展动作库。
- **语音输出**：当前语音功能为本地语音输入（STT），未接入 TTS 语音播放。
- **视觉模型**：默认复用当前 LLM 的多模态能力；也可以单独配置 `vision_model` 为 `qwen-vl-max`、`gpt-4o` 等支持图片的模型。
- **大模型文件**：Live2D 模型目录和语音模型已在 `.gitignore` 中忽略，不会提交进 git，请本地自行保留。
