from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, validates

from backend.database import Base
from backend.materials.categories import MATERIAL_TYPES


def _now() -> datetime:
    return datetime.now(UTC)


class Material(Base):
    """One uploaded study file (handouts, midterm files, final term files or assignments)."""

    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String)
    subject: Mapped[str] = mapped_column(String, default="")
    material_type: Mapped[str] = mapped_column(String, default="handouts")
    book_code: Mapped[str] = mapped_column(String, default="", index=True)  # e.g. CS101
    drive_file_id: Mapped[str] = mapped_column(String, default="", index=True)  # set when imported from Google Drive
    original_name: Mapped[str] = mapped_column(String, default="")  # for display only
    stored_name: Mapped[str] = mapped_column(String)  # random name we chose ourselves
    checksum: Mapped[str] = mapped_column(String, unique=True, index=True)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String)  # indexed | needs_ocr
    uploader: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    @validates("material_type")
    def _check_type(self, _key: str, value: str) -> str:
        """Old categories (notes, assignment, past_paper) can never be saved again."""
        if value not in MATERIAL_TYPES:
            raise ValueError(
                f"material_type must be one of {sorted(MATERIAL_TYPES)}, not {value!r}"
            )
        return value


class MaterialGroup(Base):
    """Which groups may see which material. A group never sees anything not listed here."""

    __tablename__ = "material_groups"

    material_id: Mapped[int] = mapped_column(
        ForeignKey("materials.id"), primary_key=True
    )
    group_id: Mapped[str] = mapped_column(String, primary_key=True)