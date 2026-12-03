# Spec Delta

## MODIFIED Requirements

### Requirement: Per-workspace client credentials are keyed by workspace name

The app-authentication client ID and secret variables SHALL be maps keyed by
Terraform workspace name rather than scalars, and SHALL be indexed by
`terraform.workspace`. A scalar cannot express two per-environment values,
because Terraform loads `*.auto.tfvars` for every workspace. `tf/app` SHALL
declare no oauth2-proxy client or cookie-secret variable.

#### Scenario: Each workspace resolves its own client

- **WHEN** `tf/app` is applied in the `prod` workspace
- **THEN** the `freepod-apps-prod` client ID and its secret are used
- **WHEN** `tf/app` is applied in the `default` workspace
- **THEN** the `freepod-apps-dev` client ID and its secret are used

#### Scenario: Map keys match actual workspace names

- **WHEN** the client credential map keys are inspected
- **THEN** they are `default` and `prod`, matching the workspaces that exist
- **AND** no key named `dev` is used, since no workspace by that name exists

#### Scenario: Secrets remain in manually maintained tfvars

- **WHEN** the client secret plumbing is inspected
- **THEN** values are supplied through the existing gitignored
  `secrets.auto.tfvars` files
- **AND** no `terraform_remote_state` coupling between `tf/app` and `tf/deps` is
  introduced

#### Scenario: No oauth2-proxy variables remain

- **WHEN** the variables of `tf/app` are inspected
- **THEN** none configures oauth2-proxy's client ID, client secret or cookie
  secret

### Requirement: App-authentication clients per environment

The `freepod` realm SHALL declare one OpenID Connect client per environment for the app authentication broker: `freepod-apps-prod` and `freepod-apps-dev`. Each client SHALL:
- be confidential;
- enable only the standard (authorization code) flow, with PKCE method `S256`;
- disable the implicit flow, direct access grants and service accounts;
- list exactly one valid redirect URI: its environment's broker callback on `login.freepod.eu` or `login.dev.freepod.eu`;
- list exactly one valid post-logout redirect URI: its environment's broker post-logout landing on the same host;
- declare a back-channel logout URL that reaches its environment's broker inside the cluster, require the session ID in logout tokens, and leave offline sessions alone.

Neither client SHALL use a wildcard redirect URI or a wildcard post-logout redirect URI. Neither SHALL require identity-provider consent, because the broker asks for consent per app itself. The number of clients SHALL NOT grow with the number of deployments. Both clients SHALL serve the platform host's browser sign-in as well as tenant apps.

`freepod-apps-dev` SHALL carry the `groups` client scope, so the broker can apply the development group gate. `freepod-apps-prod` SHALL NOT. Neither SHALL carry an API audience scope or any optional scope.

The broker's client ID and secret SHALL reach `tf/app` the same way the existing client credentials do: as maps keyed by workspace name, supplied through the gitignored `secrets.auto.tfvars`.

#### Scenario: Clients exist per environment

- **WHEN** the realm's clients are inspected
- **THEN** `freepod-apps-prod` and `freepod-apps-dev` exist alongside the existing clients

#### Scenario: Single fixed redirect URI

- **WHEN** the redirect URIs of `freepod-apps-prod` are inspected
- **THEN** there is exactly one, on `https://login.freepod.eu`, and it contains no wildcard

#### Scenario: Single fixed post-logout redirect URI

- **WHEN** the post-logout redirect URIs of `freepod-apps-prod` are inspected
- **THEN** there is exactly one, on `https://login.freepod.eu`, and it contains no wildcard

#### Scenario: New deployments need no identity-provider change

- **WHEN** a thousand `custom` deployments enable authentication
- **THEN** the realm still has exactly two app-authentication clients

#### Scenario: Workspace selects its client

- **WHEN** `tf/app` is applied in the `prod` workspace
- **THEN** the broker is configured with the `freepod-apps-prod` client ID and secret

#### Scenario: Back-channel logout reaches the broker

- **WHEN** a user who signed in to an app through `freepod-apps-dev` signs out at the identity provider
- **THEN** the identity provider posts a logout token carrying `sid` to the dev broker, without leaving the cluster

#### Scenario: Development client carries groups

- **WHEN** the default client scopes of `freepod-apps-dev` are inspected
- **THEN** they are `acr`, `basic`, `email`, `profile` and `groups`
- **WHEN** the default client scopes of `freepod-apps-prod` are inspected
- **THEN** they are `acr`, `basic`, `email` and `profile`
