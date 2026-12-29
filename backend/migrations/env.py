import asyncio

from alembic import context
from sqlalchemy import Connection

from gazzly.db import create_engine
from gazzly.models import Base
from gazzly.settings import load_database_settings


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run() -> None:
    engine = create_engine(load_database_settings().url)
    async with engine.connect() as connection:
        await connection.run_sync(migrate)
    await engine.dispose()


asyncio.run(run())
