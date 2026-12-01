# Proposal

## Why

Some product settings can only be chosen when a deployment is created. Nextcloud's
"Sign in with Freepod" is one: its accounts are either Freepod subjects without
passwords or Nextcloud's own, and neither set can sign in under the other, so the chart
refuses to switch. Today nothing upstream of the chart knows this. Settings offers the
checkbox as if it could be changed, and an owner who changes it gets a failed reconcile
instead of an explanation. This matters now because catalog Nextcloud is about to gain
the setting: its existing installs will carry it switched off, and their owners must see
it off and locked, not as an invitation to break their app.

## What Changes

- A product template's value schema may mark a chart property `x-caelus-immutable:
  true`. Its value is chosen when the deployment is created and kept from then on.
- Templates and catalog files are checked when they are created or loaded: the marker
  is legal only as `true`, and only on a chart-routed scalar property reached through
  object properties alone that declares a `default`.
- A new deployment stores the default at any marked path its values leave out, so it
  holds the value from creation whoever creates it.
- A deployment update, including a move to another template, is refused with 409
  `immutable_value` when it would change or remove the stored value of a property the
  target template marks immutable. An update may still set such a property on a
  deployment that does not hold it yet, which is how existing deployments are brought
  onto a template that introduces one.
- Settings shows an immutable property the deployment holds as read-only, says why,
  and sends it back unchanged. The deploy dialog is unaffected: the value is chosen
  there as before.

## Capabilities

### New Capabilities
- `deployment-immutable-values`: what `x-caelus-immutable` means, where it is legal,
  and how deployment updates keep a stored immutable value.

### Modified Capabilities
- `product-catalog-format`: a catalog value schema may carry `x-caelus-immutable`, and
  the loader rejects a file that places it illegally.
- `edit-deployment-frontend`: Settings shows a held immutable value read-only with the
  reason, and sends it unchanged.

## Impact

- API: template creation and catalog loading validate the marker; deployment creation
  fills an omitted marked value from its default; the deployment update service compares stored and resulting values at the marked paths and raises a
  new conflict, `immutable_value`. Every caller of the update path is covered: the
  dashboard, the `freepod` client and project files, and the admin CLI's
  `update-deployment`.
- UI: the values form learns the marker, and Settings disables the marked fields the
  deployment holds.
- Charts are unaffected; a chart that guards a setting keeps its own guard.
- First user: catalog Nextcloud's `auth.enabled`, in a separate change.
