from datetime import datetime
from utils.logger import get_logger

logger = get_logger("quick_options")


def generate(ctx: dict) -> list[dict]:
    opts: list[dict] = []
    win = ctx.get("active_window", "").lower()

    if "code" in win or "vscode" in win:
        opts += [
            {"id": "explain_file", "label": "解释当前文件"},
            {"id": "run_tests", "label": "运行测试"},
            {"id": "tidy_todos", "label": "整理 TODO"},
        ]
    elif "chrome" in win or "edge" in win or "firefox" in win or "browser" in win:
        opts += [
            {"id": "summarize_page", "label": "总结当前页面"},
            {"id": "extract_table", "label": "提取表格"},
        ]
    elif "explorer" in win or "文件" in win:
        opts += [
            {"id": "open_terminal", "label": "在此打开终端"},
            {"id": "list_files", "label": "列出文件"},
        ]
    else:
        opts += [
            {"id": "take_screenshot", "label": "截屏"},
            {"id": "open_notepad", "label": "打开记事本"},
        ]

    opts += [
        {"id": "today_schedule", "label": "打开今日日程"},
        {"id": "chat", "label": "随便聊聊"},
    ]
    return opts[:4]