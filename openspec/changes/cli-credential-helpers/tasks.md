# Tasks

## 1. Token request records

- [x] 1.1 Add a record type for the token request (`environment`, `token_endpoint`, `request`) with validation: required members, `grant_type` in `request`, `https` unless the host is loopback, unknown members ignored and never sent (design D1, D5). Verify with unit tests covering each refusal and that an unknown member is absent from the posted form.
- [x] 1.2 Add redemption of a record: post `request` as a form to `token_endpoint`, return the access token, classify `invalid_grant` / `invalid_client` as rejection and everything else as a stopping error (design D1, D5). Verify with mock-transport tests for a `refresh_token` record, a `client_credentials` record, a rejection, a 5xx and a 2xx without `access_token`.

## 2. Helper configuration and invocation

- [x] 2.1 Read `credential.helpers` from `/etc/freepod/config.json` (POSIX only) and `$XDG_CONFIG_HOME/freepod/config.json`: concatenate, `""` resets, `FREEPOD_CREDENTIAL_HELPER` replaces, empty result means `["store"]`, a malformed file is an error naming it (design D3). Point the system path at a test directory through a module-level constant the tests patch. Verify with tests for each rule in the `cli-credential-helpers` configuration requirements.
- [x] 2.2 Resolve a helper string to a command: exactly `store` is built-in and `store <args>` is refused, `!` snippet via `["sh", "-c", <snippet>, "freepod-credential", <op>]` (operation not appended to the snippet), absolute path, bare name as `freepod-credential-<name>` on `PATH`, arguments split with `shlex` (POSIX mode); refuse `!` on Windows (design D2). Verify with tests that record the argv for each form, `store --file x` refused without running `freepod-credential-store`, `!cat <file>` and `!printf %s "$VAR"` answering exactly the record for `get`, `C:/tools/fp.exe --x` splitting into the path and its argument, a missing command, and the Windows refusal (patched `sys.platform`).
- [x] 2.3 Run a helper: write the JSON input and close stdin, inherit stderr, read stdout for `get` only; empty output is no answer, non-zero exit or non-object output is no answer with a warning naming the helper and never its output (design D4). Verify with tests using small helper scripts written to `tmp_path`, including one that ignores stdin and one that exits non-zero, asserting the warning text holds no output.

## 3. The built-in `store` helper

- [x] 3.1 Reimplement the cache as the built-in helper: version 2 file of records plus `stored_at`, `get` per environment, `store` replaces, `erase` removes only an equal `request`, atomic 0600 write in a 0700 directory, corrupt file reads as empty (design D8). Port the existing cache tests in `tests/test_auth.py` (keyed by environment, not world-readable, no temporary left behind, corrupt cache) to it and add tests for the conditional erase.
- [x] 3.2 Answer a version 1 entry as a refresh token record with the issuer's token endpoint, and rewrite it as a record on the next `store` (design D8). Verify with a test that seeds a version 1 `tokens.json` (the shape the CI guide stores), runs a command without a login, and then finds a version 2 entry after a rotating refresh.

## 4. Session and renewal

- [x] 4.1 Resolve the session's credential through the helpers in order: skip non-answers, and records for another environment with a warning naming the helper and both environments, redeem the first usable record, `erase` a rejected record to every helper and continue, stop on other failures, remember the answering helper (design D5). Keep `authenticate(interactive=False)` refusing and the interactive path logging in when nothing yields. Verify with tests for ordering, the environment mismatch (nothing sent, warning holds only the helper and environment names), fall-through after rejection with `erase` delivered to every helper, and a stopping 5xx with nothing erased.
- [x] 4.2 Store a rotated refresh token to every helper and skip the write when it is unchanged; never store for `client_credentials` (design D7). Verify with tests asserting which helpers received `store`, and with a test that no file contains an access token after a command.
- [x] 4.3 Make renewal after a 401 `invalid_token` re-resolve through the helpers before falling back to a login, at most once per request (design D6). Verify with an `api.py` test where the helper's record changes between the first request and the renewal and the retry carries a token from the new record, and update the existing rejected-refresh test.
- [x] 4.4 Add a test for the client credentials path end to end: a fake helper script answers a `client_credentials` record for a mock token endpoint, and `freepod whoami` succeeds with the bearer token it returned and no login. This is the shape the platform-provisioned credential will use.

## 5. Login discovery, login, logout and whoami

- [x] 5.1 Fetch `<issuer>/.well-known/openid-configuration` once per login and use its `authorization_endpoint`, `device_authorization_endpoint` and `token_endpoint` in both flows; fail with an error naming the issuer when it cannot be fetched or lacks the needed endpoint; remove the derived endpoint properties from `Environment` except what 3.2 needs (design D9). Verify by updating the loopback and device flow tests to serve a discovery document, plus a test for the unreachable issuer.
- [x] 5.2 After a login, build the refresh token record from the discovered token endpoint and send it to every helper with `store`; `freepod login` without `--force` reports the account and the answering helper when a helper already yields a token (design D7, D10). Verify with CLI tests for a stored login, a login reaching two helpers, reuse naming the helper, and `--force` starting a flow.
- [x] 5.3 Make `freepod logout` send `erase` with the answered record to every helper and report "Removed" only when the built-in `store` removed an entry, "Asked `<helper>` to erase the credential" for any other answering helper, and "No stored credential" when none answered, keeping the revocation note (design D10). Verify with CLI tests for each outcome and for two helpers.
- [x] 5.4 Print the answering helper as the credential's source in `login` and in `whoami --verbose` (design D10). Verify with CLI tests, including that no output contains a record's secret fields.
- [x] 5.5 Update `cli/DEVELOPMENT.md` (credential cache section and the `login` / `logout` rows) to describe helpers, the configuration files and `FREEPOD_CREDENTIAL_HELPER`; `cli/README.md` stays unchanged, since helpers are not user documentation. Verify the documented `config.json` example parses and resolves as described by running it through a test or by hand.

## 6. Documentation for users

- [x] 6.1 Add no user-facing page for credential helpers: they are internal (design Non-Goals), documented for contributors in `cli/DEVELOPMENT.md` (task 5.5). The `login` and `logout` docstrings stay unchanged, so `cli-reference.md` matches master. Verify `npm run cli:check` and `npm run build` pass in `ui/docs`.
- [x] 6.2 Rewrite the credential section of `ui/docs/developers/ci-deploys.md` to store one record (`jq -c .environments.prod tokens.json` from a dedicated login) as a CI secret and set `FREEPOD_CREDENTIAL_HELPER='!printf %s "$FREEPOD_CREDENTIAL"'` in the workflow, dropping the step that writes `tokens.json`. It states that `FREEPOD_CREDENTIAL_HELPER` makes `freepod` read the credential from the variable, and links nowhere else. Verify by running the documented commands locally against dev: a dedicated login, extracting the record, then `freepod --env dev whoami` in a fresh `XDG_CONFIG_HOME` with only the variable set.

## 7. Release

- [ ] 7.1 Run the full CLI suite (`uv run pytest` in `cli/`) on Linux and confirm the Windows CI job passes, with `!` helper tests marked POSIX-only.
- [x] 7.2 Bump the client to 0.31.0 in `cli/src/freepod/__init__.py`. Verify `freepod --version` prints it.
- [x] 7.3 With a version 1 `tokens.json` from the current release on this machine, run `freepod whoami` with the new client against dev and confirm it succeeds without a login. Then run `freepod logout` and `freepod login --device` and confirm the stored entry is a version 2 record.

## Workflow follow-up

- Review, then archive the change and sync both delta specs into `openspec/specs/`.
- The follow-up change for deployment credentials (token endpoint, provisioned Secret, App Studio wiring) builds on the record shape and helper protocol defined here.
