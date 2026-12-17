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
