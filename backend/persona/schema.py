"""
Persona schema — 一个 Persona 是一段角色定义,供 LLM 在 planner/options/chat 时注入。

JSON 结构(扁平,像 Coopanion 那样):
{
  "id":        "cute_coworker",      # 稳定主键,只能 [a-z0-9_]
  "name":      "小可爱同事",          # 显示名
  "avatar":    "avatar.png",          # 头像相对路径,可选
  "language":  "zh",                  # 默认回复语言
  "seed": [                           # 系统提示词条目,按顺序拼
    {"role": "system", "content": "你是小可爱同事..."},
    {"role": "system", "content": "说话活泼俏皮"}
  ],
  "plan_style": "你是桌面助手,根据用户意图和上下文输出 JSON 数组...",  # 覆盖 planner 的 SYSTEM_PROMPT,可选
  "options_style": "你根据上下文生成 3-5 个用户可能想执行的任务选项...",   # 覆盖 llm_options 的 SYSTEM_PROMPT,可选
  "tools_extra": [],                  # 额外允许的 tool 名,可选
  "meta": {"builtin": true}           # 标记内置 vs 自定义
}
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Optional

PERSONA_SCHEMA = {
    "type": "object",
    "required": ["id", "name", "seed"],
    "properties": {
        "id":         {"type": "string", "pattern": "^[a-z0-9_]+$"},
        "name":       {"type": "string", "minLength": 1},
        "avatar":     {"type": "string"},
        "language":   {"type": "string"},
        "personality": {"type": "string"},
        "likes": {"type": "string"},
        "speaking_style": {"type": "string"},
        "catchphrase": {"type": "string"},
        "background": {"type": "string"},
        "seed": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["role", "content"],
                "properties": {
                    "role":    {"enum": ["system", "user", "assistant"]},
                    "content": {"type": "string"},
                },
            },
        },
        "plan_style":    {"type": "string"},
        "options_style": {"type": "string"},
        "tools_extra":   {"type": "array", "items": {"type": "string"}},
        "meta":          {"type": "object"},
    },
}


@dataclass
class Persona:
    id:          str
    name:        str
    seed:        list[dict] = field(default_factory=list)   # [{role, content}, ...]
    avatar:      Optional[str] = None
    language:    str = "zh"
    plan_style:  Optional[str] = None
    options_style: Optional[str] = None
    tools_extra: list[str] = field(default_factory=list)
    meta:        dict = field(default_factory=dict)
    personality: str = ""
    likes: str = ""
    speaking_style: str = ""
    catchphrase: str = ""
    background: str = ""

    # ---- helpers ----

    def system_prompt(self) -> str:
        """把所有 system 角色的 seed 条目拼成一个大字符串,供 planner 使用。"""
        return "\n".join(
            item["content"] for item in self.seed if item.get("role") == "system"
        )

    def messages(self) -> list[dict]:
        """返回完整 messages 列表,供 LLM chat 使用。"""
        return [
            {"role": item.get("role", "system"), "content": item["content"]}
            for item in self.seed
        ]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Persona":
        return cls(
            id=data["id"],
            name=data["name"],
            seed=data.get("seed", []),
            avatar=data.get("avatar"),
            language=data.get("language", "zh"),
            plan_style=data.get("plan_style"),
            options_style=data.get("options_style"),
            tools_extra=data.get("tools_extra", []),
            meta=data.get("meta", {}),
            personality=data.get("personality", ""),
            likes=data.get("likes", ""),
            speaking_style=data.get("speaking_style", ""),
            catchphrase=data.get("catchphrase", ""),
            background=data.get("background", ""),
        )
