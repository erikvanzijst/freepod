from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request, Response, status
from sqlmodel import Session

from app.db import get_session
from app.deps import caller_delegate, require_in_selection, require_self
from app.models import DelegationRead, DelegationsRead, UserORM
from app.scopes import DEPLOYMENTS_READ, DEPLOYMENTS_WRITE, requires
from app.services import delegation
from app.services.errors import PermissionDeniedException

router = APIRouter(
    prefix="/users/{user_id}/deployments/{deployment_id}/delegation",
    tags=["delegation"],
    dependencies=[Depends(require_in_selection)],
)

# The account-wide read names no deployment, so it has no selection to check.
account_router = APIRouter(prefix="/users/{user_id}/delegations", tags=["delegation"])

USER_ID = Path(..., description="ID of the account that owns both deployments.")
DELEGATE_ID = Path(..., description="UUID of the delegate: the deployment whose credential acts.")
TARGET_ID = Path(..., description="UUID of the deployment to add to or remove from the selection.")


def _people_only(request: Request) -> None:
    if caller_delegate(request) is not None:
        raise PermissionDeniedException(
            "Only a person may read or change a delegate's selection", code="delegate_refused"
        )


@router.get(
    "",
    openapi_extra=requires(DEPLOYMENTS_READ),
    response_model=DelegationRead,
    summary="Read a delegate's selection",
    response_description="The deployments the delegate reaches, by id.",
    responses={
        403: {"description": "Caller may only read their own deployments, and acts as a person (`delegate_refused`)."},
        404: {"description": "No such deployment exists for this user."},
    },
)
def get_delegation(
    request: Request,
    user_id: int = USER_ID,
    deployment_id: UUID = DELEGATE_ID,
    current_user: UserORM = Depends(require_self),
    session: Session = Depends(get_session),
) -> DelegationRead:
    """The deployments a delegate reaches: those it created and those the owner
    added (`deployment-selection`).

    ## Authorization
    A person only: you may read your own deployments' selections;
    administrators may read any account's. A caller acting through a delegate
    receives `403` for a deployment it reaches and `404` for any other, its
    own included.

    ## Behavior
    `deployments` lists the selected deployments' ids, oldest grant first. A
    selection matters only once the deployment holds a credential; any
    deployment can have one. A deployment being deleted has an empty selection.

    ## Errors
    - **403 Forbidden** — another account's deployment without administrator
      privileges, or a caller acting through a delegate (`delegate_refused`).
    - **404 Not Found** — no such deployment exists for this user.
    """
    _people_only(request)
    return DelegationRead(
        deployments=delegation.list_selection(session, user_id=user_id, delegate_id=deployment_id)
    )


@router.put(
    "/{target_id}",
    openapi_extra=requires(DEPLOYMENTS_WRITE),
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Add a deployment to a delegate's selection",
    response_description="The deployment is in the selection. Returns no body.",
    responses={
        204: {"description": "The deployment is in the selection, whether or not it was before."},
        403: {"description": "Caller may only change their own deployments, and acts as a person (`delegate_refused`)."},
        404: {"description": "The delegate or the deployment is not a live deployment of this user."},
        422: {"description": "The deployment is the delegate itself (`self_delegation`)."},
    },
)
def add_to_delegation(
    request: Request,
    user_id: int = USER_ID,
    deployment_id: UUID = DELEGATE_ID,
    target_id: UUID = TARGET_ID,
    current_user: UserORM = Depends(require_self),
    session: Session = Depends(get_session),
) -> Response:
    """Hand one of the account's deployments to a delegate, effective on the
    delegate's next request and its keys' next connection.

    ## Authorization
    A person only, as for reading the selection.

    ## Behavior
    Idempotent: adding a deployment already in the selection changes nothing.

    ## Errors
    - **403 Forbidden** — another account's deployment without administrator
      privileges, or a caller acting through a delegate (`delegate_refused`).
    - **404 Not Found** — the delegate or `target_id` is not a deployment of
      this user, or is being deleted or deleted.
    - **422 Unprocessable Entity** — `target_id` is the delegate itself
      (`self_delegation`).
    """
    _people_only(request)
    delegation.add(session, user_id=user_id, delegate_id=deployment_id, deployment_id=target_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{target_id}",
    openapi_extra=requires(DEPLOYMENTS_WRITE),
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a deployment from a delegate's selection",
    response_description="The deployment is not in the selection. Returns no body.",
    responses={
        204: {"description": "The deployment is not in the selection, whether or not it was before."},
        403: {"description": "Caller may only change their own deployments, and acts as a person (`delegate_refused`)."},
        404: {"description": "No such deployment exists for this user."},
    },
)
def remove_from_delegation(
    request: Request,
    user_id: int = USER_ID,
    deployment_id: UUID = DELEGATE_ID,
    target_id: UUID = TARGET_ID,
    current_user: UserORM = Depends(require_self),
    session: Session = Depends(get_session),
) -> Response:
    """Take a deployment back from a delegate, effective on the delegate's next
    request and its keys' next connection.

    ## Authorization
    A person only, as for reading the selection.

    ## Behavior
    Idempotent: removing a deployment not in the selection, whatever its state,
    changes nothing.

    ## Errors
    - **403 Forbidden** — another account's deployment without administrator
      privileges, or a caller acting through a delegate (`delegate_refused`).
    - **404 Not Found** — the delegate is not a deployment of this user.
    """
    _people_only(request)
    delegation.remove(session, user_id=user_id, delegate_id=deployment_id, deployment_id=target_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@account_router.get(
    "",
    openapi_extra=requires(DEPLOYMENTS_READ),
    response_model=DelegationsRead,
    summary="List an account's delegates with their selections",
    response_description="Every deployment that acts on the owner's behalf, with the deployments it reaches.",
    responses={
        403: {"description": "Caller may only read their own account, and acts as a person (`delegate_refused`)."},
    },
)
def list_delegations(
    request: Request,
    user_id: int = Path(..., description="ID of the account whose delegates to list."),
    current_user: UserORM = Depends(require_self),
    session: Session = Depends(get_session),
) -> DelegationsRead:
    """Every deployment of the account that acts on its owner's behalf, each
    with its selection, in one response (`deployment-selection`).

    ## Authorization
    A person only: you may read your own account's delegates; administrators
    may read any account's. A caller acting through a delegate receives `403`.

    ## Behavior
    `delegates` holds each deployment whose desired template grants scopes
    and that is neither deleted nor being deleted, oldest first. Each carries
    its selection as reading that delegate's selection gives it. An account
    without delegates, or an unknown account, returns an empty list.

    ## Errors
    - **403 Forbidden** — another account without administrator privileges, or
      a caller acting through a delegate (`delegate_refused`).
    """
    _people_only(request)
    return DelegationsRead(delegates=delegation.list_delegates(session, user_id=user_id))
