# Design

## Context

- `config.py` hardcodes one issuer (`https://keycloak.freepod.eu/realms/freepod`) and
  derives the authorization, device and token endpoints from it by appending Keycloak's
  paths. `ENVIRONMENTS` pairs each environment with its API base and public client
  identifier (`freepod-cli-prod`, `freepod-cli-dev`).
- `auth.py` keeps one refresh token per environment in `tokens.json`
  (`{"version": 1, "environments": {"prod": {"client_id", "refresh_token", "stored_at"}}}`),
  written atomically at 0600 in a 0700 directory. `Session.authenticate()` refreshes it
  against `env.token_endpoint`, or logs in; `interactive=False` refuses instead of
  logging in. `Session.refresh()` rewrites the cache after every refresh.
- `api.py` `_renew()` handles a 401 `invalid_token`: `Session.refresh()`, else
  `Session.login()`, at most once per request.
- `freepod logout` calls `forget_environment()`; `login` and `whoami` print
  `credential_source`.
- `ui/docs/developers/ci-deploys.md` has CI write a copy of `tokens.json`, a secret
  holding the earlier format, into the runner's config directory.
- The issuer publishes a discovery document whose `authorization_endpoint`,
  `device_authorization_endpoint` and `token_endpoint` are the three paths `config.py`
  derives today.

## Goals / Non-Goals

**Goals:**

- The client redeems a credential without knowing the endpoint or the grant behind it.
- A credential source is a command anyone can write, in any language, without
  importing anything from the client.
- Nothing changes for a user who configures nothing, including users whose
  `tokens.json` predates this change.

**Non-Goals:**

- Shipping a helper other than the built-in one. A keychain helper can follow later.
- A way to print a record for use elsewhere. The built-in helper's entries are records,
  which is enough for the CI guide.
- Accepting an arbitrary issuer or API base. Environments stay a closed set
  (`cli-environments`); only the endpoints below the issuer are discovered.
- Revoking anything on the platform on `erase`.
- User documentation of helpers. Helpers are a mechanism internal to Freepod: users
  cannot issue the credentials a helper other than the built-in one would return. The
  protocol, the record format and the helper forms are documented for contributors in
  `cli/DEVELOPMENT.md`; user docs show only the CI recipe, without explaining it.

## Decisions

### D1. A credential is a token request, and the client is a generic token-request client

A record carries everything needed to redeem it: `environment`, `token_endpoint`, and
`request`, the form fields of an RFC 6749 token request. The client posts `request` as
`application/x-www-form-urlencoded` to `token_endpoint` and reads `access_token`,
`expires_in` and, for `refresh_token` grants, `refresh_token` from the response. It
never branches on `grant_type` except to decide whether a rotated refresh token has to
be stored (D7).

A refresh token record:

```json
{
  "environment": "prod",
  "token_endpoint": "https://keycloak.freepod.eu/realms/freepod/protocol/openid-connect/token",
  "request": {"grant_type": "refresh_token", "client_id": "freepod-cli-prod", "refresh_token": "…"}
}
```

A client credentials record, which a later change has the platform provision:

```json
{
  "environment": "prod",
  "token_endpoint": "https://freepod.eu/api/oauth/token",
  "request": {"grant_type": "client_credentials", "client_id": "…", "client_secret": "…"}
}
```

Fields travel as form fields, so a confidential client's secret goes in the body
(`client_secret_post`). A token endpoint that needs HTTP Basic can accept the body
form, as RFC 6749 §2.3.1 allows; the record gains no header vocabulary.

*Alternative: helpers return a ready access token*, as kubectl exec plugins and AWS
`credential_process` do. That removes the token request from the client too, but every
helper then performs HTTP, parses token responses and tracks expiry. A helper that is
only `cat` of a provisioned file could not exist. With records, helpers are storage and
the client is the one OAuth client.

*Alternative: helpers return a bare secret and the client picks the endpoint from its
shape* (an `fpd_` prefix, a JWT). That keeps a second hardcoded endpoint in the client,
the coupling this change removes.

### D2. Helper strings resolve as git's do, but only `!` goes through a shell

- `store`, exactly, is the built-in helper. The name is reserved: `store` followed by
  arguments is refused with a warning, and never resolves to `freepod-credential-store`.
- `!<snippet>`: `["sh", "-c", "<snippet>", "freepod-credential", <operation>]`. The
  operation is `$1` for a snippet that wants it, and is not appended to the snippet's
  own command. Refused on Windows (no POSIX shell).
- Absolute path: `shlex.split(string) + [<operation>]`, executed directly.
- Anything else: `["freepod-credential-" + first] + rest + [<operation>]`, resolved on
  `PATH` with `shutil.which`, which also finds `.exe` and `.cmd` on Windows.

Git runs every form through the shell. Executing the non-`!` forms directly keeps them
working on Windows and keeps shell parsing out of the common case. `shlex` (POSIX mode)
gives the same quoting git users write. It also treats a backslash as an escape, so a
Windows path is written with forward slashes (`C:/tools/fp.exe`, which `os.path.isabs`
accepts) or in single quotes.

*Alternative: git's snippet form*, `sh -c '<snippet> "$@"' <snippet> <operation>`. Git
appends the operation to the snippet's last command, so `!cat <file>` runs
`cat <file> get` and fails on a file named `get`, and `!printf %s "$X"` prints the
record followed by `get`. Git's documentation works around this by wrapping every
snippet in a function (`!f() { …; }; f`). Not appending lets the plain snippets the
studio and the CI guide need work as written. Their output on `store` and `erase` is
ignored (D4), so printing the record there is harmless.

### D3. Configuration is JSON, layered system then user, and the variable replaces both

`config.json` matches every other file the client writes (`tokens.json`, `keys.json`,
`skill.json`, `update.json`, `.freepod.json`). Shape:

```json
{"credential": {"helpers": ["store", "!cat /run/secrets/freepod/credential.json"]}}
```

- `/etc/freepod/config.json` is read on POSIX systems only. On Windows the client reads
  only the user file.
- Lists concatenate, and `""` clears what came before, the same reset git uses (an
  image can therefore pin a list the user extends, and a user can override it).
- `FREEPOD_CREDENTIAL_HELPER` is one helper string that replaces the configured list.
  A CI job wants exactly its own source; appending would let a stray cache on a
  reused runner win.
- When the resolved list is empty, the list is `["store"]`. When it is non-empty, it is
  used as is, so a user can opt out of the plain-text cache entirely.
- Unknown members of `config.json` are ignored, leaving room for later settings.

The file is configuration, not a secret, so it is not created or permission-checked by
the client. The client never writes it.

### D4. The protocol: one JSON object in, one JSON object out, for `get` only

| Operation | stdin | stdout |
|---|---|---|
| `get` | `{"environment": "<name>"}` | a record, or nothing |
| `store` | the record | ignored |
| `erase` | the record | ignored |

- stdin is written and closed before the helper's output is read, so a helper that
  ignores stdin (`cat`) cannot deadlock the client.
- stderr is inherited, so a helper may prompt or explain (a keychain unlock).
- No timeout: a helper can legitimately wait on a person. A hung helper hangs the
  command, as with git.
- Additive input members are allowed later; helpers must ignore what they do not know.
- Every warning names the helper string and the reason only. Neither stdout nor a
  record's `request` appears in any message.

### D5. Resolution: ordered, environment-matched, rejected records fall through

For each helper in order: `get`; skip on no answer, failure (D4), a malformed record, a
non-`https` endpoint other than loopback, or a record for another environment; otherwise
post the token request. A record for another environment is skipped with a warning
naming the helper and both environments, because the usual cause is a misconfigured
source (a production CI secret in a project on development), and the "not
authenticated" error that would otherwise follow does not point at it.

- 2xx with `access_token` → done. Remember which helper answered, for diagnostics.
- 400 or 401 with `error` `invalid_grant` or `invalid_client` → send `erase` with the
  record to every helper, then continue with the next helper.
- Anything else (network error, 5xx, a 2xx without `access_token`) → stop with the
  error. Not erased: the credential may be fine and the endpoint briefly down.

When no helper yields a token: `authenticate(interactive=False)` raises the existing
"run `freepod login`" error; an interactive path logs in, as today.

Erasing on rejection is what keeps a dead refresh token from being retried by every
command, and it lets a later helper serve. With the built-in helper first, an expired
personal login gives way to a provisioned credential behind it, without a prompt.

`erase` goes to every helper, not only to the one that answered, as git does. The
built-in helper erases only an exact match (D8), so this cannot destroy a newer record.

### D6. Renewal re-resolves; the session holds no long-lived state

`Session.refresh()` becomes "resolve again" (D5) instead of "post the refresh token held
in memory". `_renew()` keeps its shape: resolve, else log in; at most once per request.
Re-asking the helpers costs a process spawn and a file read per renewal, which happens
at most once per access-token lifetime, and it picks up a record that changed while a
long command ran (a rotated provisioned credential, or another process's login).

### D7. `store` on login and on refresh-token rotation, never for access tokens

- After a login: the record (D1) built from the discovered `token_endpoint`, the
  environment's `client_id` and the new refresh token goes to every helper.
- After redeeming a `refresh_token` record whose response carries a different refresh
  token: the record with the new token goes to every helper. Keycloak returns a new
  refresh token string on every refresh, so against it this stores on every
  redemption, as today's client does. The unchanged-token skip only matters for
  issuers that return the same token or none.
- A `client_credentials` record is never stored back: the response carries nothing that
  changes it.

### D8. The built-in helper: records in `tokens.json`, version 2, earlier entries readable

```json
{"version": 2, "environments": {"prod": {"environment": "prod", "token_endpoint": "…", "request": {…}, "stored_at": 1765000000}}}
```

- An entry is a record plus `stored_at`, which D1's unknown-member rule lets any helper
  pass through. `jq -c .environments.prod tokens.json` is therefore a complete record
  for CI.
- `get` returns the environment's entry. An entry in the earlier shape (`client_id` and
  `refresh_token`, no `request`) is answered as a refresh token record, with the
  `token_endpoint` derived from the hardcoded issuer as today. The earlier shape names
  no endpoint, so that derivation is the one place the old path survives. It is
  rewritten in the new shape on the next `store`.
- `store` replaces the environment's entry. `erase` removes it only when its `request`
  equals the erased record's, so an erase for a record that a concurrent login has
  replaced leaves the new one alone.
- Atomic replace at 0600 in a 0700 directory, as today. A corrupt file reads as empty,
  as today.

Downgrade: a client before this change finds no `refresh_token` member in a version 2
entry, reports no stored credential, and asks for a login. Nothing breaks silently.

### D9. Login discovers its endpoints; the issuer and client identifier stay fixed

`loopback_flow` and `device_flow` read `authorization_endpoint`,
`device_authorization_endpoint` and `token_endpoint` from
`<issuer>/.well-known/openid-configuration`, fetched once per login. The issuer and
each environment's `client_id` stay in `ENVIRONMENTS`: they are what the closed set of
environments is (`cli-environments`), and discovery only removes the Keycloak path
layout from the client. The discovered `token_endpoint` is the one written into the
login's record, so a record always names the endpoint that issued its token.

`Environment.authorization_endpoint`, `device_endpoint` and `token_endpoint` are
removed, except for the derivation D8 needs to read entries in the earlier format.

### D10. Diagnostics

`credential_source` becomes the helper string that answered (`store`,
`!cat /run/secrets/…`), or `fresh login`. `freepod login` prints it as today; `whoami
--verbose` prints it too. `logout` reports:

- "Removed the stored credential" only when the built-in `store` actually removed an
  entry (it is in-process, so it can say so).
- "Asked `<helper>` to erase the credential" for every other helper that answered a
  record. A read-only helper (a mounted file, a CI variable) cannot erase anything, and
  the next command will authenticate again; the wording does not claim otherwise.
- "No stored credential" when no helper answered.

The revocation note follows in every case. It no longer names the cache path, since
the record may not have come from the cache.

## Risks / Trade-offs

- [A helper is arbitrary code run by the client] → The same trust as git's
  `credential.helper`: the configuration files and the environment variable are
  controlled by whoever already controls the account or the process. The client never
  writes either.
- [A record can direct a secret to any `https` endpoint] → The endpoint comes from the
  same source as the secret, so a hostile record can only send its own secret
  somewhere. `http` is refused except on loopback, which tests need.
- [A record can direct the client to use another account's token] → It would need
  control of a helper or the configuration, which already means control of the
  client.
- [`erase` on `invalid_client` removes a provisioned credential that was only briefly
  refused] → Read-only helpers (`!cat` of a mounted file) ignore `erase`; the built-in
  helper never holds a client credentials record unless one was copied in by hand.
- [Every command now spawns helper processes] → One `get` per configured helper, until
  one answers; the built-in `store` is in-process. Unconfigured clients spawn nothing.
- [Discovery adds a request to every login] → Logins are rare and already make several
  requests to the issuer.
- [Users who copy `tokens.json` into CI keep a version 1 file] → Still read (D8). The CI
  guide moves to a helper, which no longer depends on the file layout.

## Migration Plan

1. Release as client 0.31.0. No server, edge or infrastructure change, and no
   minimum-client bump.
2. Existing caches keep working (D8); the first refresh that rotates the token rewrites
   the entry as a record.
3. The CI guide switches to `FREEPOD_CREDENTIAL_HELPER='!printf %s "$FREEPOD_CREDENTIAL"'`
   with a secret holding one record. The earlier recipe keeps working for anyone who
   does not change it.
4. Rollback: an older client asks for a login once on a machine whose cache was
   rewritten.
