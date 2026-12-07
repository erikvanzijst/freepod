from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Response
from sqlmodel import Session

from app.db import get_session
from app.deps import require_admin, require_self
from app.scopes import ACCOUNT_READ, ADMINISTRATION, requires
from app.models import UsageBucket, UsageDimension, UsageReport, UserORM
from app.services.errors import ValidationException
from app.services.usage import report as usage_report

router = APIRouter(prefix="/users/{user_id}/usage", tags=["usage"])
admin_router = APIRouter(prefix="/usage", tags=["usage"])

_RESPONSES = {
    200: {
        "description": "The report. With `Accept: text/csv`, the same table as CSV.",
        "content": {"text/csv": {}},
    },
    400: {"description": "Malformed range, bucket or grouping."},
}

_BEHAVIOR = """
## Behavior
Each row is one bucket (UTC) and one combination of the grouped dimensions.
`columns` names the positions in each row: always `window_start` first and
`cost` last, with `product_id`, `product_name`, `deployment_id`,
`deployment_name`, `deployment_hostname`, `metric`, `unit` and `value` in
between for whichever dimensions are grouped. `deployment_hostname` is null
for a deployment that never had one. `value` is only present when grouping by
`metric`: quantities in different units do not add up, only their costs do.
Quantities and costs are exact, unrounded decimal strings; `currency` is the
cost's.

Only billable metrics are reported. Buckets with nothing recorded are absent
rather than zero, and `recorded_through` is the end of the newest measured
window, so usage after it is not yet known rather than zero. Deleted
deployments' usage is included.

Send `Accept: text/csv` for the same table as CSV.
"""

_ERRORS_400 = """
## Errors
- **400 Bad Request** — `end` not after `start`, too many buckets for the
  range, or an unknown `group_by` dimension.
"""


def _parse_csv_enum(raw: str, enum: type, name: str) -> set:
    values = {part.strip() for part in raw.split(",") if part.strip()}
    try:
        return {enum(value) for value in values}
    except ValueError:
        allowed = ", ".join(member.value for member in enum)
        raise ValidationException(f"{name} accepts a comma-separated subset of: {allowed}")


@dataclass
class UsageParams:
    """The query both usage endpoints share."""

    start: datetime | None = Query(
        None, description="Inclusive start. Defaults to the start of the current UTC month."
    )
    end: datetime | None = Query(
        None, description="Exclusive end. Defaults to the start of the next UTC month."
    )
    bucket: UsageBucket = Query(UsageBucket.DAY, description="Width of each row's window.")
    group_by: str | None = Query(
        None,
        description="Comma-separated dimensions to keep apart: `product`, `deployment`, "
        "`metric`. Dimensions left out are summed together; empty sums everything "
        "per bucket. Defaults to `deployment,metric` for one account and "
        "`product,metric` across accounts.",
    )
    deployment_id: UUID | None = Query(None, description="Only this deployment.")
    metric: str | None = Query(
        None, description="Comma-separated metric names, e.g. `cpu_core_hours`."
    )
    accept: str | None = Header(None, include_in_schema=False)


def _respond(session: Session, params: UsageParams, *, user_id: int | None):
    default_start, default_end = usage_report.current_month()
    group_by = params.group_by
    if group_by is None:
        group_by = "deployment,metric" if user_id is not None else "product,metric"
    report = usage_report.query_usage(
        session,
        user_id=user_id,
        start=params.start or default_start,
        end=params.end or default_end,
        bucket=params.bucket,
        group_by=_parse_csv_enum(group_by, UsageDimension, "group_by"),
        deployment_id=params.deployment_id,
        metrics={m.strip() for m in params.metric.split(",") if m.strip()}
        if params.metric
        else None,
    )
    if params.accept and "text/csv" in params.accept:
        scope = user_id if user_id is not None else "all"
        filename = f"usage-{scope}-{report.start:%Y%m%d}-{report.end:%Y%m%d}.csv"
        return Response(
            usage_report.report_csv(report),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return report


@router.get(
    "",
    openapi_extra=requires(ACCOUNT_READ),
    response_model=UsageReport,
    summary="Report an account's resource usage and its cost",
    response_description="Usage per bucket and grouped dimension, as a table.",
    responses={**_RESPONSES, 403: {"description": "Caller may only read their own usage."}},
    description="""What an account's deployments consumed over a period, and what it costs.

## Authorization
You may read your own usage; administrators may read any account's.
"""
    + _BEHAVIOR
    + _ERRORS_400
    + """- **403 Forbidden** — reading another account's usage without
  administrator privileges.
""",
)
def get_usage(
    user_id: int = Path(..., description="ID of the account whose usage is reported."),
    params: UsageParams = Depends(),
    _: UserORM = Depends(require_self),
    session: Session = Depends(get_session),
):
    return _respond(session, params, user_id=user_id)


@admin_router.get(
    "",
    openapi_extra=requires(ADMINISTRATION),
    response_model=UsageReport,
    summary="Report resource usage and its cost across every account",
    response_description="Usage per bucket and grouped dimension, as a table.",
    responses={**_RESPONSES, 403: {"description": "Administrators only."}},
    description="""What every account's deployments consumed over a period, and what it costs.

The same report as `GET /users/{user_id}/usage`, spanning all accounts, or
one when `user_id` is given. Usage no deployment is attributed to, such as
platform services, is not included.

Accounts are a filter, never a dimension, and `deployment` can only be
grouped by within one account or deployment: neither may grow with the
customer base. Group by `product` to compare across accounts.

## Authorization
Administrators only.
"""
    + _BEHAVIOR
    + _ERRORS_400
    + """- **400 Bad Request** — grouping by `deployment` with neither `user_id`
  nor `deployment_id`.
- **403 Forbidden** — the caller is not an administrator.
""",
)
def get_all_usage(
    user_id: int | None = Query(None, description="Only this account."),
    params: UsageParams = Depends(),
    _: UserORM = Depends(require_admin),
    session: Session = Depends(get_session),
):
    return _respond(session, params, user_id=user_id)
