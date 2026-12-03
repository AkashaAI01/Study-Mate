from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models.material import Material, MaterialGroup

# The command word people type, and the type stored in the database.
TYPE_BY_COMMAND = {"notes": "notes", "assignment": "assignment", "papers": "past_paper"}


@dataclass(frozen=True)
class MaterialInfo:
    id: int
    title: str
    subject: str
    pages: int
    stored_name: str


def list_materials(
    session: Session, group_id: str, material_type: str
) -> list[MaterialInfo]:
    """Every file of this type that this group may see, oldest first (so the numbers stay stable)."""
    query = (
        select(Material)
        .join(MaterialGroup, MaterialGroup.material_id == Material.id)
        .where(
            MaterialGroup.group_id == group_id, Material.material_type == material_type
        )
        .order_by(Material.id)
    )
    return [
        MaterialInfo(m.id, m.title, m.subject, m.pages, m.stored_name)
        for m in session.scalars(query)
    ]


def pick(items: list[MaterialInfo], text: str) -> list[MaterialInfo]:
    """'2' picks the second item; words pick every item whose title or subject contains all of them."""
    text = text.strip().lower()
    if text.isdigit():
        number = int(text)
        return [items[number - 1]] if 1 <= number <= len(items) else []
    words = text.split()
    return [
        i for i in items if all(w in f"{i.title} {i.subject}".lower() for w in words)
    ]