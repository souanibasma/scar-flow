"""AI engine contract. To add a provider: implement AiEngine, return it in engine(), allow its name in config.py."""
from abc import ABC, abstractmethod
from collections.abc import Iterator

from ...config import settings

# Events: {"type":"tool","label":…} | {"type":"text","text":…} | {"type":"done","text":…,"payload":[…],"sources":[…],"context":{…}} | {"type":"error","message":…}


class AiEngine(ABC):
    name: str

    @abstractmethod
    def reply(self, db: dict, history: list, question: str, context: dict) -> Iterator[dict]: ...


def engine() -> AiEngine:
    cfg = settings()
    if cfg.ai_enabled:
        from .claude import ClaudeEngine
        return ClaudeEngine()
    from .builtin import BuiltinEngine
    return BuiltinEngine()
