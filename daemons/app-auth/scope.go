package main

import (
	"encoding/json"
	"errors"
	"regexp"
	"strings"
)

var scopeName = regexp.MustCompile(`^[a-z][a-z0-9:_-]*$`)

var errScopeClaim = errors.New("scope claim missing or malformed")

// scopeClaim reads the `scope` claim of a token from an issuer other than the
// realm: a space-separated list of names. The verifier checks only the syntax;
// what the names mean is the API's. A claim of `*` is refused, because only the
// verifier says a caller is unrestricted.
func scopeClaim(raw json.RawMessage) (string, error) {
	var claim string
	if len(raw) == 0 || json.Unmarshal(raw, &claim) != nil {
		return "", errScopeClaim
	}
	names := strings.Fields(claim)
	if len(names) == 0 || strings.Join(names, " ") != claim {
		return "", errScopeClaim
	}
	for _, n := range names {
		if !scopeName.MatchString(n) {
			return "", errScopeClaim
		}
	}
	return claim, nil
}
