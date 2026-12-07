# Spec Delta

## Purpose

What an authenticated caller may do on the Freepod API beyond being who they are: the
scopes a request carries, the routes each scope opens, and how the API refuses a
request its scopes do not cover.

## ADDED Requirements

### Requirement: Every authenticated caller has a set of scopes

The API SHALL take an authenticated caller's scopes from `X-Freepod-Scope`: `*` makes
the caller unrestricted, and any other value is a space-separated list of scope names.
A missing or empty header SHALL give the caller no scopes. Names the API does not know
SHALL be ignored.

#### Scenario: An unrestricted caller

- **WHEN** a request carries `X-Freepod-Scope: *`
- **THEN** every route the caller's account may use is open to it

#### Scenario: A missing header fails closed

- **WHEN** an authenticated request carries no `X-Freepod-Scope`
- **THEN** only the routes that need no scope are open to it

#### Scenario: An unknown scope

- **WHEN** a request carries `X-Freepod-Scope: deployments:custom:write billing:read`
- **THEN** it is authorized as if it carried `deployments:custom:write` alone

### Requirement: Scopes name an area and an action, and write implies read

Scope names SHALL have the form `<area>:read` or `<area>:write`, except `admin`. The
areas SHALL be `account`, `git`, `deployments` and `deployments:custom`. A `write` scope
SHALL open everything its area's `read` scope opens.

#### Scenario: Write includes read

- **WHEN** a caller with only `git:write` lists the account's GitHub repositories
- **THEN** it succeeds

#### Scenario: Read does not include write

- **WHEN** a caller with only `git:read` creates a repository
- **THEN** it receives `403` naming `git:write`

### Requirement: Reads that return secrets or other people's data need write

A route SHALL need its area's `write` scope, even when it changes nothing, when its
response holds a credential, a variable's value, an application's log output, or other
people's email addresses. The `read` scopes SHALL open only descriptions of the
account's resources.

#### Scenario: Database credentials

- **WHEN** a caller with only `deployments:read` requests a deployment's database
  connection details
- **THEN** it receives `403` naming `deployments:write`

#### Scenario: A deployment's description

- **WHEN** a caller with only `deployments:read` reads a deployment, its releases and
  its builds
- **THEN** each request succeeds

### Requirement: Identity reads need no scope

`GET /api/me`, `GET /api/me/handle` and `GET /api/me/tos-acceptance` SHALL be open to
every authenticated caller, whatever its scopes, so that any client can tell whom it
acts for and whether that account can deploy.

#### Scenario: A scoped client checks who it is

- **WHEN** a caller with only `git:read` requests `GET /api/me`
- **THEN** it receives the account it acts for

### Requirement: The account scopes cover the account itself

`account:read` SHALL open the account's profile, subscriptions and usage. `account:write`
SHALL be required to claim a handle, accept terms of service, change a subscription,
delete the account, connect or disconnect GitHub, and submit feedback.

#### Scenario: Accepting new terms needs account write

- **WHEN** a caller with `deployments:custom:write` but no account scope posts to
  `/api/me/tos-acceptance`
- **THEN** it receives `403` naming `account:write`

#### Scenario: Reading usage

- **WHEN** a caller with `account:read` reads the account's usage
- **THEN** it succeeds

### Requirement: The deployment read scopes cover descriptions of deployments and keys

`deployments:read` or `deployments:custom:read` SHALL be required to read deployments,
their releases, builds, build logs and linked source, to check a hostname
(`GET /api/hostnames/{value}`), and to read the account's SSH keys.

#### Scenario: A read-only caller reads a deployment

- **WHEN** a caller with only `deployments:read` reads a deployment and its builds
- **THEN** each request succeeds

#### Scenario: No deployment scope

- **WHEN** a caller with only `git:write` lists the account's deployments
- **THEN** it receives `403` naming the deployment read scopes

### Requirement: The deployment write scopes cover changes and secret-bearing reads

`deployments:write` or `deployments:custom:write` SHALL be required for every other
route under `/api/users/{user_id}/deployments` and `/api/users/{user_id}/ssh-keys`,
and for `POST /api/artifacts`. These include the reads of variables, of database,
bucket and SFTP credentials, of application and HTTP logs, and of access lists.

#### Scenario: Deploying with the narrow write scope

- **WHEN** a caller with only `deployments:custom:write` uploads an artifact, creates a
  `custom` deployment and starts a build for it
- **THEN** each request succeeds

#### Scenario: A read-only caller cannot stop an app

- **WHEN** a caller with only `deployments:read` stops a deployment
- **THEN** it receives `403` naming `deployments:write` and `deployments:custom:write`

#### Scenario: A read-only caller cannot read the logs

- **WHEN** a caller with only `deployments:read` requests a deployment's log
- **THEN** it receives `403`

### Requirement: The custom deployment scopes reach only custom deployments

A `deployments:custom` scope SHALL open a route only for deployments of the product
whose slug is `custom`. A caller holding neither `deployments:read` nor
`deployments:write` SHALL see only `custom` deployments: listings omit the others, and
a route naming one answers `404` as if it did not exist. For a deployment the caller
can see, the route's scope check SHALL apply, answering `403` when only a
`deployments:custom` scope would open the route.

#### Scenario: A studio's agent lists deployments

- **WHEN** an account owns a `custom` deployment, a Nextcloud and an App Studio, and a
  caller with only `deployments:custom:write` lists its deployments
- **THEN** the listing holds the `custom` deployment only

#### Scenario: Deleting a Nextcloud is not possible

- **WHEN** a caller with only `deployments:custom:write` deletes the account's Nextcloud
- **THEN** it receives `404`, and the Nextcloud is untouched

#### Scenario: Read everything, change only custom

- **WHEN** a caller with `deployments:read` and `deployments:custom:write` reads the
  account's Nextcloud and then stops it
- **THEN** the read succeeds and the stop receives `403` naming `deployments:write`

#### Scenario: Creating another product

- **WHEN** a caller with only `deployments:custom:write` creates a deployment of Nextcloud
- **THEN** it receives `403` naming `deployments:write`

### Requirement: The git scopes cover the GitHub integration's use

`git:read` SHALL open the account's Git connections, GitHub installations and
repository list. `git:write` SHALL be required to create repositories, mint Git
credentials, and, together with a deployment write scope, link a repository to a
deployment, since building a repository reads its code. Connecting and disconnecting GitHub SHALL need `account:write` instead.

#### Scenario: Linking a repository needs git write

- **WHEN** a caller with `deployments:custom:write` but no git scope links a GitHub
  repository to one of its `custom` deployments
- **THEN** it receives `403` naming `git:write`

#### Scenario: Minting a Git credential

- **WHEN** a caller with `git:write` mints a GitHub credential for the account
- **THEN** it succeeds

#### Scenario: Disconnecting GitHub with only git write

- **WHEN** a caller with `git:write` but no account scope disconnects GitHub
- **THEN** it receives `403` naming `account:write`

### Requirement: Administration needs the admin scope

An account SHALL act as an administrator only through a caller holding the `admin`
scope. Without it, an administrator's request SHALL be authorized as an ordinary
user's: admin-only routes refuse it, other accounts' resources are refused, public
listings omit what only administrators see, and `GET /api/me` reports `is_admin` false.
`admin` SHALL add to the area scopes, not replace them: acting on another account's
resources needs `admin` and the area scope the route needs.

#### Scenario: An administrator's narrow token

- **WHEN** an administrator's caller with only `deployments:write` reads another
  account's deployment
- **THEN** it receives `403`

#### Scenario: Admin alone does not open an area

- **WHEN** an administrator's caller with only `admin` reads another account's
  deployment
- **THEN** it receives `403` naming the deployment read scopes, while admin-only routes
  are open to it

#### Scenario: An administrator's session

- **WHEN** an administrator reads another account's deployment with a session
- **THEN** it succeeds, as today

### Requirement: Every authenticated route declares its scope, and undeclared routes admit only unrestricted callers

Every API route that resolves a caller SHALL declare the scopes that open it, or that it
needs none. A route without a declaration SHALL admit only callers with `*`. The API's
tests SHALL fail when an authenticated route has no declaration.

#### Scenario: A route added without a declaration

- **WHEN** a new authenticated route is added without declaring a scope, and a caller
  with every named scope but not `*` requests it
- **THEN** it receives `403`
- **AND** the API's route convention test fails

### Requirement: A missing scope is refused with 403 naming it

A request whose scopes do not open a route SHALL receive `403` with a JSON `detail` that
names the scope or scopes that would. The refusal SHALL NOT carry a
`WWW-Authenticate` header, which the platform edge alone uses for its group refusal.

#### Scenario: The refusal a client reports

- **WHEN** a caller without `account:write` deletes the account
- **THEN** it receives `403` with a `detail` naming `account:write` and no
  `WWW-Authenticate` header

### Requirement: Scopes do not affect anonymous routes

Routes that serve anonymous callers SHALL serve an authenticated caller whatever its
scopes, shaped by who the caller is as today, except for what needs `admin`.

#### Scenario: Browsing the catalog with a narrow token

- **WHEN** a caller with only `git:read` requests `GET /api/products`
- **THEN** it receives the catalog an ordinary signed-in user sees
