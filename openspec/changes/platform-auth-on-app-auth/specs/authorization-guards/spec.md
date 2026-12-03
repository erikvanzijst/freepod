# Spec Delta

## MODIFIED Requirements

### Requirement: Admin authorization dependency
The system SHALL provide a `require_admin` FastAPI dependency function in `api/app/deps.py` that chains off `get_current_user`. It SHALL raise `HTTPException(status_code=403, detail="Forbidden")` when the authenticated user's `is_admin` field is `False`. It SHALL return the `UserORM` instance when the user is an admin.

#### Scenario: Admin user passes the check
- **WHEN** an admin user (is_admin=True) accesses an endpoint guarded by `require_admin`
- **THEN** the dependency returns the `UserORM` instance and the endpoint executes normally

#### Scenario: Non-admin user is rejected
- **WHEN** a non-admin user (is_admin=False) accesses an endpoint guarded by `require_admin`
- **THEN** the dependency raises HTTP 403 Forbidden with detail "Forbidden"

#### Scenario: Unauthenticated request
- **WHEN** a request without an `X-Freepod-Email` header accesses an endpoint guarded by `require_admin`
- **THEN** the underlying `get_current_user` dependency rejects the request before `require_admin` is reached
