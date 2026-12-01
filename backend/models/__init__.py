"""Importing this package registers every database table with SQLAlchemy."""

from backend.models.group import AuditLog, GroupSetting, GroupWarning
from backend.models.material import Material, MaterialGroup

__all__ = ["AuditLog", "GroupSetting", "GroupWarning", "Material", "MaterialGroup"]
