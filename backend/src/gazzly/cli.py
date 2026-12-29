import argparse
import asyncio
from dataclasses import replace
from datetime import UTC, datetime

from sqlalchemy import select, update

from gazzly.auth.invites import create_invite, list_invites, revoke_invite
from gazzly.db import create_engine, create_session_factory
from gazzly.editions.builder import build_edition
from gazzly.editions.schedule import current_slot
from gazzly.exceptions import EditionPostponedError
from gazzly.models import Edition, User
from gazzly.settings import load_settings
from gazzly.worker import configure_logging, open_workshop, run_once


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gazzly")
    groups = parser.add_subparsers(dest="group", required=True)
    groups.add_parser("ingest", help="collect news once")
    edition = groups.add_parser("edition", help="build an edition now")
    edition.add_argument("email")
    edition.add_argument("--replace", action="store_true", help="rebuild the current edition")
    edition.add_argument("--publish", action="store_true", help="show it without waiting for 20:00")
    invite = groups.add_parser("invite", help="manage join links")
    actions = invite.add_subparsers(dest="action", required=True)
    actions.add_parser("create", help="create a join link").add_argument("--label", default="")
    actions.add_parser("list", help="show join links")
    actions.add_parser("revoke", help="stop a join link from working").add_argument("id", type=int)
    return parser


async def run_ingest() -> int:
    report = await run_once()
    if report.skipped:
        print(report.skipped)
        return 1
    for source in report.sources:
        print(f"{source.source}: {source.error or source.added}")
    print(f"embedded: {report.embedded}")
    return 0


async def run_edition(args: argparse.Namespace) -> int:
    async with open_workshop() as workshop:
        async with workshop.factory() as db:
            user = await db.scalar(select(User).where(User.email == args.email))
        if user is None:
            print("There is no such user")
            return 1
        now = datetime.now(UTC)
        slot = current_slot(now, user.timezone)
        if args.publish:
            slot = replace(slot, publish_at=min(slot.publish_at, now))
        try:
            report = await build_edition(
                workshop.factory, workshop.model, workshop.embedder, user.id, slot, rebuild=args.replace
            )
        except EditionPostponedError as err:
            print(f"Nothing was changed: {err}")
            return 1
        if report is None and args.publish:
            async with workshop.factory.begin() as db:
                await db.execute(
                    update(Edition)
                    .where(Edition.user_id == user.id, Edition.date == slot.date)
                    .values(publish_at=slot.publish_at)
                )
        print(report or "The edition already exists or is being built")
        return 0


async def run_invite(args: argparse.Namespace) -> int:
    settings = load_settings()
    engine = create_engine(settings.database.url)
    try:
        async with create_session_factory(engine).begin() as db:
            if args.action == "create":
                invite, token = await create_invite(db, args.label)
                print(f"#{invite.id} {settings.public_url}/join/{token}")
            elif args.action == "list":
                for invite in await list_invites(db):
                    status = "revoked" if invite.revoked_at else "active"
                    print(f"#{invite.id} {status} {invite.created_at:%Y-%m-%d} {invite.label}".rstrip())
            elif not await revoke_invite(db, args.id):
                print(f"No active invite #{args.id}")
                return 1
        return 0
    finally:
        await engine.dispose()


async def run(args: argparse.Namespace) -> int:
    match args.group:
        case "ingest":
            return await run_ingest()
        case "edition":
            return await run_edition(args)
        case _:
            return await run_invite(args)


def main() -> None:
    configure_logging()
    raise SystemExit(asyncio.run(run(build_parser().parse_args())))
