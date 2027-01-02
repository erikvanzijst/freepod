---
name: deploy-to-freepod
description: Deploy a web app to freepod.eu using the `freepod` CLI — it builds a container from source with no Dockerfile and serves it on its own HTTPS hostname. Use when asked to deploy, ship, host, or put a web app online; when adapting an existing codebase to run on Freepod; or when the user mentions freepod, `freepod deploy`, or `.freepod.json`. Also read it *before* designing a new app that will be deployed there, because the platform's constraints (bind `$PORT`, no disk, one HTTP process) decide whether an app can run at all.
---

# Deploying to Freepod

Freepod takes a source directory, builds it into a container image, and serves
it at a hostname over HTTPS. No Dockerfile is required — [Railpack](https://railpack.com)
detects the stack — but a project that has one is built from it instead, so read
*Which builder runs* before deploying a repository that ships a Dockerfile. The
whole workflow is:

```bash
freepod login      # once; the user approves it in their browser
freepod init       # name the app, claim its hostname, write .freepod.json
freepod deploy     # pack, upload, build, release
```

The full documentation, including the CLI reference, is at
https://freepod.eu/docs/developers.

Deployment is not the hard part. **Fitting the platform's constraints is**, and
they are strict enough to rule some applications out entirely. Read the next
section before you write or port any code.

## Does the app fit? Check before writing code

Five constraints. Each one produces a deployment that builds fine and then does
not work.

**1. The app must bind `0.0.0.0:$PORT`.** The platform assigns the port and
passes it in the environment. An app that hardcodes a port receives no traffic.
Read it as `process.env.PORT`, `os.environ["PORT"]`, `os.Getenv("PORT")` —
whatever your language spells it — and bind `0.0.0.0`, never `127.0.0.1`.

**2. There is no persistent disk.** Anything the app writes to its own
filesystem is gone at the next restart and at every release. This rules out
SQLite, local file uploads, on-disk session stores, and any cache whose loss
matters.

**3. There is a PostgreSQL database, and nothing else.** Every deployment gets
its own database (below) and its own private S3 bucket (below). There is no
MySQL, no Redis, and no way to run one — anything that would be a second process
is ruled out by constraint 5. An app that needs a cache or a queue must either
use the database for it or drop the requirement.

**4. Runtime configuration goes through `freepod var`, not through files.**
An app that needs an API key at request time reads it from the environment, and
you put it there with `freepod var set`:

```bash
freepod var set LOG_LEVEL=debug          # sets it and rolls the deployment
freepod var set STRIPE_KEY --secret      # prompts without echo; write-only
freepod var list                         # secrets show as <hidden>
```

Setting a var rolls the deployment, because that is what makes it take effect.
Several in one command produce one rollout, and `--stage` records them for the
next deploy instead. Before the first `freepod deploy` there is nothing to roll:
the vars are saved and go out with it.

These reach the *running* container only. A variable the build itself has to
read goes in a `railpack.json` — see *Variables the build needs*.

**Never put a credential in a file you commit, and never hardcode one.** Ask
the user to run `freepod var set KEY --secret` themselves — a value passed as
`KEY=value` on a command line is in the shell history, and a value you write
into the repository is in the registry image forever. A var marked `--secret`
is write-only: the platform never returns it, so nothing — not the CLI, not
you — can read it back.

Some names are reserved because the platform sets them: `PORT`,
`FREEPOD_DEPLOYMENT_ID` (the deployment's own id), the `AWS_*`
and `S3_*` object-storage credentials, `BUCKET_NAME`, and anything starting
with `CAELUS_` or `RAILPACK_`. `freepod var set` refuses them.

`DATABASE_URL` and the `PG*` variables are **not** refused today, but setting
one achieves nothing: the platform's own values are applied after your vars, so
yours is silently overridden. Never set them.

**5. One HTTP service per deployment.** No sidecars, no worker processes, no
scheduled jobs. If the app is a stack of cooperating services, only one of them
can live here.

If the app fails any of these and cannot be adapted, say so before building
anything. That is a more useful answer than a deployment that comes up broken.

## The database

Every deployment gets its **own PostgreSQL 18 database** and a role that owns
it. Nothing to provision, enable or configure — the credentials are already in
the environment:

```
DATABASE_URL                 postgresql://<role>:<password>@<pooler>:6432/<db>
PGHOST  PGPORT  PGUSER  PGPASSWORD  PGDATABASE
```

`DATABASE_URL` is what an ORM or driver wants; the `PG*` variables are what
libpq, `psql` and `pg_dump` read with no arguments. **Read them from the
environment** — the database and role names are derived from the deployment's
id and are not guessable, and the password is rotated by the platform, not by
you.

```python
import os, psycopg
with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    conn.execute("CREATE TABLE IF NOT EXISTS visits (id serial primary key)")
```

### What you own, and what you cannot do

You own the database: schemas, tables, indexes, and PostgreSQL's **trusted**
extensions (`pgcrypto`, `uuid-ossp`, `citext`, …) all work. You cannot create a
second database, install untrusted extensions (anything needing superuser), or
reach another deployment's data — every tenant database has `CONNECT` revoked
from `PUBLIC`.

Three settings are applied to your role and re-applied on every deploy:

| Setting                               | Value | Can you change it?                 |
|---------------------------------------|-------|------------------------------------|
| `statement_timeout`                   | 30s   | yes, per transaction (`SET LOCAL`) |
| `idle_in_transaction_session_timeout` | 60s   | yes, per transaction (`SET LOCAL`) |
| `temp_file_limit`                     | 64MB  | **no**                             |

A query killed at 30s is your own timeout, not a platform fault. If a migration
or a report legitimately needs longer, raise it in the transaction that runs it:

```sql
BEGIN;
SET LOCAL statement_timeout = '5min';
-- long-running statement
COMMIT;
```

### The pooler

`DATABASE_URL` points at a pooler in **transaction mode**: each transaction may
run on a different server connection. Nothing set outside a transaction
survives it, so do not use session-level `SET`, `LISTEN`/`NOTIFY`, session-level
advisory locks, `WITH HOLD` cursors or temporary tables. Prepared statements
work.

**Do not pass settings when connecting.** Only `application_name`,
`client_encoding`, `DateStyle`, `IntervalStyle`, `TimeZone`,
`standard_conforming_strings`, `search_path` and `default_transaction_read_only`
are accepted as connection parameters. Anything else either fails every
connection or is silently ignored:

- a setting sent as its own parameter — node-postgres's
  `new Pool({ statement_timeout })`, for example — fails with
  `unsupported startup parameter: statement_timeout`, and the app cannot reach
  its database at all;
- a setting inside `options` — `PGOPTIONS=-c statement_timeout=10s`, or
  `?options=...` in the URL — is dropped without an error, and the default stays.

Use `SET LOCAL` inside the transaction instead.

### Migrations

There is no release phase and no way to run a one-off command against the
database, so you'll need to run migrations run at startup, before the server binds.
E.g.:

```procfile
web: sh -c 'alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port $PORT'
```

### The storage limit

The database may use 1 GiB to start with. The account owner can raise that to
10 GiB on the dashboard, with **Change limits** in the app's details; there is no
command for it. A higher limit costs nothing by itself, applies without a
restart, and can't be lowered afterwards. Crossing the limit changes what the
database will do:

| Usage     | quota_state | What your app sees                                              |
|-----------|-------------|-----------------------------------------------------------------|
| under 80% | ok          | nothing                                                         |
| 80%       | warned      | nothing — the account owner gets an email                       |
| **100%**  | readonly    | writes fail: `cannot execute INSERT in a read-only transaction` |
| **150%**  | blocked     | connections are refused entirely                                |

Falling back under the limit reverses each step within about a minute.

Two things make the ceiling harder than it looks: deleting rows does not shrink
a table on its own, and a read-only database refuses `VACUUM` — so a full
database cannot be emptied out of trouble from inside. Treat the limit as a
design constraint, and check usage from the app itself:

```sql
SELECT pg_size_pretty(pg_database_size(current_database()));
```

You can also check the current usage from the CLI with `freepod db status`.

### Backups

There are none you can reach — no snapshot, no restore, no support request.
An accidental `DROP TABLE` is gone. If the data matters, export it to the
deployment's bucket on a schedule you control. Deleting the deployment revokes
access immediately and destroys the data after a short retention period.

A one-off dump is available from your machine — `freepod db proxy` plus a local
`pg_dump` (see Debugging it).

### Debugging it

You can reach the database from your machine over the platform's SSH edge, with
one SSH key registered on your account (`freepod key add`) and `ssh` on your
PATH:

- `freepod shell <tool>` runs the platform's own PostgreSQL tools — `psql`,
  `pg_dump`, `pg_restore` — against your database and streams the result here.
  Nothing to install, no tunnel to hold. **This is the one to reach for.**
- `freepod db shell` opens an interactive `psql` session server-side. Same
  tools, driven by a human at a terminal rather than by you.
- `freepod db proxy` forwards a local port and prints a connection URL for the
  local end, for when the client has to be a local one — an IDE, a GUI, a tool
  that is not in the platform's toolbox.

`freepod log` is still the first move for *application* errors. These are the
errors worth recognizing:

| What you see                                               | What it means                                                                  |
|------------------------------------------------------------|--------------------------------------------------------------------------------|
| `cannot execute INSERT in a read-only transaction`         | you are at 100% of the storage limit                                           |
| `bouncer config error` at connect                          | the role cannot log in — over 150%, or the deployment was deleted              |
| `connection was closed in the middle of operation`         | the server connection went away mid-query; retry, and check the two rows above |
| `password authentication failed`                           | you are not using `DATABASE_URL` / `PG*` from the environment                  |
| `permission denied to create database`                     | expected: you get exactly one                                                  |
| `must be superuser to create this extension`               | that extension is untrusted; only trusted ones are installable                 |
| `canceling statement due to statement timeout`             | your own 30s limit; raise it with `SET LOCAL` if the work is legitimate        |
| `unsupported startup parameter: <name>` at connect         | the driver sends a setting when connecting; see *The pooler* above             |

A one-off query needs neither a tunnel nor a local client: `freepod shell
"psql -Atc 'select count(*) from users'"` runs it in the platform's own client
and prints the result. (`freepod db shell` answers the same question
interactively, which is for a human at a terminal, not for you.) **Do not add REST
endpoints that print environment variables or the connection string** — they
would be on the public internet. Print what you need to the log instead, where
only you can read it.

The most likely first thing you reach for is a dump, and it is one command.
`pg_dump` runs in the platform's toolbox and streams to your standard output:

```bash
freepod shell pg_dump > backup.sql
freepod shell pg_dump -Fc > backup.dump   # custom format, for pg_restore
```

Restoring goes back the same way, over standard input:

```bash
freepod shell psql < backup.sql
freepod shell 'pg_restore -d "$PGDATABASE"' < backup.dump
```

Quote only what your own shell would otherwise act on: `$PGDATABASE` is set on
the far side, so it has to arrive unexpanded rather than being resolved here,
where it is empty. Plain flags such as `-Fc` need nothing — everything after
the first word is the remote command's.

Take the dump *before* anything destructive — a schema change you are unsure
of, a bulk delete, a migration you have not run against real data. It costs one
command, and there is no undo on the other side.

`freepod db proxy` is the fallback for a client that must run locally: hold the
tunnel in one terminal and point the local client at the URL it prints from
another.

```bash
# terminal 1 — prints the URL, holds the tunnel until Ctrl+C
freepod db proxy

# terminal 2 — a local client, against the URL terminal 1 printed
psql "postgresql://…@localhost:5432/<db>"
```

## Object storage: the other place state can live

Every deployment is also given its own **private S3 bucket** on the platform's
Garage instance — the right home for anything large or file-shaped, and for the
exports the database has no backups for. There is nothing to enable, provision,
or configure — the credentials are in the container's environment under the
names an S3 SDK already looks for:

```
AWS_ACCESS_KEY_ID          AWS_ENDPOINT_URL_S3     S3_BUCKET
AWS_SECRET_ACCESS_KEY      AWS_ENDPOINT_URL        BUCKET_NAME
AWS_REGION / AWS_DEFAULT_REGION
```

> **The bucket name is in `S3_BUCKET` (or its alias `BUCKET_NAME`), which is
> not an `AWS_*` variable and has no AWS convention behind it.** This is the
> single most guessable-wrong fact on this page. Everything else an SDK picks
> up on its own; the bucket name it cannot.

In Python that is the whole of it:

```python
import boto3, os
s3 = boto3.client("s3")                    # reads AWS_* from the environment
s3.put_object(Bucket=os.environ["S3_BUCKET"], Key="hello.txt", Body=b"hi")
```

Three things worth knowing:

- **Path-style addressing.** The endpoint serves `…/bucket/key`, not
  `bucket.host/key`. boto3 selects this automatically for a custom endpoint.
  The JavaScript v3 client does not: pass `forcePathStyle: true`, and also
  `requestChecksumCalculation: 'WHEN_REQUIRED'` — without it every presigned
  upload URL carries an empty-body checksum and uploads fail with `InvalidDigest`.
- **Presigned URLs work in a browser.** The endpoint is publicly reachable, so
  a URL the app signs can go straight to an end user for download or upload,
  and the bytes never pass through the container. CORS is preconfigured,
  including the `ETag` exposure that multipart uploads need.
- **User metadata keys come back capitalized.** `Metadata={"owner": "alice"}`
  is returned as `{"Owner": "alice"}`; read keys case-insensitively.

From this machine, `freepod bucket` reaches the same bucket directly. No key
or `ssh` is needed, and it works while the app is down. Use it to inspect
what the app stored, to seed it, or to pull a backup down. The running app
still gets its credentials from the environment above, never from the CLI.

```bash
freepod bucket status                      # bucket, endpoint, usage; --show-secret for the key
freepod bucket ls -l :uploads              # -r lists the whole tree
freepod bucket cp ./seed :seed             # directories copy recursively, no flag
freepod bucket cp :exports ./exports       # and back
freepod bucket rm -r :tmp                  # a prefix needs -r; there is no undo
freepod bucket link :exports/report.pdf    # presigned GET for 1h; --put, --expires 2d
```

Mark the bucket's side with `:` (`:` alone is the root). Copies overwrite
without asking, and `rm` cannot be undone, so confirm with the user before
deleting or overwriting anything the app wrote.

### The bucket's storage limit

The bucket may hold 10 GiB to start with, and at most 1,000,000 objects.
`freepod bucket status` shows how much of both is in use. The account owner can
raise the size to 100 GiB on the dashboard, with **Change limits** in the app's
details; there is no command for it. A higher limit costs nothing by itself,
applies without a restart, and can't be lowered afterwards. The number of objects
is fixed.

A full bucket refuses uploads. Reading, listing and deleting keep working, and
deleting objects makes room right away. The account owner gets an email at 80%,
and again when the bucket is full.

> **A full bucket looks like wrong credentials.** The upload fails with a 403
> `AccessDenied`, and only the message tells them apart: `Bucket size quota is
> reached`, or `Object quota is reached` for the number of objects. Log the
> message, not just the code, and read it before touching any keys. A presigned
> upload gets the same 403 in the browser, where your app never sees it.

## Signing users in: "Sign in with Freepod"

An app that needs to know **who** is calling does not have to build signup,
login, password reset or email verification. Opt in, and the platform puts
every request through a Freepod sign-in first and hands the app the user's
identity in request headers. Anyone with a Freepod account can sign in —
registration is open — and each person is asked once per app whether to share
their name and email with it. Add `auth` to `.freepod.json`, next to its other
keys, and run `freepod apply`:

```json
"auth": { "enabled": true, "public": ["^/$", "^/static/"] }
```

Every request that reaches the app then carries:

```
X-Freepod-User      stable account id — key your users table on THIS
X-Freepod-Email     verified email address — can change; do not use as a key
X-Freepod-Name      display name, percent-encoded UTF-8 (decode before showing)
X-Freepod-Username  the user's Freepod handle, never changes (absent until they claim one)
```

`Remote-User` and `X-Forwarded-User` carry the account id too, and
`X-Forwarded-Email` the email, for frameworks that already read those.

> **This is authentication, plus at most a list of who may sign in.** By
> default every Freepod account can sign in to an auth-enabled app. With
> `"auth": {"enabled": true, "access": "listed"}`, only the owner and the people
> the owner adds under **Access** on the dashboard can; the list changes without
> a redeploy, and the app never sees it. Either way, whether a signed-in user
> may see a given list, document or admin page is the app's decision, made from
> `X-Freepod-User`.

What to know when writing the app:

- **Trust the headers only from the platform.** The platform strips any copy a
  client sends, on every deployment, so in production they are always
  genuine. Never accept them from anywhere else (for example a proxy you run
  yourself in front of the app).
- **`public` paths are served without signing in.** Patterns are
  [RE2](https://github.com/google/re2/wiki/Syntax) regexes matched against the
  path only (never the query string); `^/$` is just the landing page,
  `"^/"` makes the whole app optional-login. On a public path the headers are
  present when the visitor happens to be signed in and absent otherwise, so a
  landing page can show "Sign in" or "Hello, Alice". Lookarounds and
  backreferences are not RE2 — `freepod deploy` refuses them.
- **Signing in and out are links, not code.** `/.freepod/auth/login?rd=/path`
  signs in and returns to `/path`; `/.freepod/auth/logout?rd=/` signs out of
  this app *and* ends the Freepod sign-in (the user confirms on Freepod's
  page), then returns to `/`. The next sign-in asks for credentials, so the
  same link is how a user switches to another account — offer it on any
  "you don't have access" page. Other apps the user is signed in to stay
  signed in. Everything under `/.freepod/auth/` belongs to the platform and
  never reaches the app.
- **Browser page loads are redirected to sign in; everything else gets
  `401`.** A `fetch()` from a single-page app without a session, or with one
  that expired (sessions last 7 days), receives `401` rather than an HTML
  redirect — handle it by navigating to `/.freepod/auth/login`. A form `POST`
  after expiry also gets `401`.
- **The app never sees the session cookie** and never needs to: there is no
  token to validate and nothing to store. Don't set cookies whose names start
  with `__Host-freepod_`; the platform removes them.
- **Locally there is no sign-in.** Simulate it by sending the headers yourself:

  ```bash
  curl -H 'X-Freepod-User: dev-user-1' -H 'X-Freepod-Email: dev@example.com' \
       -H 'X-Freepod-Name: Dev%20User' http://localhost:$PORT/
  ```

  or have the app fall back to a fixed development identity when an env var you
  control (not a header) says it is running locally.

## Sharing a site with other apps

Platform hostnames (`myapp-{handle}.freepod.app`) are on `freepod.app`, a
different site from Freepod itself. `freepod.app` is not on the
[Public Suffix List](https://publicsuffix.org), so each app is its own origin
but the same site as every other user's app. Protections keyed on the site do
not separate apps. Whether that matters depends on the app, but weigh it when
choosing cookies, response headers and CSRF defenses:

- Other apps' pages are `same-site`, so `SameSite` cookies don't stop them.
  A CSRF check has to compare against the app's own origin.
- Any app can set `Domain=freepod.app` cookies that this app receives. Only
  `__Host-` names are guaranteed to be the app's own, and that includes the
  framework's session and CSRF cookies.
- A cookie with `Domain=freepod.app`, a CORS rule that allows `*.freepod.app`,
  or framing allowed by default all extend to every other user's apps.
- Uploaded HTML or SVG shown inline from the app runs on that shared site.

Sign in with Freepod already treats a data-changing request from another
origin's page as signed out. Requests authenticated by the app's own cookies
are the app's to check. An app on its own custom domain is its own site.

## A static site needs no server

HTML, CSS, images and fonts with no server logic deploy as they are: put
`index.html` at the project root, or the whole site in `public/`, and run
`freepod deploy`. The platform serves the files itself, binding `$PORT`, with
`/filename` answered by `filename.html` and a missing page by `404.html` if there is
one.

Add no `package.json`, `Procfile` or server for such a site. Any language
manifest at the root, `package.json` included, makes the build treat the
project as an app of that language instead, which then needs a start command
of its own. The exception is a Vite, Astro, Create React App or Angular
single-page app with a `build` script and no `start` script: its build output
is served the same way.

## Make the start command explicit

Railpack infers a start command from the source tree. The inference is good but
it is a guess, and a wrong guess costs a build cycle you cannot debug from
logs. Remove the guess with a `Procfile` at the project root — it takes
precedence, and it works whatever the language:

```procfile
web: <the command that starts your server, binding 0.0.0.0:$PORT>
```

```procfile
web: uvicorn main:app --host 0.0.0.0 --port $PORT      # Python / ASGI
web: gunicorn -b 0.0.0.0:$PORT app:app                 # Python / WSGI
web: node server.js                                    # Node
web: ./server                                          # compiled binary
```

Railpack still handles dependency installation from whatever manifest it finds
(`requirements.txt`, `pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`,
…). The `Procfile` only pins the last step.

## Which builder runs

A file named `Dockerfile` in the **project root** takes the build over. The
platform builds that Dockerfile and does not detect the stack. Anything else is
detected as before. The first line of the build log says which one ran.

There is no opt-out and no fallback: a Dockerfile that fails to build fails the
deploy. If a repository ships a Dockerfile you do not want used, rename it or
exclude it with `.freepodignore`.

What changes when the Dockerfile takes over:

- **`railpack.json` and `Procfile` stop applying.** They are Railpack's input,
  and Railpack did not run. Build variables declared there are not passed to
  the Dockerfile — bake the value into the Dockerfile itself.
- **The port contract does not change.** The image must still bind
  `0.0.0.0:$PORT`. A Dockerfile that hardcodes a port builds and deploys and
  then serves nothing; the build log warns when the image's declared ports do
  not include the platform's.
- **A `# syntax=` directive is ignored.** The platform pins the Dockerfile
  frontend, so a directive naming another one has no effect. Dockerfiles
  needing a syntax feature newer than the pinned frontend will fail.
- **`RUN --security=insecure` and `network=host` are unavailable** and fail
  with BuildKit's own error.
- **Base images are pulled from wherever the Dockerfile names them.** A Docker
  Hub base image is pulled anonymously and can hit that registry's rate limits.

Everything else is unchanged: the same size limit on the upload, the same
runtime constraints, and `freepod var` still supplies the running container's
environment.

## Variables the *build* needs

`freepod var` is runtime only: its values reach the running container and do
not exist while the image is being built. `freepod deploy` takes no build
flags. None of this applies to a project built from its own Dockerfile — see
*Which builder runs* — which is built with its own `ARG` defaults. So a project
whose *build* reads configuration — a Vite config branching
on `process.env.FEATURE`, a static site baking in an API base URL, anything you
would have passed to `docker build --build-arg` — needs one of two mechanisms:
`dotenv` files, or vars declared in `railpack.json`. They do not overlap, and
which one works is decided by how the code reads the  value, not by preference.

### Dotenv files

These are ordinary files in the source tree. Nothing on the platform reads
them; only your own tooling does. `.env` and `.env.<mode>` ship with the
upload, while `.env.local` and `.env.*.local` are excluded by default and never
leave your machine. Because `vite build` and `next build` run in production
mode, a committed `.env.production` is picked up on the platform and ignored by
your local dev server, with no `.local` file needed — the idiomatic way to give
a static site a different `API_BASE_URL` in production than in development.

Two things about them surprise people:

- **A dotenv file creates no environment variables.** Vite, for instance, maps
  only `VITE_`-prefixed entries into `import.meta.env` for the client bundle;
  inside `vite.config.ts`, `process.env.FOO` and even `process.env.VITE_FOO`
  are `undefined`. A build that reads `process.env` needs `railpack.json`.
- **A gitignored dotenv file never reaches the build**, with no warning, since
  the upload honors `.gitignore` and most projects ignore `.env`. Commit a
  `.env.production` rather than un-ignoring `.env`, which is local
  configuration and may hold credentials.

### `railpack.json`

A `railpack.json` at the project root puts real environment variables into the
build step's container, which is what `process.env` and `os.environ` read:

```json
{
  "$schema": "https://schema.railpack.com",
  "steps": { "build": { "variables": { "SIMPLE_MODE": "true" } } }
}
```

This merges with Railpack's detection rather than replacing it: the build step
keeps the command, inputs and caches it would have had, and gains the variable.

Two spellings look right and do nothing: a top-level `"variables"` or `"env"`
object is silently ignored — the variable has to sit under the step.

### Neither one takes a secret

A dotenv file is committed to your repository and compiled into the image; a
`railpack.json` is committed too. `freepod var set --secret` keeps a value out
of both, but it is runtime-only by design — the platform has no build-time
secret mechanism at all today. A build that genuinely needs a credential (a
private package registry token, say) cannot run on Freepod as-is. Say so rather
than committing the token.

## The procedure

### 1. Confirm authentication before anything else

```bash
freepod whoami
```

Exit code 0 means signed in. Exit code 3 means not: sign in yourself. The user
only has to approve it in their browser. `freepod login` blocks until they
do, which is longer than most command timeouts, so run it in the background
and read what it prints:

```bash
freepod login > /tmp/freepod-login.log 2>&1 & echo $! > /tmp/freepod-login.pid
sleep 3; cat /tmp/freepod-login.log
```

- If it opened a browser, tell the user to finish signing in there.
- Otherwise (in a container, over SSH) it prints a URL. Give the user that
  exact URL and ask them to open it and approve; the link carries the code.

`freepod login` waits for the approval itself and exits once it has it, so wait
for that process to exit, then read its last lines; `Signed in as …` means
done. Wait in steps short enough for your command timeout, and repeat while
the log does not yet say `Signed in as`:

```bash
timeout 100 sh -c 'while kill -0 $(cat /tmp/freepod-login.pid) 2>/dev/null; do sleep 3; done'; tail -3 /tmp/freepod-login.log
```

Do not stop to wait for the user to say they approved: keep waiting. If the
log says the code expired, start again from `freepod login`.

### 2. Initialize the project

`freepod init` asks for the app's name, offering the directory's, and then for
its hostname, offering the name as a label. To run it without prompts, give
both:

```bash
freepod init --name "My app" --hostname myapp
```

It creates the deployment, which serves a placeholder until the first deploy,
and returns without waiting for it to be provisioned. Vars can be set right
away. A name already used by one of the account's apps is refused.

A bare hostname label is completed with the account's handle
(`myapp` → `myapp-{handle}.freepod.app`), and init prints the address.
The app name is letters, digits and hyphens, at most 34 characters, with no `--`
and not starting with `preview-`. A value containing a dot is taken as already
qualified, for a custom domain
pointed at the platform with a CNAME to `freepod.app` — or, for a root domain
such as `example.com`, with A/AAAA records carrying the addresses `freepod.app`
resolves to (flattened CNAME or ALIAS records work too; proxying must be off).
Certificates are issued either way.

This writes `.freepod.json`, which records the deployment this directory
belongs to. It is meant to be committed. To change the app's settings, add them
to the file — `name`, `description`, `icon` (a path to a PNG, JPEG or WebP of
at most 256 KiB), `auth`, `hostname` — and run `freepod apply`, which sends
them without building and prints what changed. `freepod deploy` sends them too,
with the build. The file must never hold `image`. Keys in the file are managed
by it: the dashboard shows them read-only. Do not run `init --force` on an
initialized project unless the user asks: it points the file at a new
deployment and leaves the old one running.

A checkout without `.freepod.json`, or one whose file was lost, does not need a
new deployment: `freepod link <name>` points it at the existing one and writes
back the settings the old file managed.

### 3. Verify locally — this step is not optional

**Every round trip through the platform costs minutes.** `freepod log` shows
what the app printed, but each fix found that way needs another build and
rollout. Every bug you do not catch locally becomes a bug you diagnose by
redeploying.

So run the app the way the platform will, and exercise it:

```bash
PORT=8080 <your start command>
curl -sS localhost:8080/           # and every other route that matters
```

If the app talks to S3, stub the client locally rather than skipping the path
entirely — a fake in-memory S3 in a test is enough to prove routing,
serialization and error handling before a build is spent on it.

### 4. Deploy

```bash
freepod deploy
```

Check the settings, create the deployment (first deploy only), pack, upload,
build, release. **Allow several minutes** — builds typically run one to three
minutes and the client waits up to 1800s for the build and 600s for the
rollout, so set a generous timeout on whatever runs it.
The build log streams to stderr. Stdout carries exactly one line, the live
address:

```bash
URL=$(freepod deploy)
```

Ship a new version by running it again.

### 5. Verify the deployed app

Do not report success because `deploy` returned. Exercise the live URL the way
you exercised localhost — at minimum a health endpoint and the primary write
path, since the S3 wiring is the part that could not be fully tested locally.

Then read `freepod log`. An application can answer requests correctly and still
be logging a failure on every one of them, and the log is the only place that
shows. It is also the fastest way to see that a redeploy actually took effect.

## The code on GitHub

Freepod can create the project's GitHub repository, and records which
repository a deployment is built from. Do this when the user asks to put the
project on GitHub or to link it to its repository; it is never needed to
deploy. Linking does not deploy on push: `freepod deploy` still builds the
local working tree.

```bash
freepod git status      # exit 0: connected; names the GitHub account, and this project's link
```

When it exits non-zero, run `freepod git connect`. It prints a link for the
user to open, which signs them in to Freepod and to GitHub, and waits until
they have authorized the Freepod GitHub App. Tell the user to open the link;
never ask for a GitHub password or token.

**A new repository**, from inside the project's git repository:

```bash
freepod git create              # private, named after the directory; NAME, --public, --owner ORG
git push -u origin HEAD
```

`git create` creates an empty repository, adds it as `origin` (`--remote`
names another), points this repository's git at Freepod for GitHub
credentials, and links the project's deployment to it. It refuses when the
remote name is taken. Pushing then needs no GitHub credentials on this
machine: git asks `freepod git credential`, which returns a one-hour token
for this one repository, so `freepod` must be on the `PATH` git runs with.
`freepod git setup` configures that for a repository cloned from GitHub;
skip it when the user's own git credentials for GitHub already work.

**An existing repository:**

```bash
freepod git link                # origin, the checked-out branch, and where .freepod.json sits
freepod git link OWNER/NAME --branch main --path services/api
```

Without an argument and without a GitHub `origin`, it lists the repositories
the app can reach to pick from, on a terminal only. `freepod git unlink`
removes the link.

The Freepod GitHub App reaches only the GitHub accounts it is installed on.
When `create` or `link` says it is not installed on an account, the user
installs it under Git in their Freepod settings (**Add account**), then run
the command again.

## What gets uploaded

The working tree, minus `.git/`, minus your `.gitignore`, minus built-in
defaults that already cover the usual noise: `node_modules/`, `.venv/`,
`venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `target/`, `dist/`,
`build/`, `.DS_Store`, `*.swp`, `.env.local`, `.env.*.local`. You do not need
to re-exclude any of those.

Add a `.freepodignore` (same syntax as `.gitignore`, applied last) only for
things those rules miss. Two wrinkles:

- `dist/` and `build/` are excluded by default. If the project depends on a
  *committed* build output rather than building on the platform, re-include it
  explicitly or the image will be missing it.
- A negation must name the path: `!node_modules/patched.js` works, a bare
  `!patched.js` does nothing, and nothing under a directory you excluded
  yourself can come back — exclude `build/*` rather than `build/` if you need
  an exception.
- A gitignored file is absent from the build with no warning — `.env` is the
  common one, since almost every project ignores it. If a dotenv file is what
  the build reads, commit a `.env.production` rather than un-ignoring `.env`;
  see *Variables the build needs*.

## When it goes wrong

Start with `freepod status`. It says whether the deployment runs at all, which
release is live, and what has not been rolled out. A stopped deployment serves a
"stopped" page. You can lift only the owner's own stop, with `freepod start`:

- Stopped for maintenance: it returns to how it was once that ends.
- Stopped because nothing pays for it: this month's free allowance or the credit
  is used up. `freepod status` says until when. Deploying again, or creating
  another deployment, doesn't help. Tell the user what it says: only the
  account's owner can do something about it, on the dashboard.

| Symptom                               | What it means                                   | What to do                                                                                                                                                                |
|---------------------------------------|-------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Exit 3                                | Not authenticated                               | Sign in: *1. Confirm authentication*                                                                                                                                      |
| Exit 4, build log ends in an error    | Build failed                                    | The log is the whole story; `freepod builds log` prints it again, from the start, without rebuilding. `freepod builds` lists status and duration                        |
| Exit 5                                | Image built, rollout failed or timed out        | Usually the container exits at startup — check the start command and that it binds `0.0.0.0:$PORT`. `freepod releases` shows which release failed and which is still live |
| Deploy succeeds, requests hang or 502 | App is not listening where the platform expects | `freepod log` — then bind `0.0.0.0:$PORT`, not a hardcoded port and not `127.0.0.1`                                                                                       |
| Deploy succeeds, one endpoint 500s    | A runtime fault                                 | `freepod log -f`, then exercise the failing request                                                                                                                       |
| Writes 500 but reads work             | The database is at 100% of its storage limit    | `freepod log` shows `read-only transaction`; the exit is a higher limit, which the account owner sets on the dashboard, not a delete — see The database                   |
| Uploads fail with `AccessDenied`      | The bucket is at 100% of its storage limit      | If the message says `quota is reached`, the keys are fine: delete objects, or have the account owner raise the limit on the dashboard — see Object storage                |
| Every request 500s on a database call | Connections refused, or credentials not read    | `freepod log` — `bouncer config error` means the role cannot log in; `password authentication failed` means the app is not using `DATABASE_URL` from the environment      |
| Logs are clean but behavior is wrong  | What shipped may not be what you think          | `freepod shell ls -la /app` and `freepod shell env` — read the running container instead of theorizing about it                                                           |

**Read the logs first.** `freepod log` prints what the application wrote to
stdout and stderr. Reach for it before theorizing, before adding instrumentation,
and before redeploying — most runtime faults name themselves in a traceback that
is already there.

```bash
freepod log             # recent output, then exit
freepod log -f          # keep watching; then exercise the failing request
freepod log -r 4        # one release, including one that failed and was rolled back
freepod log --http -f   # the requests reaching the app, and the status each got
```

When a request misbehaves and the application logged nothing about it,
`freepod log --http` answers the question before it: whether the request
reached the deployment at all, and what status and size went back. Each line is
in Combined Log Format; `--json` adds the hostname and the request's duration.

`freepod releases` is where the number for `-r` comes from. It lists this
project's rollouts, most recent first, with the status of each, the image it
shipped, and a `*` on the one currently serving traffic:

```bash
freepod releases        # RELEASE  STATUS  CREATED  DURATION  IMAGE
```

The marked release is not always the newest one — a rollout that failed leaves
the previous release live — so this is also how you tell "my deploy failed and
the old version is still up" from "my deploy worked and the app is wrong",
which are different problems with the same symptom.

A failed deploy usually explains itself: `freepod deploy` already prints the tail
of the failed release's output alongside the platform's error, so a container
that died on startup tells you why without a second command. If you need more
than the tail, `freepod log -r <number>` reads that release in full — the lines
outlive the container, so a rollout that was rolled back is still readable.

Anything the app writes to stdout or stderr is captured, so print what you need
rather than building a way to fetch it. **Do not add a diagnostic HTTP endpoint
that reports environment variables or configuration** — it would be on the public
internet, and logs answer the same question privately.

Two things logs cannot tell you, because they are not the application's output:
whether the container is running at all, and what the platform did. For those,
`freepod deploy`'s own error and the deployment status are the record.

Give every app a `/healthz` from the start. It costs three lines and it
separates "the container is not running" from "the container is running and
the app is wrong."

### Reading the running container

`freepod shell` runs a command in the application container, the way `ssh host
<command>` does. **Always give it a command.** With none it opens an interactive
session, which you cannot drive — it will sit there holding the terminal.

```bash
freepod shell env                      # what the app actually got in its environment
freepod shell ls -la /app              # what the image shipped
freepod shell cat /app/config.yaml
freepod shell 'ps aux | head'          # quote a pipeline, or the local shell takes it
freepod shell "psql -Atc 'select 1'"   # a query, with no tunnel and no local client
```

It lands in the app's own working directory with the app's own environment, so
what it reports is what the app sees. The exit code is the command's — 127 for a
command the image does not carry — and its output is this terminal's, so
redirection and pipes work on both sides: `freepod shell cat /app/app.log >
local.log`, and `freepod shell psql < backup.sql` feeds it the other way. A
full-screen program needs a terminal, which `-t` allocates; nothing else does.

The PostgreSQL tools are the exception to "runs in the application container":
`psql`, `pg_dump`, `pg_restore` and `pg_isready` run in the platform's own
sidecar, against your database, whether or not your image carries a client — so
`freepod shell pg_dump > backup.sql` is a backup in one command. A deployment
with no database declines them by name rather than failing inside the tool.

This answers the questions logs cannot: which files actually shipped, which
environment variables actually arrived, whether the process is running at all.
It is **not** where you fix what you find. The container's filesystem is gone at
the next restart and at every release, so an edit made here is lost, invisible
to the next deploy, and a fix you cannot reproduce. Change the source and
redeploy.

It needs a registered key (`freepod key add`) and `ssh` on the PATH, like the
other SSH commands, and it reaches a container that is up even when the app
inside it is not.

### Copying files in and out

`freepod cp` moves a file or a whole directory either way. Mark the
deployment's side with a leading colon; the other side is local, and which one
is marked decides the direction.

```bash
freepod cp :/app/app.log ./app.log     # out, to read locally
freepod cp ./fixture.json :/app/       # in, for a one-off
freepod cp :/app/uploads ./uploads     # a tree, no recursion flag
```

Nothing needs to be installed in the image — the platform serves the transfer —
and a relative remote path means what it means in `freepod shell`. Directories
keep their structure and their files' modes; owners and timestamps do not
survive. Exactly one side must be marked: with neither or both it refuses
before connecting rather than guessing.

The same caveat as `freepod shell` applies with more force: **a file copied in
is gone at the next restart and at every release.** Use it to get data out, or
to try something for a moment, never to fix a deployment. Change the source and
redeploy.

## Command reference

| Command            | Purpose                                                                                                                                                              |
|--------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `freepod login`    | Sign in; the user approves it in a browser (*1. Confirm authentication*).                                                                                            |
| `freepod whoami`   | Report the authenticated account. Never starts a login.                                                                                                              |
| `freepod init`     | Create the app: name, hostname (`--name`, `--hostname`), deployment. Writes `.freepod.json`.                                                                         |
| `freepod link`     | Point this directory at an existing app: `freepod link <name-or-id>`; on a terminal without an argument, pick from a list.                                           |
| `freepod apply`    | Send `.freepod.json` (name, description, icon, `auth`, …) without building; prints what changed. Also rolls out staged vars. Same as `deploy --no-build`.          |
| `freepod deploy`   | Pack, build, release, together with `.freepod.json`. Prints the URL on stdout.                                                                                       |
| `freepod log`      | Read the application's output. `-f` follows, `-r N` pins one release, `-t` adds timestamps, `--http` shows the requests instead.                                     |
| `freepod shell`    | Run a command in the application container: `freepod shell env`. Always pass one — with no command it is interactive. Needs a registered key and `ssh`.              |
| `freepod cp`       | Copy a file or directory between here and the deployment: `freepod cp :/app/app.log ./app.log`. Mark the deployment's side with `:`; the direction follows. Needs a registered key and `sftp`. |
| `freepod builds`   | List this project's builds, most recent first. `builds log [BUILD]` prints the most recent (or the named) build's log to stdout; `-f` follows one still running.     |
| `freepod status`   | Report the deployment: address, state (running, stopped and why, failed with the platform's error), live release, sign-in, unapplied changes, storage usage. `--json` for a parseable object. Never prints credentials. |
| `freepod releases` | List this project's rollouts, newest first, marking the live one. Where `log -r N` gets its N.                                                                       |
| `freepod var`      | Read and change the app's environment: `var list`, `var get KEY`, `var set KEY=VALUE`, `var rm KEY`. `--secret` stores write-only; `--stage` defers the rollout.     |
| `freepod delete`   | Delete the deployment **and everything it stores**. Destructive; confirm with the user first, and note it prompts unless given `-y`.                                 |
| `freepod db`       | Read this deployment's database: `db status` reports database name, role, password (masked by default; `--show-password` reveals), and quota state. No host, no URL. |
| `freepod db shell` | Open an interactive `psql` session server-side; no local PostgreSQL client needed. Needs a registered key and `ssh`.                                                 |
| `freepod db proxy` | Forward a local port to the database and print a connection URL for the local end; the tunnel runs until Ctrl+C. Needs a registered key and `ssh`.                   |
| `freepod bucket`   | The deployment's S3 bucket, reached directly from here: `bucket status` (credentials, usage; `--show-secret`), `ls [-l] [-r]`, `cp`, `mv`, `rm [-r]`, `cat`, `link [--put] [--expires]`. Mark the bucket's side with `:`. |
| `freepod key`      | Register the SSH keys that identify you: `key add` (generates one if you name no file), `key list`, `key rm <fingerprint>`. The prerequisite for the SSH commands.   |
| `freepod git`      | GitHub: `git status`, `git connect` (the user approves a link), `git create` (new repository, remote and credentials), `git link [OWNER/NAME]`, `git unlink`. Pushing needs no GitHub credentials here. |
| `freepod logout`   | Forget the cached credential.                                                                                                                                        |

Exit codes: `0` ok, `2` usage, `3` not authenticated, `4` build failed,
`5` rollout failed, `1` anything else.
