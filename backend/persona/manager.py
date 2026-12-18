"""PersonaManager — 管理 Persona 注册表(内置 + 用户自定义),切换当前 Persona。

存储: backend/personas.json 放在 backend 目录旁,user_personas 就是一个 list[dict]。
"""

from __future__ import annotations
import json
from pathlib import Path
from typing import Optional
from utils.logger import get_logger
from .schema import Persona
from .builtin import BUILTIN_PERSONAS, DEFAULT_PERSONA_ID

logger = get_logger("persona.manager")


class PersonaManager:
    def __init__(self, storage_dir: Path | str):
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.user_file = self.storage_dir / "personas.json"

        self._builtins: dict[str, Persona] = {p.id: p for p in BUILTIN_PERSONAS}
        self._users: dict[str, Persona] = {}
        self._current_id: str = DEFAULT_PERSONA_ID

        self._load_user()

    # ---- load / save ----

    def _load_user(self) -> None:
        if not self.user_file.exists():
            return
        try:
            data = json.loads(self.user_file.read_text(encoding="utf-8"))
            for p in data.get("personas", []):
                person = Persona.from_dict(p)
                if person.id in self._builtins:
                    logger.warning("User persona overrides builtin %s — skipping", person.id)
                    continue
                self._users[person.id] = person
            current = data.get("current", DEFAULT_PERSONA_ID)
            if current in self:
                self._current_id = current
        except Exception as e:
            logger.error("Failed to load user personas: %s", e)

    def _save_user(self) -> None:
        data = {
            "current": self._current_id,
            "personas": [p.to_dict() for p in self._users.values()],
        }
        self.user_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ---- dict-like access ----

    def __contains__(self, persona_id: str) -> bool:
        return persona_id in self._builtins or persona_id in self._users

    def get(self, persona_id: str) -> Optional[Persona]:
        return self._users.get(persona_id) or self._builtins.get(persona_id)

    def all(self) -> list[Persona]:
        """内置在前,用户在后。"""
        builtin = list(self._builtins.values())
        users = list(self._users.values())
        return builtin + users

    # ---- current ----

    @property
    def current(self) -> Persona:
        p = self.get(self._current_id)
        if p is None:
            logger.warning("Current persona %s missing, fallback to default", self._current_id)
            self._current_id = DEFAULT_PERSONA_ID
            p = self.get(DEFAULT_PERSONA_ID)
        return p  # type: ignore[return-value]

    @property
    def current_id(self) -> str:
        return self._current_id

    def switch(self, persona_id: str) -> bool:
        if persona_id not in self:
            logger.error("Persona %s not found", persona_id)
            return False
        self._current_id = persona_id
        self._save_user()
        logger.info("Switched persona → %s (%s)", persona_id, self.current.name)
        return True

    # ---- CRUD (user personas only) ----

    def add(self, persona: Persona) -> bool:
        if persona.id in self._builtins:
            logger.error("Cannot overwrite builtin persona %s", persona.id)
            return False
        self._users[persona.id] = persona
        self._save_user()
        return True

    def update(self, persona: Persona) -> bool:
        if persona.id not in self._users:
            logger.error("Cannot update non-existent user persona %s", persona.id)
            return False
        self._users[persona.id] = persona
        self._save_user()
        return True

    def set_current_profile(
        self,
        name: str = "",
        personality: str = "",
        likes: str = "",
        speaking_style: str = "",
        catchphrase: str = "",
        background: str = "",
    ) -> Persona:
        """修改当前角色的结构化设定(名称/性格/喜好/说话风格/口头禅/背景)。

        当前是内置角色时会创建一个自定义副本并切换过去,内置定义本身不变。
        """
        from .schema import Persona as _Persona

        base = self.current
        new_name = (name or "").strip() or base.name
        fields = {
            "personality": (personality or "").strip(),
            "likes": (likes or "").strip(),
            "speaking_style": (speaking_style or "").strip(),
            "catchphrase": (catchphrase or "").strip(),
            "background": (background or "").strip(),
        }

        has_fields = any(fields.values())
        if has_fields:
            lines = [f"你的名字是「{new_name}」。"]
            labels = [
                ("personality", "性格"),
                ("likes", "喜欢做的事"),
                ("speaking_style", "说话风格"),
                ("catchphrase", "口头禅"),
                ("background", "背景设定"),
            ]
            for key, label in labels:
                if fields[key]:
                    lines.append(f"【{label}】{fields[key]}")
            lines.append(
                "你是用户的桌面助手,可以调用工具帮用户操作电脑、读写文件、截图、拍照识别等。"
                "遇到不会做的就直说,不要瞎编。"
            )
            content = "\n".join(lines)
        else:
            base_prompt = base.system_prompt().strip()
            content = f"你的名字是「{new_name}」。"
            if base_prompt:
                content += "\n" + base_prompt
            else:
                content += "\n你是用户的桌面助手。"

        seed = [{"role": "system", "content": content}]

        if base.id in self._users:
            base.name = new_name
            base.seed = seed
            for k, v in fields.items():
                setattr(base, k, v)
            self._users[base.id] = base
            self._save_user()
            logger.info("Updated persona profile → %s (%s)", base.id, new_name)
            return base

        cid = f"{base.id}_custom"
        existing = self._users.get(cid)
        if existing is not None:
            existing.name = new_name
            existing.seed = seed
            for k, v in fields.items():
                setattr(existing, k, v)
            self._users[cid] = existing
            p = existing
        else:
            p = _Persona(
                id=cid,
                name=new_name,
                seed=seed,
                avatar=base.avatar,
                language=base.language,
                plan_style=base.plan_style,
                options_style=base.options_style,
                tools_extra=list(base.tools_extra),
                meta={"custom": True, "based_on": base.id},
                **fields,
            )
            self._users[cid] = p
        self._current_id = cid
        self._save_user()
        logger.info("Custom persona profile → %s (%s)", cid, new_name)
        return p

    def delete(self, persona_id: str) -> bool:
        if persona_id in self._builtins:
            logger.error("Cannot delete builtin persona %s", persona_id)
            return False
        if persona_id not in self._users:
            return False
        del self._users[persona_id]
        if self._current_id == persona_id:
            self.switch(DEFAULT_PERSONA_ID)
        else:
            self._save_user()
        return True
