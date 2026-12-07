# Spec Delta

## ADDED Requirements

### Requirement: A key added through the custom write scope is restricted to custom deployments

A key added by a caller whose only deployment write access is `deployments:custom:write`
SHALL be stored with the product restriction `custom`. A key added by a caller holding
`deployments:write` SHALL be unrestricted, whatever else it holds. A submission SHALL NOT choose its own
restriction.

#### Scenario: A studio's agent adds a key

- **WHEN** a caller with only `deployments:custom:write` adds a key
- **THEN** the stored key carries the restriction `custom`

#### Scenario: The owner adds a key

- **WHEN** the owner adds a key with a session or with a CLI signed in through the browser
- **THEN** the stored key carries no restriction

#### Scenario: A key already registered without a restriction

- **WHEN** a caller with only `deployments:custom:write` adds a key the account already
  holds unrestricted
- **THEN** it is refused as a duplicate, and the existing key keeps no restriction

### Requirement: A custom-only caller sees and deletes only restricted keys

For a caller holding neither `deployments:read` nor `deployments:write`, the collection
SHALL hold only the keys restricted to `custom`, and reading or deleting any other key
SHALL answer as for a key that does not exist. A caller that can see an unrestricted key
SHALL need `deployments:write` to delete it, and SHALL otherwise receive `403` naming
`deployments:write`.

#### Scenario: The agent cannot revoke the owner's laptop key

- **WHEN** a caller with only `deployments:custom:write` deletes an unrestricted key by
  its fingerprint
- **THEN** it receives the not-found answer, and the key remains

#### Scenario: A caller that reads everything

- **WHEN** a caller with `deployments:read` and `deployments:custom:write` lists the keys
- **THEN** the listing holds every key of the account
- **AND** deleting an unrestricted key receives `403` naming `deployments:write`, while
  deleting a restricted one succeeds

## MODIFIED Requirements

### Requirement: Reads return one representation, and never private key material
A read MUST return, for each key, its fingerprint, label, key type, size in bits, public key body, registration time and product restriction (null when unrestricted). It MUST NOT return private key material under any circumstance, since none is ever stored.

The representation MUST be identical across listing, adding and reading a single key, so that a client can compare what it holds against what is registered without special-casing the path it arrived by.

The public key body MUST be returned in its normalized `<type> <blob>` form, without a trailing comment. The comment is not part of a key's identity — uniqueness is on the blob — and it has already been consumed as the default label, so returning it again would carry the same text twice under two fields that drift apart as soon as the label is edited.

#### Scenario: No private material in any response
- **WHEN** any SSH key endpoint returns a key
- **THEN** the response contains no private key material

#### Scenario: List, add and single read agree on shape
- **WHEN** a client adds a key, lists the collection, and reads that key on its own
- **THEN** the key's representation carries the same fields with the same meanings in all three responses

#### Scenario: The returned body omits the comment
- **WHEN** a user registers a key carrying a trailing comment and then reads it back
- **THEN** the returned public key body is the type and blob only, and the comment appears as the label instead

#### Scenario: The restriction is visible
- **WHEN** the owner lists keys that include one added by a caller without `deployments:write`
- **THEN** that key's product restriction reads `custom`, and the others' read null
