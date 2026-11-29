# Design

## Context

A template's value schema already carries platform markers: `x-caelus-target` and
`x-caelus-sensitive` on properties, and `x-caelus-vars-additional` at the root
(`deployment-vars-schema-routing`). They are validated in one place
(`template_values.derive_projections`), which runs on template creation and catalog load.

Deployment updates replace the stored chart values wholesale with the submitted ones
(`deployments.update_deployment`), validate them against the target template, and
already refuse some changes: `managed_fields` blocks top-level keys that a project file
owns (`deployment_identity.refuse_managed_changes`). That mechanism is keyed by
top-level key and by the deployment, not the schema, so it cannot express a nested,
product-wide rule such as `auth.enabled`.

The Settings dialog renders the same `UserValuesForm` as the deploy dialog, filling each
field from the stored values or the schema default, and already shows managed fields
read-only.

## Goals / Non-Goals

**Goals:**
- One marker, validated where the other markers are, enforced in the one update path
  every caller shares.
- The dashboard never lets an owner submit an update the API will refuse.

**Non-Goals:**
- Immutable vars. Runtime values are write-only where sensitive and set through a
  separate API; no product needs one yet.
- Replacing a chart's own guard. A chart that refuses a mode switch keeps refusing; the
  marker moves the refusal to the API and the form, where it can be explained.
- An administrative override. An operator who must change a held value edits the stored
  values directly, knowing the chart may still refuse.

## Decisions

**Marker on the property, decided by the target template.** The marker sits beside the
property it governs, like `x-caelus-target`, so a template author reads it in place. The
update checks the target template's schema, because that is the schema the resulting
values must satisfy; a template that drops the marker is the author's way to lift it.
*Alternative:* a root-level list of immutable paths. Rejected: it separates the rule
from the property, and every rename must remember to update the list.

**Paths through object properties only.** Allowing the marker only on scalars reached
through `properties` gives every marked property one unambiguous path in the values
document, so comparing stored and resulting values is a lookup at that path.
Combinators, conditionals and `items` would make "the value at this property" depend on
which branch applies or which element. Scalars only, because an immutable object would
also freeze members a later template adds.

**Held means present.** A value is held when the stored chart values have the path, and
an absent value may be set once. This is what lets an existing deployment be moved onto a
template that introduces the property: the migration sets it explicitly (catalog
Nextcloud's pre-SSO installs get `auth.enabled: false`), and from then on it is held.
*Alternative:* treat a missing value as its schema default and lock that. Rejected:
defaults change between templates, and the migration could not record the real mode.

**Every new deployment holds it.** A marked property must declare a `default`, and
creation stores that default at any marked path the submitted values leave out. The
dashboard always submits a boolean, but the API, the `freepod` client and project files
need not, and a deployment created without the value would otherwise be free to set it
once later, which is the switch the chart refuses. Updates do not fill: "held means
present" stays the rule there, because migrations must record the real mode.

**Refuse in the shared update service.** The check runs in the update service after the
target template is resolved and before anything is stored, next to the managed-field
refusal, so the dashboard, the `freepod` client and project files, and the admin CLI all
get it. It raises a conflict (409) with code `immutable_value` and the path, like
`managed_by_project_file`.

**The form locks only what the deployment holds.** `UserValuesForm` reads the marker into
each field and, in edit mode, renders a marked field read-only when the initial values
contain its path, with a fixed explanatory tooltip on hover. The value it submits is the initial
value, which is the stored one. If a field is both managed by a project file and
immutable, the immutable tooltip wins for that field and taking the key over does not
unlock it. Managed keys are top-level while the marker is per field, so the key's
managed notice and Take over stay as long as some field under the key is not a held
immutable one, and disappear when none is: taking it over could make nothing editable.
A held immutable value is submitted even when a conditional hides its field, because
dropping it would be refused.

## Risks / Trade-offs

- [A template adds the marker to a property existing deployments hold with mixed values]
  → Each deployment keeps the value it holds; nothing is rewritten. That is the intent.
- [A migration forgets to set the value before deployments move] → They do not hold it,
  so Settings shows the schema default as editable and the chart's own guard still
  refuses a wrong switch. The Nextcloud change sets the value as part of moving each
  deployment.
- [A schema places the marker inside a conditional branch] → Rejected at template
  creation and catalog load, before any deployment depends on it.

## Migration Plan

No data migration. The marker means nothing until a template carries it. Deploy the API
first: an older UI simply lets an owner try a change the API now refuses with a
409. The first template to use it is catalog Nextcloud's, in its own change.
