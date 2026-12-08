# Spec Delta

## Purpose

The `freepod` CLI inside App Studio acts for the studio's owner from the moment the
studio starts, through the deployment credential the platform provisions, with only the
access a studio needs: building and running the apps in its selection. The agent can deploy
without asking the owner to sign in, and cannot reach the owner's other apps or
account.

## ADDED Requirements

### Requirement: App Studio is granted deployments and Git

App Studio's template SHALL set `api.scopes` to `[deployments:write, git:write]` as a
system value. They reach only the studio's selection of deployments, as
`deployment-selection` defines it: the apps the studio created and those the owner
added to it. Its chart SHALL mount the
injected Secret read-only at `/run/secrets/freepod/` in the studio's container only.

#### Scenario: The record in the container

- **WHEN** a studio is running where credentials are configured
- **THEN** its studio container can read `/run/secrets/freepod/credential.json`

#### Scenario: The agent cannot see the owner's other apps

- **WHEN** the owner runs a Nextcloud and an app they deployed from their laptop, the
  agent has deployed one app, and the agent runs `freepod status` in a studio signed in
  by its credential
- **THEN** it lists the agent's app only

### Requirement: The studio's CLI targets the credential's environment

The chart SHALL set `FREEPOD_ENV` in the studio container to
`caelus.api.environment` when it is injected, and leave it unset
otherwise.

#### Scenario: A studio on development

- **WHEN** a studio on the development environment is running with a credential
- **THEN** `freepod` commands in it target the development environment without `--env`

### Requirement: The studio's CLI reads the mounted credential

The image SHALL configure `freepod`'s credential helpers, in `/etc/freepod/config.json`,
as the built-in `store` followed by a helper that prints the mounted record when it
exists and prints nothing otherwise, without a warning. A credential the owner obtains
with `freepod login` in the studio therefore takes precedence.

#### Scenario: A new studio is signed in

- **WHEN** the agent runs `freepod whoami` in a new studio where credentials are
  configured
- **THEN** it prints the owner's email, and no sign-in is started

#### Scenario: No credential was provisioned

- **WHEN** `freepod whoami` runs in a studio without a mounted record
- **THEN** it reports that it is not signed in, without a warning about the helper

### Requirement: The studio's SSH key opens only the studio's apps

When the agent registers the studio's SSH key while the studio acts through its
credential, the key SHALL be stored with the credential's scopes,
`deployments:write git:write`, and SHALL open only the deployments in the studio's
selection.

#### Scenario: The agent registers the studio's key

- **WHEN** the agent in a new studio runs `freepod key add` on the studio's key
- **THEN** the registered key's scopes are `deployments:write git:write`, and it opens
  the apps in the studio's selection and not the owner's Nextcloud

### Requirement: The agent signs in only when the studio is not signed in

The agent's instructions SHALL have it check `freepod whoami` first and treat success as
signed in. Only when that fails SHALL it start the device login and give the owner the
link, as before.

#### Scenario: The agent deploys in a new studio

- **WHEN** the agent is asked to publish an app in a new studio where credentials are
  configured
- **THEN** it deploys without showing the owner a sign-in link

### Requirement: The agent does not sign in to get around a refusal

The agent's instructions SHALL say that the studio reaches only the apps in its
selection, those it created and those the owner added to it, and the owner's GitHub
repositories. When the API refuses a request for lack of a scope,
or does not find an app the owner names, the agent SHALL tell the owner that the studio
cannot reach it, and SHALL NOT start a sign-in to get around the refusal.

#### Scenario: Asked to change the owner's Nextcloud

- **WHEN** the owner asks the agent to restart their Nextcloud
- **THEN** the agent explains that the studio cannot reach it, and starts no sign-in
