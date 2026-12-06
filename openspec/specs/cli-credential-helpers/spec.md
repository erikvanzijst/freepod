# cli-credential-helpers Specification

## Purpose

Where the client gets the credential it redeems for an access token: configured
helper commands that store and return self-describing token requests, so that a
credential can come from a cache, a keychain, a CI secret or a provisioned file
without the client knowing which.

## Requirements

### Requirement: A credential is a token request

A credential SHALL be a JSON object, a token request record, holding the environment
it is for, the token endpoint that redeems it, and `request`: the form fields of an
OAuth 2.0 token request, `grant_type` among them. The client SHALL redeem every
record the same way, and SHALL NOT choose the endpoint or the grant for a record
itself. Members the client does not recognize SHALL be ignored.

#### Scenario: A refresh token record

- **WHEN** a helper answers `{"environment": "prod", "token_endpoint": "<issuer>/protocol/openid-connect/token", "request": {"grant_type": "refresh_token", "client_id": "freepod-cli-prod", "refresh_token": "…"}}`
- **THEN** the client posts `grant_type`, `client_id` and `refresh_token` as a form to
  that endpoint and uses the `access_token` of the response

#### Scenario: A client credentials record

- **WHEN** a helper answers a record whose `request` holds `grant_type`
  `client_credentials`, a `client_id` and a `client_secret`
- **THEN** the client posts those fields as a form to the record's endpoint and uses
  the `access_token` of the response, with no knowledge of that grant beyond the
  record

#### Scenario: Unknown members are ignored

- **WHEN** a record carries a member the client does not recognize, at the top level
  or alongside the record's required members
- **THEN** the record is used as if the member were absent, and nothing it holds is
  sent

### Requirement: A record is refused unless it is complete and its endpoint is secure

The client SHALL refuse a record that lacks the environment, the token endpoint, or a
`request` holding a `grant_type`, a record whose `request` holds a value that is not a
string, and a record whose token endpoint is not `https`.
Plain `http` SHALL be accepted only for a loopback host. A refused record SHALL be
treated as no answer from that helper and reported as a warning naming the helper.

#### Scenario: A plain HTTP endpoint is refused

- **WHEN** a helper answers a record whose token endpoint is `http://example.com/token`
- **THEN** the client sends nothing to it, warns that the record from that helper was
  refused, and asks the next helper

#### Scenario: An incomplete record is refused

- **WHEN** a helper answers a record without a `grant_type` in its `request`
- **THEN** the client warns and asks the next helper

### Requirement: Helpers are configured in layered JSON files

The client SHALL read the helper list from `credential.helpers` in
`/etc/freepod/config.json`, then in `$XDG_CONFIG_HOME/freepod/config.json`
(`~/.config` when unset), concatenating the lists in that order. An empty string in
a list SHALL discard every helper before it. A missing file SHALL contribute nothing;
an unreadable or malformed one SHALL be refused with an error naming it.

#### Scenario: System and user lists are concatenated

- **WHEN** the system file lists `["store"]` and the user file lists `["keychain"]`
- **THEN** the client consults `store`, then `keychain`

#### Scenario: An empty entry resets the list

- **WHEN** the system file lists `["store"]` and the user file lists `["", "keychain"]`
- **THEN** the client consults only `keychain`

#### Scenario: A malformed configuration file is refused

- **WHEN** the user's `config.json` is not valid JSON
- **THEN** a command that needs a credential fails with an error naming that file

### Requirement: The environment variable replaces the configured helpers

When `FREEPOD_CREDENTIAL_HELPER` is set and not empty, the client SHALL consult only
the single helper it names, ignoring both configuration files.

#### Scenario: A CI job supplies its own helper

- **WHEN** `FREEPOD_CREDENTIAL_HELPER` is set and the configuration files list
  `["store"]`
- **THEN** the client consults only the helper the variable names

### Requirement: The built-in cache is the default helper

When no helper is configured in either file or the environment variable, the client
SHALL consult the built-in helper `store` alone. When helpers are configured, `store`
SHALL be consulted only if the list names it.

#### Scenario: An unconfigured client uses the cache

- **WHEN** neither configuration file exists and `FREEPOD_CREDENTIAL_HELPER` is unset
- **THEN** the client consults `store` alone

#### Scenario: A configured list without the cache does not use it

- **WHEN** the user's `config.json` lists only `["keychain"]`
- **THEN** the client never reads or writes the built-in cache

### Requirement: A helper string resolves to a command

The client SHALL turn a helper string into a command: exactly `store` is the built-in
helper; a string beginning with `!` is a shell snippet; a string beginning with an
absolute path is that command and its arguments; any other string is
`freepod-credential-` prefixed to it, found on `PATH`. Arguments SHALL be split by
POSIX shell quoting rules, so a backslash is an escape character.

#### Scenario: The built-in name takes no arguments

- **WHEN** the configured helper is `store --file /tmp/creds.json`
- **THEN** the client warns that the built-in helper takes no arguments, treats it as
  no answer, and does not run `freepod-credential-store`

#### Scenario: A bare name runs a helper on the PATH

- **WHEN** the configured helper is `keychain --service freepod`
- **THEN** the client runs `freepod-credential-keychain --service freepod <operation>`

#### Scenario: An absolute path runs as given

- **WHEN** the configured helper is `/opt/bin/fp-cred --profile ci`
- **THEN** the client runs `/opt/bin/fp-cred --profile ci <operation>`

#### Scenario: A shell snippet runs through the shell

- **WHEN** the configured helper is `!cat /run/secrets/freepod/credential.json`
- **THEN** the client runs `cat /run/secrets/freepod/credential.json` with `sh -c`,
  with the operation available to the snippet as `$1` and not appended to its command

#### Scenario: A snippet that prints a variable answers the record

- **WHEN** the configured helper is `!printf %s "$FREEPOD_CREDENTIAL"` and that
  variable holds a record
- **THEN** the helper's output for `get` is exactly the record

#### Scenario: A Windows path is written with forward slashes

- **WHEN** the configured helper on Windows is `C:/tools/fp-cred.exe --profile ci`
- **THEN** the client runs `C:/tools/fp-cred.exe --profile ci <operation>`

#### Scenario: A helper that cannot be found is skipped

- **WHEN** a configured helper names a command that does not exist
- **THEN** the client warns, naming the helper, and asks the next one

### Requirement: Shell-snippet helpers are refused on Windows

On Windows, where no POSIX shell can be assumed, the client SHALL refuse a helper
beginning with `!` with a warning naming it, and SHALL treat it as no answer. The
other forms SHALL work on every platform.

#### Scenario: A snippet is skipped on Windows

- **WHEN** the client runs on Windows and a configured helper begins with `!`
- **THEN** it warns that shell snippets are unsupported on Windows and asks the next
  helper

### Requirement: Helpers speak a JSON protocol over standard input and output

The client SHALL append the operation, `get`, `store` or `erase`, as the helper's last
argument and write one JSON object to its standard input. For `get` that object SHALL
be `{"environment": "<name>"}`; for `store` and `erase` it SHALL be the record. The
client SHALL read standard output for `get` only. A helper's standard error SHALL
reach the user's terminal unchanged.

#### Scenario: A get request names the environment

- **WHEN** the client needs a credential for `dev`
- **THEN** each helper it consults receives `get` as its last argument and
  `{"environment": "dev"}` on standard input

#### Scenario: Output from store and erase is ignored

- **WHEN** a helper prints to standard output on `store` or `erase`
- **THEN** the client ignores what it printed

### Requirement: A helper's failure is no answer

For `get`, the client SHALL treat empty output as no answer. It SHALL treat a non-zero
exit or output that is not a JSON object as no answer, with a warning naming the
helper. For `store` and `erase`, a non-zero exit SHALL be a warning naming the helper,
and the command SHALL continue.

#### Scenario: Empty output passes to the next helper

- **WHEN** the first helper prints nothing for `get` and exits zero
- **THEN** the client asks the next helper, without a warning

#### Scenario: A failing helper is reported and skipped

- **WHEN** a helper exits non-zero for `get`
- **THEN** the client warns, naming the helper, and asks the next one

### Requirement: An answer for another environment is never used

The client SHALL use a record only when its environment is the one the command
targets. A record for any other environment SHALL be treated as no answer, with a
warning naming the helper and both environments, and nothing it holds SHALL be sent.

#### Scenario: A production record is not offered to development

- **WHEN** a command targets `dev` and a helper answers a record for `prod`
- **THEN** the client sends nothing from that record and asks the next helper
- **AND** it warns, naming the helper, `prod` and `dev`, and nothing else from the
  record

### Requirement: Helpers are consulted in order until one yields an access token

The client SHALL ask the configured helpers in order and redeem the first usable
record. When the token endpoint rejects a record with `invalid_grant` or
`invalid_client`, the client SHALL send that record to every helper with `erase` and
continue with the next helper. Any other failure to redeem SHALL stop the command.

#### Scenario: The first usable answer wins

- **WHEN** the first helper answers a record that the token endpoint redeems
- **THEN** later helpers are not asked

#### Scenario: A rejected record gives way to the next helper

- **WHEN** the first helper's record is rejected with `invalid_grant` and the second
  helper answers a record that is redeemed
- **THEN** the rejected record is sent to every helper with `erase`
- **AND** the command proceeds with the second helper's access token

#### Scenario: An unreachable token endpoint stops the command

- **WHEN** a record's token endpoint cannot be reached or answers a server error
- **THEN** the command stops with that error and nothing is erased

### Requirement: Access tokens live only in memory

The client SHALL keep an access token for the life of the process only. It SHALL NOT
pass an access token to a helper, and SHALL NOT write one to disk.

#### Scenario: Nothing short-lived is stored

- **WHEN** a command redeems a client credentials record and completes
- **THEN** no helper received `store`, and no file holds the access token

### Requirement: A rotated refresh token is stored

When a record's `grant_type` is `refresh_token` and the token response carries a
refresh token different from the one sent, the client SHALL send the record, holding
the new refresh token, to every helper with `store`.

#### Scenario: A new refresh token is handed to the helpers

- **WHEN** a refresh token record is redeemed and the response carries a new refresh
  token
- **THEN** every helper receives `store` with the record holding the new refresh token

#### Scenario: An unchanged refresh token is not stored again

- **WHEN** the response carries no refresh token, or the same one that was sent
- **THEN** no helper receives `store`

### Requirement: The built-in helper keeps records privately, per environment

The built-in `store` SHALL keep at most one record per environment in
`$XDG_CONFIG_HOME/freepod/tokens.json`, written atomically at mode 0600 in a 0700
directory. `get` SHALL answer the targeted environment's record exactly as stored.
`store` SHALL replace that environment's record; `erase` SHALL remove it only when it
holds the same credential as the erased record.

#### Scenario: One environment's record leaves the other's alone

- **WHEN** `store` receives a record for `dev` while the file holds one for `prod`
- **THEN** the file holds both, and the `prod` record is unchanged

#### Scenario: Erasing a superseded record keeps the newer one

- **WHEN** `erase` receives a record whose refresh token differs from the one stored
  for that environment
- **THEN** the stored record is kept

#### Scenario: A stored record is a usable helper answer

- **WHEN** the record the built-in helper holds for `prod` is copied out of
  `tokens.json` and answered by another helper
- **THEN** the client redeems it as it would from the built-in helper

### Requirement: The built-in helper reads entries written by earlier clients

The built-in `store` SHALL answer an entry in the earlier format, a client identifier
and a refresh token keyed by environment, as a refresh token record for that
environment's client and issuer token endpoint. Its next write SHALL use the record
format.

#### Scenario: An existing sign-in survives the upgrade

- **WHEN** `tokens.json` was written by an earlier client and a command runs
- **THEN** the command authenticates without asking the user to sign in

### Requirement: Diagnostics name the helper, never the credential

`freepod login` and verbose output SHALL name the helper whose record was redeemed.
No output SHALL contain a record's secret fields, a helper's standard output, or an
access or refresh token.

#### Scenario: Login reports where the credential came from

- **WHEN** `freepod login` reuses a credential that the second configured helper
  answered
- **THEN** its output names that helper as the credential's source

#### Scenario: A refused record is not echoed

- **WHEN** a helper's output is refused as malformed
- **THEN** the warning names the helper and the reason, and contains none of the
  output
