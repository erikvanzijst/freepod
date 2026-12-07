# Spec Delta

## ADDED Requirements

### Requirement: A key carries the scopes of the caller that added it

Adding a key SHALL store the caller's scopes with it, as `ssh-key-data-model` defines.
A submission SHALL NOT supply scopes of its own.

#### Scenario: A scoped caller adds a key

- **WHEN** a caller with only `deployments:write git:write` adds a key
- **THEN** the stored key's scopes are `deployments:write git:write`

#### Scenario: A submission names scopes

- **WHEN** a submission includes a `scopes` field
- **THEN** it is refused as a submission that supplies a derived field

#### Scenario: A key already registered with broader scopes

- **WHEN** a caller with only `deployments:write` adds a key the account already holds
  with scopes `*`
- **THEN** it is refused as a duplicate, and the existing key keeps its scopes

## MODIFIED Requirements

### Requirement: Reads return one representation, and never private key material
A read MUST return, for each key, its fingerprint, label, key type, size in bits, public key body, registration time and scopes, as stored. It MUST NOT return private key material under any circumstance, since none is ever stored.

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

#### Scenario: The scopes are visible
- **WHEN** the owner lists keys that include one added by a studio's agent
- **THEN** that key's scopes read `deployments:write git:write`, and the owner's own keys' read `*`
