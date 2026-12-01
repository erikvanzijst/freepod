# deployment-immutable-values Specification

## Purpose
Defines `x-caelus-immutable`, the value-schema marker for a setting that is chosen when a
deployment is created and kept for the deployment's life, and how deployment updates keep it.

## Requirements

### Requirement: A schema may mark a chart property immutable
A product template's value schema MAY mark a property `x-caelus-immutable: true`. Such a
property's value SHALL be chosen when a deployment is created and SHALL NOT change for the
life of that deployment. A property without the marker SHALL keep its current meaning.

#### Scenario: A schema with an immutable sign-in setting
- **WHEN** a schema declares `auth.enabled` as a boolean with `x-caelus-immutable: true`
- **THEN** a deployment may be created with `auth.enabled` set to either value
- **AND** that value is kept by every later update of the deployment

#### Scenario: A schema without the marker
- **WHEN** a schema declares no property with `x-caelus-immutable`
- **THEN** every chart value may be changed by an update, as before

### Requirement: The marker is legal only on a chart scalar reached through objects
`x-caelus-immutable` SHALL be accepted only as `true` on a chart property of type
`string`, `number`, `integer` or `boolean` that is reached from the schema root through
object `properties` alone, never beneath `items`, a combinator or a conditional, and
that declares a `default` its own schema accepts. A schema placing it anywhere else, or
on a property without such a default, SHALL be rejected when a template is created and
when the catalog is loaded, naming the property.

#### Scenario: Marker on a nested boolean
- **WHEN** a schema marks `auth.enabled`, a boolean inside the object `auth`
- **THEN** the schema is accepted

#### Scenario: Marker on a runtime property
- **WHEN** a schema marks a property that is also `x-caelus-target: runtime`
- **THEN** the schema is rejected with an error naming the property

#### Scenario: Marker on an object
- **WHEN** a schema marks the object `auth` itself
- **THEN** the schema is rejected

#### Scenario: Marker inside a conditional branch
- **WHEN** a schema marks a property declared only under `then`
- **THEN** the schema is rejected

#### Scenario: Marker with a value other than true
- **WHEN** a schema sets `x-caelus-immutable: false` on a property
- **THEN** the schema is rejected

#### Scenario: Marker on a property without a default
- **WHEN** a schema marks a boolean that declares no `default`
- **THEN** the schema is rejected with an error naming the property

### Requirement: A created deployment holds every immutable value
When a deployment is created, every path its template marks immutable that the submitted
chart values leave out SHALL be stored with the property's `default`, so that the value
is chosen at creation whoever creates the deployment.

#### Scenario: Created without the value
- **WHEN** a deployment is created through the API with chart values that omit
  `auth.enabled`, whose schema default is `false`
- **THEN** the deployment's stored chart values hold `auth.enabled: false`
- **AND** a later update setting it to `true` is refused

#### Scenario: Created with the value
- **WHEN** a deployment is created with `auth.enabled: true`
- **THEN** the stored chart values hold `auth.enabled: true`

### Requirement: An update keeps a stored immutable value
A deployment update SHALL be refused when it would change or remove a value the
deployment holds at the path of a property marked immutable. This SHALL apply to every
update, including a move to another template, whoever makes it. An update SHALL be
allowed to set a marked property the deployment does not hold yet.

#### Scenario: Changing a held value
- **WHEN** a deployment holds `auth.enabled: false` and an update sets it to `true`
- **THEN** the update is refused

#### Scenario: Removing a held value
- **WHEN** a deployment holds `auth.enabled: false` and an update's values omit
  `auth.enabled`
- **THEN** the update is refused

#### Scenario: Sending a held value back unchanged
- **WHEN** a deployment holds `auth.enabled: false` and an update changes another value
  and carries `auth.enabled: false`
- **THEN** the update is accepted

#### Scenario: Setting a value the deployment does not hold
- **WHEN** a deployment holds no `auth` value and an update moving it to a template that
  marks `auth.enabled` immutable sets `auth.enabled: false`
- **THEN** the update is accepted
- **AND** later updates must keep `auth.enabled: false`

#### Scenario: An administrator's update
- **WHEN** an administrator updates a deployment through the admin CLI and changes a held
  immutable value
- **THEN** the update is refused as it would be for the owner

### Requirement: The target template decides what is immutable
Whether a property is immutable for an update SHALL be decided by the schema of the
template the update targets alone. A move to a template that does not mark a property,
or does not declare it, SHALL place no constraint on it.

#### Scenario: A move to a template that drops the marker
- **WHEN** a deployment holds `auth.enabled: true` and is moved to a template whose
  schema declares `auth.enabled` without the marker
- **THEN** the move may change `auth.enabled`

### Requirement: A refused update reports the immutable property
A refusal SHALL answer 409 with the code `immutable_value`, name the property's path,
and leave the deployment and its releases unchanged.

#### Scenario: Refused with the path
- **WHEN** an update is refused for changing a held `auth.enabled`
- **THEN** the response is 409 with code `immutable_value` naming `auth.enabled`
- **AND** no release is created
