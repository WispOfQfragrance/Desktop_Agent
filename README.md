# Desktop Agent —— 基于 Live2D 的桌面 AI 智能体

> 参考 Coopanion / MyAgent 的 Agent 架构，用 Python 实现的 Windows 桌面 AI 助手：桌面常驻 Live2D 角色、离线语音输入、任务规划、工具执行、文件评审、串口控制和完整设置控制台。

## 功能概览

### 1. Live2D 桌面角色
- 基于 Qt WebEngine + PIXI + `pixi-live2d-display` 渲染真实 Cubism 3 Live2D 模型，透明无边框、置顶悬浮；
- 自动发现项目目录下所有含 `*.model3.json` 的模型（当前支持 `原神` → 胡桃、`大肥鱼-B站` → 大肥鱼）；
- 支持对话切换、设置页点击切换、串口 `SKIN` 命令切换，实时重载无需重启；
- 待机呼吸、眨眼、视线跟随、拖拽互动、开心口型反馈、闲置闭眼睡眠与鼠标靠近唤醒；
- 自适应气泡（樱花粉 / 奶霜白 / 夜空黑），鼠标靠近浮现 6 按钮工具栏：**打字 / 语音 / 任务进度 / 评审修改 / 设置 / 关闭**。

### 2. 离线语音与文字输入
- 本地 SenseVoiceSmall int8（sherpa-onnx）中文离线识别，不依赖云端 STT；
- 首次使用若模型缺失，会自动从 ModelScope / HuggingFace 镜像下载到 `backend/models/sensevoice-small-int8-2024-07-17`，校验大小与 SHA256，气泡显示下载进度；
- 快捷键：`Ctrl+Shift+V` 开始/停止语音输入，`Ctrl+Shift+A` 打开桌面输入框。

### 3. Agent 能力（Plan → Execute → Summarize）
- Planner 将自然语言需求拆解为最多 8 步 JSON 工具计划；执行器逐步调用工具并隔离异常；Summarizer 生成最终回复；
- 上下文记忆：最近对话 + 工具结果摘要 + SQLite 长期记忆摘要注入上下文，启动恢复最近会话；
- Persona：内置角色 + 自定义角色，设置页提供结构化角色设定表（名称、性格、喜欢做的事、说话风格、口头禅、背景设定）；
- LLM：兼容 OpenAI Chat Completions 协议，默认 DeepSeek，可在 `backend/config.yaml` 切换模型服务。

### 4. 工具能力
- 鼠标键盘与应用：移动、点击、输入、按键、打开应用；
- 屏幕与文件：截图、文件读写/追加/列举/搜索/删除；
- 文档 / PPT / 代码：`write_document`、`create_pptx`、`write_code`（Python 自动 AST 语法检查）；
- 摄像头与视觉：OpenCV 拍照，多模态识别画面人数/物体/场景/文字，可写入桌面文件；
- 外设：剪贴板、媒体控制、窗口枚举、打开网址、锁屏；
- 浏览器：Playwright 驱动本机可见浏览器，保持登录态，支持打开/读取/点击/输入/滚动/截图；
- Live2D：`switch_live2d` 切换皮肤。

### 5. 任务进度与文件评审
- **任务进度窗口**：查看当前/最近任务标题、状态、进度条、每一步工具名/参数/结果/错误与最终总结，0.7 秒自动刷新；
- **评审修改窗口**：Agent 修改文本/代码文件时自动记录旧内容与修改后内容，红色高亮原内容、绿色高亮新内容，支持逐处「通过 / 退回」或「通过整个文件」，并可查看带修改行高亮的完整文件。

### 6. 串口控制
- 设置 → 习惯 → 🔌 串口控制：可打开开关、填写串口（如 `COM3`）和波特率（默认 `115200`），保存后立即生效，无需重启；状态栏显示已连接 / 未连接原因；
- 后台守护线程监听串口，断线自动重连，命令执行后回写 `OK ...` / `ERR ...`：

| 命令 | 作用 |
|---|---|
| `SKIN 胡桃` / `SKIN 大肥鱼` / `换装 胡桃` | 切换指定 Live2D 皮肤 |
| `SKIN` / `SKIN NEXT` | 切换到下一套皮肤 |
| `VOICE` / `语音` | 唤起 / 停止语音输入 |
| `CLOSE` / `关闭` | 关闭 AI |
| `PING` | 返回 `PONG` |
| `HELP` | 返回命令列表 |

- 兼容 UTF-8 / GBK 文本，命令按行发送（以回车换行结尾）；也支持 `L2D`、`DRESS`、`MIC`、`QUIT`、`EXIT` 等别名。

### 7. 设置控制台
- 界面外观：字体、整体缩放、图标大小实时预览；
- Live2D 皮肤卡片切换；
- 习惯：闲置睡眠、鼠标唤醒距离、气泡风格与时长、默认位置、串口控制；
- Persona 角色设定表；LLM 配置；配置写回 `backend/config.yaml`。

## 快速开始

环境要求：Windows 10/11、Python 3.11。

```powershell
cd D:\demo\Agent\Desktop_Agent

# 1. 创建虚拟环境（如尚未创建）
python -m venv .venv

# 2. 安装依赖（统一使用 .venv 里的 Python/pip）
.\.venv\Scripts\pip.exe install -r requirements.txt

# 3. 在 backend\config.yaml 中填入 LLM API Key（默认 DeepSeek）

# 4. 启动（脚本统一使用 .venv\Scripts\python.exe）
.\start_agent.ps1
```

首次语音识别如果本地没有 SenseVoice 模型，会自动下载约 228MB（ModelScope 优先，失败切换 HuggingFace 镜像）。也可以提前把模型放到 `backend\models\sensevoice-small-int8-2024-07-17\`。

## 常用脚本

```powershell
# 清理打包产物与运行时文件（对话记录、评审记录、浏览器登录态、缓存、日志、临时文件）
powershell -ExecutionPolicy Bypass -File .\clean.ps1
powershell -ExecutionPolicy Bypass -File .\clean.ps1 -DryRun   # 只预览，不删除
powershell -ExecutionPolicy Bypass -File .\clean.ps1 -Force    # 跳过确认并结束正在运行的应用

# 打包成可提交的干净发布包（输出到 dist\）
powershell -ExecutionPolicy Bypass -File .\package.ps1
powershell -ExecutionPolicy Bypass -File .\package.ps1 -Version v1.0
powershell -ExecutionPolicy Bypass -File .\package.ps1 -SkipModels   # 不打包模型，运行时自动下载
```

- `package.ps1` 会自动排除 `.venv`、`.git`、`backend\data`、缓存与临时文件，并把 `backend\config.yaml` 中的真实 API Key 替换为占位符 `YOUR_API_KEY_HERE`；默认附带 Live2D 模型与 SenseVoice 模型（本地没有时会联网下载并校验）。

## 项目结构

```text
Desktop_Agent/
├─ README.md                    # 项目说明
├─ requirements.txt             # Python 依赖（固定版本）
├─ start_agent.ps1              # 启动脚本（统一使用 .venv Python）
├─ clean.ps1                    # 清理打包产物与运行时文件
├─ package.ps1                  # 生成脱敏发布包
├─ docs/
│  └─ 作品说明书.md              # 第三赛道作品说明书
├─ frontend/                    # 静态宠物素材回退
├─ 原神/                        # Live2D 模型：胡桃（第三方模型，提交前确认授权）
├─ 大肥鱼-B站/                  # Live2D 模型：大肥鱼（第三方模型，提交前确认授权）
├─ 插图表情包/                  # 界面素材
└─ backend/
   ├─ run_app.py                # 一键启动器（Qt UI + 后端线程）
   ├─ main.py                   # 独立后端入口
   ├─ frontend_win.py           # 桌宠窗口 / 工具栏 / 气泡 / 进度与评审窗口
   ├─ settings_window.py        # 设置窗口
   ├─ config.yaml               # 用户配置（不入库，提交前清空真实 Key）
   ├─ requirements.txt          # 与根目录同步的依赖清单
   ├─ agent/                    # 规划、执行、工具、Live2D、串口、浏览器、视觉、办公、进度、评审
   ├─ persona/                  # 角色与结构化人设
   ├─ memory/                   # SQLite 会话与长期记忆
   ├─ providers/                # OpenAI 兼容 LLM Provider
   ├─ stt/                      # SenseVoice 本地语音识别、自动下载与录音
   ├─ webapi/                   # FastAPI REST + WebSocket 服务
   ├─ console/                  # 设置控制台前端与 Live2D 页面
   ├─ models/                   # SenseVoice 模型（自动下载/随包提供）
   └─ data/                     # 运行时数据（不入库，可清理）
```

## 架构与实现特征

- **前后端分层**：PyQt5 主线程负责透明桌宠、气泡、进度/评审窗口，后端在 `BackendThread(QThread)` 中运行 FastAPI + Uvicorn（HTTP + WS，默认 `127.0.0.1:8765`）；
- **跨线程通信**：Live2D 皮肤切换、串口 VOICE/CLOSE 等通过 Qt Signal 切回主线程执行；共享配置字典由设置页 `PUT /api/config` 原地更新，串口服务动态感知；
- **工具注册表**：新增工具只需实现 `async def tool_xxx(args)` 并注册到 `TOOL_MAP` / `TOOL_DESCRIPTIONS`；
- **本地优先与隐私**：语音识别本地完成、会话/记忆/评审/浏览器登录态存本地；仅 LLM、视觉和浏览器按需联网；
- **可回退的安全设计**：文件修改进入评审窗口，可按区域恢复原内容；串口仅支持白名单命令，不提供任意命令执行。

## 注意事项

- 录制演示或提交材料时，请勿包含 `backend\config.yaml` 中的真实 API Key，也不要提交 `backend\data`、`.venv`、`.git` 和浏览器登录态；
- `原神`、`大肥鱼-B站` 为第三方 Live2D 模型，版权归原权利人，提交前请确认授权或替换为自制/已授权模型；
- 摄像头、麦克风与串口依赖本机设备及系统权限，首次使用可能需要允许访问；
- 核心对话规划、总结与图像理解依赖云端 LLM API，完全断网时这些能力受限（离线语音识别不受影响）。
