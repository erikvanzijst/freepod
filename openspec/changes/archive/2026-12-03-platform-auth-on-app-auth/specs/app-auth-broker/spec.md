# Spec Delta

## MODIFIED Requirements

### Requirement: One login host per environment

The broker SHALL be served on `https://login.freepod.eu` in production and `https://login.dev.freepod.eu` in development. It SHALL be the only component of app authentication that communicates with the identity provider, except that the verifier SHALL read the identity provider's discovery document and published signing keys, and nothing else, to verify bearer tokens on the platform host. Each environment's broker SHALL serve only that environment's deployments and that environment's platform host.

#### Scenario: Production app signs in through the production broker

- **WHEN** sign-in starts on a production app host
- **THEN** the browser is sent to `https://login.freepod.eu`

#### Scenario: Cross-environment request

- **WHEN** the production broker is asked to sign a user in to a hostname that belongs only to a development deployment
- **THEN** it refuses as it would for any unknown host

#### Scenario: Cross-environment platform host

- **WHEN** the production broker is asked to sign a user in to `dev.freepod.eu`
- **THEN** it refuses as it would for any unknown host

#### Scenario: The verifier reads only published keys

- **WHEN** the verifier communicates with the identity provider
- **THEN** it only reads the realm's discovery document and published signing keys, and never sends a user, a token or a credential there

### Requirement: Only deployments with authentication enabled are served

Before sending a browser to the identity provider, and again before issuing a code, the broker SHALL confirm that the requested host is either the environment's platform host, as configured, or the hostname of a deployment that is not deleted and has header authentication enabled, whatever its product. The platform host SHALL be checked first and SHALL NOT be looked up among deployments. The comparison SHALL be case-insensitive. Whether header authentication is enabled SHALL be judged from the release the deployment is currently serving, not from settings not yet rolled out, so the broker agrees with what the edge enforces: `auth.enabled` and `auth.protocol` each from the release's user value when it sets one, otherwise the template's system value, otherwise the contract's default, and enabled only when `auth.enabled` is true and `auth.protocol` is `header`. This SHALL apply to wildcard-domain and custom-domain hostnames alike. For any other host, the broker SHALL show an error page and SHALL NOT redirect anywhere.

#### Scenario: Custom domain

- **WHEN** sign-in starts for `shop.example.com`, the hostname of an auth-enabled `custom` deployment
- **THEN** the broker proceeds

#### Scenario: Platform host

- **WHEN** sign-in starts for the environment's platform host
- **THEN** the broker proceeds without reading any deployment

#### Scenario: Host without authentication enabled

- **WHEN** sign-in is requested for the hostname of a deployment that has not enabled authentication
- **THEN** the broker shows an error and issues no code

#### Scenario: Arbitrary host

- **WHEN** sign-in is requested for `evil.example`
- **THEN** the broker shows an error and does not redirect

#### Scenario: Authentication disabled mid-flow

- **WHEN** a deployment disables authentication after a user was sent to the identity provider, and the user then returns to the broker
- **THEN** the broker issues no code

#### Scenario: Another product

- **WHEN** sign-in starts for the hostname of an auth-enabled deployment of a product other than `custom`
- **THEN** the broker proceeds

#### Scenario: Enabled by the template

- **WHEN** sign-in starts for a deployment whose template sets `auth.enabled: true` as a system value and whose user values say nothing about `auth`
- **THEN** the broker proceeds

#### Scenario: User value over the template's default

- **WHEN** a deployment's template sets `auth.enabled: true` as a system value and its user values set `auth.enabled: false`
- **THEN** the broker treats authentication as disabled, as the chart renders it

#### Scenario: OIDC deployment

- **WHEN** header sign-in is requested for the hostname of a deployment with `auth.enabled: true` and `auth.protocol: oidc`
- **THEN** the broker shows an error and issues no code

### Requirement: Any Freepod account may sign in

Any Freepod account with a verified email SHALL be able to sign in to any auth-enabled app whose serving release has `auth.access: anyone`, and authorization inside such an app is the app's responsibility. For an app with `auth.access: listed`, the broker SHALL admit only the deployment's owner and the people on its access list, and SHALL refuse anyone else after they authenticate and before any consent page, with the no-access page on the broker's host and no code. For the platform host, the broker SHALL admit any account with a verified email, except where the environment requires a group (see platform-authentication), and SHALL apply no access list.

#### Scenario: Stranger signs in

- **WHEN** a Freepod user with no relation to an app's owner signs in to an app with `auth.access: anyone`
- **THEN** sign-in succeeds and the app receives their identity

#### Scenario: Stranger on a listed app

- **WHEN** a Freepod user who is neither the owner nor listed signs in to an app with `auth.access: listed`
- **THEN** the broker shows the no-access page, shows no consent page, and issues no code

#### Scenario: Owner on a listed app

- **WHEN** the owner signs in to their app with `auth.access: listed` and an empty list
- **THEN** sign-in succeeds

#### Scenario: Any account on the production platform host

- **WHEN** a user with a verified email signs in to `freepod.eu`
- **THEN** sign-in succeeds

#### Scenario: Group required on the development platform host

- **WHEN** a user who is not in `freepod-dev` signs in to `dev.freepod.eu`
- **THEN** the broker shows a refusal page and issues no code

### Requirement: Consent before first disclosure

The first time a user signs in to a given deployment, the broker SHALL show a consent page and SHALL issue no code until the user agrees. The page SHALL state:
- the app's hostname;
- that the app is operated by a Freepod user and not by Freepod;
- the details disclosed: name and email address, and the handle when the user's platform account holds one. The stable account identifier the app also receives is not listed.

Agreement SHALL be recorded per user and deployment, together with the claims disclosed. It SHALL NOT be asked for again on that deployment unless the broker would disclose a claim the recorded consent does not cover, such as `preferred_username` once the user has claimed a handle. A deployment deleted and recreated under the same hostname is a different deployment, so consent is asked for again. Declining SHALL issue no code and SHALL NOT be recorded. The consent submission SHALL be protected against cross-site request forgery.

The deployment's owner SHALL NOT be asked for consent on their own deployment, and nothing SHALL be recorded for them. The owner is recognized here only by the identity-provider subject their platform account is bound to; an owner whose account is bound to no subject yet is asked like anyone else.

The platform host is not a deployment and is operated by Freepod. The broker SHALL NOT show a consent page for it and SHALL NOT record consent for it.

#### Scenario: First visit

- **WHEN** Alice signs in to `milk.erik.freepod.eu` for the first time
- **THEN** she sees a consent page naming `milk.erik.freepod.eu` and listing name and email address

#### Scenario: Returning visit

- **WHEN** Alice signs in to `milk.erik.freepod.eu` again a week later
- **THEN** she is not asked for consent

#### Scenario: Owner's first visit

- **WHEN** Erik, whose account is bound to his identity-provider subject, signs in to his own `milk.erik.freepod.eu` for the first time
- **THEN** he is not asked for consent, and no consent is recorded

#### Scenario: Declined

- **WHEN** Alice declines consent
- **THEN** no code is issued, nothing is recorded, and she sees a page confirming the app received nothing

#### Scenario: More claims than consented

- **WHEN** a future version of the broker discloses a claim beyond those Alice consented to on `milk.erik.freepod.eu`
- **THEN** she is asked for consent again before any code is issued

#### Scenario: Recreated deployment

- **WHEN** the owner deletes the deployment and creates a new one with the same hostname
- **THEN** Alice is asked for consent again on her next sign-in

#### Scenario: Platform host

- **WHEN** Alice signs in to `freepod.eu` for the first time
- **THEN** she is not asked for consent, and no consent is recorded
