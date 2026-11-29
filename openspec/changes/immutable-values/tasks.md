# Tasks

## 1. Schema validation

- [ ] 1.1 In `template_values`, collect the paths of properties marked `x-caelus-immutable` and reject a schema that sets the marker to anything but `true`, or places it on a runtime property, an object or array, beneath `items`, or inside a combinator or conditional, naming the property; verified by new tests in the template-values test module covering each accepted and rejected placement.
- [ ] 1.2 Confirm template creation (API and admin CLI) and catalog loading reject a misplaced marker through that validation; verified by a template-create test and a catalog-load test that each fail on a marked runtime property and pass on a marked nested boolean.

## 2. Update refusal

- [ ] 2.1 Add the `immutable_value` conflict (409, carrying the path) beside `managed_by_project_file`, and refuse in `update_deployment` when the target template marks a path the stored chart values hold and the resulting values change or drop it; verified by update-service tests for changing, removing, re-sending, first-time setting, a move to a template without the marker, and an admin CLI update, each asserting the status, the code and that no release was created.
- [ ] 2.2 Document the marker in `api/README.md` next to the other schema markers, as one short paragraph linking the `deployment-immutable-values` spec; verified by reading the rendered section.

## 3. Settings dialog

- [ ] 3.1 Read the marker into each `UserValuesForm` field, and in edit mode render a marked field whose path the initial values hold as read-only with the note that it was chosen at deploy time and cannot be changed, submitting the stored value; an immutable field that is also managed shows the immutable note and offers no Take over; verified by `UserValuesForm` tests for a held value, an unheld value, create mode, and a managed-and-immutable field.
- [ ] 3.2 Show the API's `immutable_value` refusal in the dialog as a message naming the field, for a client that submits one anyway; verified by a dialog test with a mocked 409.

## 4. Integration

- [ ] 4.1 Run the full API suite and the UI tests, then on dev create a throwaway template marking a boolean immutable, deploy it, and confirm Settings shows the held value locked and that a direct API update changing it gets 409 `immutable_value`.
