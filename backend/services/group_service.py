from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models.group import AuditLog, GroupSetting, GroupWarning


def get_setting(session: Session, group_id: str) -> GroupSetting:
    """The group's settings, created with safe defaults (all OFF) on first use."""
    setting = session.get(GroupSetting, group_id)
    if setting is None:
        setting = GroupSetting(
            group_id=group_id,
            bot_enabled=False,
            sticker_protection=False,
            group_status_protection=False,
            ask_enabled=False,
            chat_enabled=False,
            timer_enabled=False,
            timer_close="23:00",
            timer_open="07:00",
            timer_phase="",
            timer_failures=0,
            reminder_enabled=False,
            reminder_night_sent="",
            reminder_morning_sent="",
            reminder_night_deck="",
            reminder_morning_deck="",
        )
        session.add(setting)
    return setting


def add_warning(session: Session, group_id: str, user_id: str, kind: str) -> int:
    """Add one warning and return the new total."""
    row = session.get(GroupWarning, (group_id, user_id, kind))
    if row is None:
        row = GroupWarning(group_id=group_id, user_id=user_id, kind=kind, count=0)
        session.add(row)
    row.count += 1
    return row.count


def get_warnings(session: Session, group_id: str, user_id: str, kind: str) -> int:
    row = session.get(GroupWarning, (group_id, user_id, kind))
    return row.count if row else 0


def member_warnings(session: Session, group_id: str, user_id: str) -> dict[str, int]:
    """Every warning kind one member has in one group, e.g. {"sticker": 2, "warn": 1}."""
    rows = session.scalars(
        select(GroupWarning).where(
            GroupWarning.group_id == group_id, GroupWarning.user_id == user_id
        )
    ).all()
    return {row.kind: row.count for row in rows if row.count > 0}


def group_warnings(session: Session, group_id: str) -> dict[str, dict[str, int]]:
    """Everyone who has warnings in a group: {member: {kind: count}}."""
    rows = session.scalars(
        select(GroupWarning).where(GroupWarning.group_id == group_id)
    ).all()
    result: dict[str, dict[str, int]] = {}
    for row in rows:
        if row.count > 0:
            result.setdefault(row.user_id, {})[row.kind] = row.count
    return result


def reset_warnings(
    session: Session, group_id: str, user_id: str, kind: str | None = None
) -> int:
    """Clear the warnings of one member in one group (all kinds, or only `kind`);
    return how many rows were cleared."""
    query = select(GroupWarning).where(
        GroupWarning.group_id == group_id, GroupWarning.user_id == user_id
    )
    if kind is not None:
        query = query.where(GroupWarning.kind == kind)
    rows = session.scalars(query).all()
    for row in rows:
        session.delete(row)
    return len(rows)


def log_audit(
    session: Session,
    group_id: str,
    actor: str,
    action: str,
    target: str = "",
    outcome: str = "ok",
) -> None:
    session.add(
        AuditLog(
            group_id=group_id,
            actor=actor,
            action=action,
            target=target,
            outcome=outcome,
        )
    )