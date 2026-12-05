from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.materials.categories import (
    CATEGORY_LABELS,
    MATERIAL_TYPES,
    MENU_CHOICES,
    normalize_book_code,
)
from backend.models.material import Material, MaterialGroup

__all__ = [
    "CATEGORY_LABELS",
    "COMMAND_CATEGORY",
    "MATERIAL_TYPES",
    "MENU_CHOICES",
    "MaterialInfo",
    "list_materials",
    "normalize_book_code",
    "pick",
]

# The command word people type -> the category stored in the database.
# (!notes is not here: it opens the numbered menu instead.)
COMMAND_CATEGORY = {
    "handouts": "handouts",
    "midterm": "midterm_files",
    "finalterm": "final_term_files",
    "assignments": "assignments",
    "assignment": "assignments",  # old singular spelling still works
}


@dataclass(frozen=True)
class MaterialInfo:
    id: int
    title: str
    subject: str
    pages: int
    stored_name: str
    book_code: str = ""
    material_type: str = ""


def list_materials(
    session: Session,
    group_id: str,
    material_type: str,
    book_code: str | None = None,
) -> list[MaterialInfo]:
    """Every file of this category (and book code, if given) that THIS group may see,
    oldest first. Access always comes from the material_groups table, so a group can
    never list or receive a file that was not mapped to it."""
    if material_type not in MATERIAL_TYPES:
        return []
    query = (
        select(Material)
        .join(MaterialGroup, MaterialGroup.material_id == Material.id)
        .where(
            MaterialGroup.group_id == group_id, Material.material_type == material_type
        )
        .order_by(Material.id)
    )
    if book_code is not None:
        code = normalize_book_code(book_code)
        if code is None:
            return []
        query = query.where(Material.book_code == code)
    return [
        MaterialInfo(
            m.id, m.title, m.subject, m.pages, m.stored_name, m.book_code, m.material_type
        )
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