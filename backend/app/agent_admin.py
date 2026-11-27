"""Operator CLI for bounded tests/emergency stop; daily policy lives in the admin UI."""

import argparse
import asyncio
import json
import os
from decimal import Decimal
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from .agent_budget import accounting
from .agent_state import handoff
from .db import many, one


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fixture", "live", "off", "status"))
    parser.add_argument("--budget-rub", default="20")
    parser.add_argument("--max-requests", type=int)
    args = parser.parse_args()
    dsn = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
    target = conninfo_to_dict(dsn)
    if target.get("host") != "db" or target.get("dbname") != "support":
        raise SystemExit("Only the new local Compose database is allowed")
    async with await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row) as conn:
        if args.action == "off":
            await conn.execute(
                "UPDATE agent_control SET enabled=false,revision=revision+1,changed_at=now() WHERE id=true"
            )
            await conn.execute("UPDATE agent_permits SET closed=true WHERE NOT closed")
            for c in await many(
                conn, "SELECT * FROM conversations WHERE status='bot_active' ORDER BY id FOR UPDATE"
            ):
                await handoff(conn, c, "agent_disabled")
        elif args.action in ("fixture", "live"):
            await conn.execute("SELECT * FROM agent_control WHERE id=true FOR UPDATE")
            if await one(conn, "SELECT id FROM agent_permits WHERE NOT closed"):
                raise SystemExit(
                    "An open permit already exists; it cannot be reset. Close it explicitly first."
                )
            if await one(conn, "SELECT id FROM agent_turns WHERE status='running'"):
                raise SystemExit(
                    "Wait for the current turn to stop before authorizing another mode"
                )
            budget = Decimal(args.budget_rub)
            if not budget.is_finite() or not 0 < budget <= 20:
                raise SystemExit("This phase permits a positive cap of at most 20 RUB")
            mode = "polza" if args.action == "live" else "fixture"
            limit = 12 if mode == "polza" else 100
            max_requests = args.max_requests if args.max_requests is not None else limit
            if not 1 <= max_requests <= limit:
                raise SystemExit(f"Request cap must be between 1 and {limit}")
            await conn.execute(
                """INSERT INTO agent_permits(id,mode,cap_rub,max_requests,expires_at)
                VALUES(%s,%s,%s,%s,now()+interval '2 hours')""",
                (
                    uuid4(),
                    mode,
                    budget if mode == "polza" else Decimal(1),
                    max_requests,
                ),
            )
            await conn.execute(
                "UPDATE agent_control SET enabled=true,mode=%s,revision=revision+1,changed_at=now() WHERE id=true",
                (mode,),
            )
        control = await one(conn, "SELECT enabled,mode,revision FROM agent_control WHERE id=true")
        permits = await many(
            conn,
            """SELECT p.id,p.mode,p.kind,p.closed,p.cap_rub,p.max_requests,p.expires_at,
            count(r.id) AS requests,coalesce(sum(r.cost_rub),0) AS confirmed_cost_rub,
            coalesce(sum(CASE WHEN r.cost_rub IS NULL THEN r.reserve_rub ELSE 0 END),0) AS reserved_unknown_rub
            FROM agent_permits p LEFT JOIN provider_requests r ON r.permit_id=p.id GROUP BY p.id ORDER BY p.created_at DESC LIMIT 10""",
        )
        for permit in permits:
            if permit["kind"] == "daily":
                daily = await accounting(conn, permit)
                permit.update(daily)
                permit["reserved_unknown_rub"] = daily["unknown_or_active_reserve_rub"]
        print(
            json.dumps(
                {"control": control, "permits": permits}, default=str, ensure_ascii=False, indent=2
            )
        )


if __name__ == "__main__":
    asyncio.run(main())
