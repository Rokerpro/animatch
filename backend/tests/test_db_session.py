from app.db.session import engine_args_for


def test_postgres_pool_checks_connections_before_use() -> None:
    args = engine_args_for("postgresql+asyncpg://u:p@host/db")
    assert args["pool_pre_ping"] is True
    assert args["pool_recycle"] == 300


def test_sqlite_keeps_thread_check_off_and_no_pool_options() -> None:
    args = engine_args_for("sqlite+aiosqlite:///./x.db")
    assert args == {"connect_args": {"check_same_thread": False}}
