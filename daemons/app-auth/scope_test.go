package main

import (
	"encoding/json"
	"testing"
)

func TestScopeClaim(t *testing.T) {
	for _, ok := range []string{`"deployments:write git:read"`, `"deployments:write git:write"`, `"a_b-c9"`} {
		if got, err := scopeClaim(json.RawMessage(ok)); err != nil || `"`+got+`"` != ok {
			t.Errorf("%s: %q %v", ok, got, err)
		}
	}
	for _, bad := range []string{
		``, `null`, `42`, `["git:read"]`, `""`, `" "`,
		`"*"`, `"git:read *"`, `"Admin"`, `"git:Read"`, `"9git"`, `":git"`, `"git.read"`,
		`" git:read"`, `"git:read "`, `"git:read  admin"`, `"git:read\tadmin"`,
	} {
		if got, err := scopeClaim(json.RawMessage(bad)); err == nil {
			t.Errorf("%s accepted as %q", bad, got)
		}
	}
}
