from .base import Inspection, Target
from .curseforge import CurseForge
from .medal import Medal
from .modrinth import Modrinth


def all_targets() -> list[Target]:
    return [CurseForge(), Modrinth(), Medal()]


__all__ = ["Inspection", "Target", "CurseForge", "Medal", "Modrinth", "all_targets"]
