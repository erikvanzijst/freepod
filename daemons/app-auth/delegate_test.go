package main

import (
	"encoding/json"
	"testing"
)

func TestDelegateClaim(t *testing.T) {
	const ok = `"deployment:7c1e4a2b-0d3f-4e5a-9b6c-1d2e3f4a5b6c"`
	if got, err := delegateClaim(json.RawMessage(ok)); err != nil || `"`+got+`"` != ok {
		t.Errorf("%s: %q %v", ok, got, err)
	}
	for _, bad := range []string{
		``, `null`, `42`, `""`, `["deployment:7c1e4a2b-0d3f-4e5a-9b6c-1d2e3f4a5b6c"]`,
		`"deployment:*"`, `"token:42"`, `"freepod-cli"`,
		`"deployment:7C1E4A2B-0D3F-4E5A-9B6C-1D2E3F4A5B6C"`,
		`"deployment:7c1e4a2b0d3f4e5a9b6c1d2e3f4a5b6c"`,
		`"deployment:{7c1e4a2b-0d3f-4e5a-9b6c-1d2e3f4a5b6c}"`,
		`"deployment:7c1e4a2b-0d3f-4e5a-9b6c-1d2e3f4a5b6c "`,
		`"deployment:7c1e4a2b-0d3f-4e5a-9b6c-1d2e3f4a5b6c\n"`,
		`"Deployment:7c1e4a2b-0d3f-4e5a-9b6c-1d2e3f4a5b6c"`,
		`"deployment:"`,
	} {
		if got, err := delegateClaim(json.RawMessage(bad)); err == nil {
			t.Errorf("%s accepted as %q", bad, got)
		}
	}
}
