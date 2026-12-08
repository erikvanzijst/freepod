# Spec Delta

## Purpose

A credential the platform gives a deployment so that software inside it can act on
the Freepod API for the deployment's owner, within the scopes its template grants,
without the owner signing in there: which deployments get one, what it is, the
releases it is valid for, and how it is published, rotated and revoked.

## Requirements

### Requirement: A template opts in by granting scopes

A deployment SHALL get a credential only when its desired template's system values hold
a non-empty `api.scopes` list, after the ceiling of
`deployment-token-endpoint` is applied. User values SHALL NOT be able to grant scopes or
opt in. An environment without a configured credential keyring SHALL give no deployment
a credential, and SHALL log a warning when an opted-in deployment is reconciled.

#### Scenario: An opted-in template

- **WHEN** a deployment of a template whose system values hold
  `api.scopes: [deployments:write, git:write]` is reconciled
- **THEN** a credential is published for it

#### Scenario: A user value cannot opt in

- **WHEN** a deployment's user values hold `api.scopes` and its
  template's system values do not
- **THEN** no credential is published for it

#### Scenario: An empty grant

- **WHEN** a template's system values hold `api.scopes: []`
- **THEN** its deployments get no credential

#### Scenario: A grant entirely above the ceiling

- **WHEN** a template's system values grant only `admin`
- **THEN** its deployments get no credential

### Requirement: A template's grant is validated when the template is stored

The API SHALL refuse to store a template whose system values hold a
`api.scopes` that is not a list of scope names, or that names a scope
outside the ceiling of `deployment-token-endpoint`.

#### Scenario: Granting account access

- **WHEN** an administrator stores a template granting `account:write`
- **THEN** the API refuses it with a validation error naming the scope

### Requirement: The credential is derived, not stored

A credential SHALL be `fpd_`, the deployment's id as 32 lowercase hexadecimal digits,
`_`, a release number in decimal, `_`, and the unpadded base64url HMAC-SHA256, under the
first key of the environment's credential keyring, of
`freepod-deployment-credential|v1|<deployment id>|<owner id>|<release number>`, the
owner id as text. No credential material SHALL be stored in the database.

#### Scenario: The same inputs give the same credential

- **WHEN** a deployment's credential is derived twice for the same release number
- **THEN** both derivations are identical

#### Scenario: A change of owner invalidates the credential

- **WHEN** a credential derived for one owner is presented after the deployment's owner
  id differs
- **THEN** it is refused

### Requirement: A credential is valid for the releases around the current one

A credential SHALL be accepted only while its release number `n` satisfies
`a − 1 ≤ n ≤ d`, where `d` is the number of the deployment's desired release and `a`
that of its applied release, or `1` when no release has been applied. A credential is
therefore rotated by every release, and the previous one keeps working while pods still
hold it.

#### Scenario: A credential from the release being applied

- **WHEN** release 8 is being applied over applied release 7 and a credential for 8 is
  presented
- **THEN** it is accepted

#### Scenario: A credential from the previous release

- **WHEN** release 8 has been applied and a credential for 7 is presented
- **THEN** it is accepted

#### Scenario: A credential from two releases ago

- **WHEN** release 8 has been applied and a credential for 6 is presented
- **THEN** it is refused

#### Scenario: A credential from the first release before it applied

- **WHEN** the first release of a deployment is still being applied and a credential for
  release 1 is presented
- **THEN** it is accepted

### Requirement: Keys rotate without refusing current credentials

Verification SHALL accept a credential whose MAC matches under any key in the keyring.
Derivation SHALL use the first.

#### Scenario: A key is added in front

- **WHEN** a new key is placed first in the keyring while deployments still hold
  credentials derived under the old one
- **THEN** those credentials are accepted until the old key is removed
- **AND** each deployment's next reconcile publishes a credential derived under the new
  key

### Requirement: Deletion revokes the credential

A credential SHALL be refused once deletion of its deployment has been requested, even if
the deletion then failed, once its owner's account is deleted, and once the deployment's
desired template no longer grants any scope.

#### Scenario: A deleted studio's credential

- **WHEN** a deployment has been deleted and its last credential is presented
- **THEN** it is refused

#### Scenario: A studio whose deletion failed

- **WHEN** the owner deleted a studio, its uninstall failed and left it in `error`, and
  its last credential is presented
- **THEN** it is refused

#### Scenario: A deleted owner

- **WHEN** a deployment's owner account has been deleted and its credential is presented
- **THEN** it is refused

### Requirement: The credential is published in a Secret before Helm runs

The reconciler SHALL publish an opted-in deployment's credential into the deployment's
namespace, before Helm runs, as a Secret whose key `credential.json` holds a token
request record, and SHALL rewrite it on every reconcile. The credential SHALL be the one
for the deployment's desired release number, derived under the keyring's first key.

#### Scenario: A reconcile after a key rotation republishes

- **WHEN** an opted-in deployment is reconciled after the keyring's first key changed
- **THEN** its Secret holds a credential derived under the new first key

#### Scenario: A new release rotates the credential

- **WHEN** an opted-in deployment is reconciled for release 8 after release 7
- **THEN** its Secret holds the credential for release 8

### Requirement: The record redeems at this environment's token endpoint

The published record SHALL hold `environment`, the platform's environment name;
`token_endpoint`, `https://<platform domain>/api/oauth/token`; and `request`, holding
`grant_type` `client_credentials`, `client_id` the deployment id as Postgres prints it,
and `client_secret` the credential.

#### Scenario: The record the studio reads

- **WHEN** an opted-in deployment on production is reconciled for release 7
- **THEN** its Secret's `credential.json` is
  `{"environment": "prod", "token_endpoint": "https://freepod.eu/api/oauth/token", "request": {"grant_type": "client_credentials", "client_id": "<id>", "client_secret": "fpd_<id hex>_7_<mac>"}}`

### Requirement: A deployment that stops opting in loses its Secret

When a deployment that no longer opts in is reconciled, the reconciler SHALL remove its
credential Secret after Helm succeeds, leaving it in place when Helm fails, so a
rolled-back release still reads it. Deleting a deployment SHALL remove the Secret.

#### Scenario: Opting out

- **WHEN** a deployment's template stops opting in and the next release succeeds
- **THEN** the deployment's namespace holds no credential Secret

### Requirement: A deployment's read model carries its grant

Every read of a deployment, single or listed, for its owner or an administrator, SHALL
carry `api_scopes`: the scopes its desired template grants after the ceiling, sorted,
the same list a token for it would carry. It SHALL be an empty list for a deployment
that does not act on its owner's behalf.

#### Scenario: A studio

- **WHEN** the owner lists their deployments, among them a studio of a template granting
  `[git:write, deployments:write]`
- **THEN** the studio's entry carries `api_scopes: ["deployments:write", "git:write"]`

#### Scenario: Any other app

- **WHEN** the owner reads their Nextcloud
- **THEN** it carries `api_scopes: []`

#### Scenario: A new template version drops the grant

- **WHEN** a studio's desired template changes to one without `api.scopes`
- **THEN** its next read carries `api_scopes: []`
