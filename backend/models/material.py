from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class Material(Base):
    """One uploaded study file (notes, assignment or past paper)."""

    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String)
    subject: Mapped[str] = mapped_column(String, default="")
    material_type: Mapped[str] = mapped_column(String, default="notes")
    original_name: Mapped[str] = mapped_column(String, default="")  # for display only
    stored_name: Mapped[str] = mapped_column(String)  # random name we chose ourselves
    checksum: Mapped[str] = mapped_column(String, unique=True, index=True)
    pages: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String)  # indexed | needs_ocr
    uploader: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MaterialGroup(Base):
    """Which groups may see which material. A group never sees anything not listed here."""

    __tablename__ = "material_groups"

    material_id: Mapped[int] = mapped_column(
        ForeignKey("materials.id"), primary_key=True
    )
    group_id: Mapped[str] = mapped_column(String, primary_key=True)
