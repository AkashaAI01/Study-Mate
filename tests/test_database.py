from sqlalchemy import create_engine, inspect, text

from backend.database import init_db


def test_an_older_database_gets_the_new_columns_without_losing_data(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with (
        engine.begin() as connection
    ):  # the table as it was before group_status_protection existed
        connection.execute(
            text(
                "CREATE TABLE group_settings (group_id VARCHAR PRIMARY KEY, bot_enabled BOOLEAN, "
                "sticker_protection BOOLEAN, updated_at DATETIME)"
            )
        )
        connection.execute(
            text("INSERT INTO group_settings VALUES ('g1@g.us', 1, 1, NULL)")
        )

    init_db(engine)

    columns = {c["name"] for c in inspect(engine).get_columns("group_settings")}
    assert "group_status_protection" in columns
    with engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT bot_enabled, sticker_protection, group_status_protection FROM group_settings"
            )
        ).one()
    assert tuple(row) == (1, 1, 0)  # old values kept, new switch defaults to OFF


def test_running_init_db_twice_is_harmless(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    init_db(engine)
    init_db(engine)
    assert "audit_logs" in inspect(engine).get_table_names()
