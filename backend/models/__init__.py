"""Importing this package registers every database table with SQLAlchemy."""

from backend.models.group import AuditLog, GroupSetting, GroupWarning
from backend.models.material import Material, MaterialGroup
from backend.models.message import ChatMessage, MemberName

__all__ = [
    "AuditLog",
    "ChatMessage",
    "GroupSetting",
    "GroupWarning",
    "Material",
    "MaterialGroup",
    "MemberName",
]