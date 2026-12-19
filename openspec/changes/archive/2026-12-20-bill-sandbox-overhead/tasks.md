## 1. Declare the sandbox on the workloads

- [x] 1.1 Add a `sandbox` value (10m, 80Mi) to the custom and appstudio charts and add it to the main container's requests and limits when `runtimeClassName` is set; bump the charts to 0.16.6 and 0.2.40 and their catalog entries, and verify chart tests for the sandboxed and default renders and for quantities in other units
- [x] 1.2 Add the sandbox to the office docservice and converter containers when `runtime_class` is set
- [x] 1.3 Add `SANDBOX_CPU` and `SANDBOX_MEMORY` to sandboxed build Jobs, and floor a sandboxed build's usage at the same requests; verify manifest and usage tests

## 2. Drop the RuntimeClass overhead

- [x] 2.1 Remove `overhead` from the `gvisor` RuntimeClass in `tf/deps/sandbox`, and verify with a server-side dry run that the field can be changed in place
- [x] 2.2 Apply only after every sandboxed pod runs the new charts, API image and office module (see proposal, Impact)
