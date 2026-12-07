# Proposal

## Why

Scopes say what a caller may do, not which deployments it may do it to, so a delegate
holding `deployments:write` reaches every app of the account. App Studio's credential
(`deployment-credentials`) needs that write access to build and run apps, but should
reach only the apps it built. Deployment selection is the second half of a fine-grained
grant: permissions per area from `api-scopes`, and a separate set of resources they
apply to, chosen per delegate.

## What Changes

- **Delegates.** A request may act through a delegate: software the account owner set
  up to act for them, named `deployment:<id>` for a deployment's credential. The edge
  states it in a new `X-Freepod-Delegate` header, taken from a platform-issued token's
  `azp`. People, signed in through the browser or the CLI, have no delegate.
- **A selection per delegate.** A delegate reaches only the deployments in its
  selection. A person reaches every deployment of the account, as today.
  - A deployment a delegate creates joins its selection.
  - The owner can add an existing deployment to a delegate's selection, and remove one.
  - A delegate's own deployment is never in its selection, and a delegate cannot
    change any selection.
- **Outside the selection, a deployment does not exist.** Every route that names a
  deployment answers `404`, listings omit it, and the hostname check treats it as
  unknown.
- **SSH keys.** A key records the delegate that added it. Such a key opens only the
  deployments in that delegate's current selection, while the delegate exists. A
  delegate sees and deletes only the keys it added.
- **Owner endpoints** to read and change a delegate's selection. No UI in this change.
- Nobody's access changes: no delegate exists until `deployment-credentials` issues
  the first platform token.

## Capabilities

### New Capabilities

- `deployment-selection`: who a delegate is, which deployments its selection holds,
  how a selection grows and shrinks, how the API hides what lies outside it, and the
  owner's endpoints to change it.

### Modified Capabilities

- `platform-authentication`: the verifier states a platform-issued token's delegate,
  and the edge strips a client-supplied `X-Freepod-Delegate`.
- `ssh-key-data-model`: a key records the delegate that added it, and is removed with
  that delegate.
- `ssh-key-api`: adding a key records the caller's delegate; a delegate sees and
  deletes only its own keys.
- `ssh-auth-resolver`: a delegate's key opens only the deployments in its selection.
- `hostname-check-endpoint`: a `deployment` outside the caller's selection is
  answered as unknown.

## Impact

- **Database:** a `deployment_delegation` table (delegate deployment, selected
  deployment) and a nullable `user_ssh_key.delegate_id`.
- **API:** the caller's delegate, resolved in `get_current_user`; one dependency on
  every route with `{deployment_id}`, with a convention test; the listing filter; the
  creation hook; the hostname check; the SSH key service; the delegation endpoints;
  deletion of a deployment's delegations and delegate keys.
- **app-auth:** a parser for the `azp` of a token of another issuer, wired in by
  `deployment-credentials` like the scope claim parser.
- **Terraform:** the edge strips `X-Freepod-Delegate` and passes it from the verifier
  (`tf/app/caelus/ingress.tf`); the SSH resolver's role reads the delegation table.
- **ssh-auth:** the resolver query consults the key's delegate and its selection.
- **`deployment-credentials`** wires the `azp` parser, and waits for this change.
- No CLI or UI change.
