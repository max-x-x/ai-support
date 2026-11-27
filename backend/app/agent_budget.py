"""One accounting policy for admission, provider reservations and the admin UI.

Daily mode includes today's earlier temporary permits. Unsettled requests from
previous days keep their reservation until the provider cost is known.
"""

from decimal import Decimal

from .db import one

RESERVE = Decimal("7.00000000")


async def active_permit(conn, mode, *, lock=False):
    return await one(
        conn,
        """SELECT * FROM agent_permits WHERE NOT closed AND mode=%s
        AND (kind='daily' OR expires_at>now())"""
        + (" FOR UPDATE" if lock else ""),
        (mode,),
    )


async def accounting(conn, permit):
    daily = permit["kind"] == "daily"
    where = (
        "mode='polza' AND (budget_day=(now() AT TIME ZONE 'Europe/Moscow')::date OR cost_rub IS NULL)"
        if daily
        else "permit_id=%s"
    )
    row = await one(
        conn,
        """SELECT count(*) AS requests,
        coalesce(sum(cost_rub),0) AS confirmed_cost_rub,
        coalesce(sum(reserve_rub) FILTER(WHERE cost_rub IS NULL),0) AS unknown_or_active_reserve_rub,
        coalesce(sum(coalesce(cost_rub,reserve_rub)),0) AS accounted_rub,
        (now() AT TIME ZONE 'Europe/Moscow')::date AS budget_day,
        ((now() AT TIME ZONE 'Europe/Moscow')::date + 1)::timestamp
            AT TIME ZONE 'Europe/Moscow' AS resets_at
        FROM provider_requests WHERE """
        + where,
        () if daily else (permit["id"],),
    )
    row["remaining_rub"] = max(Decimal(0), permit["cap_rub"] - row["accounted_rub"])
    reservation = RESERVE if permit["mode"] == "polza" else Decimal(0)
    row["can_request"] = row["accounted_rub"] + reservation <= permit["cap_rub"] and (
        daily or row["requests"] < permit["max_requests"]
    )
    return row
