package main

import (
	"encoding/json"
	"errors"
	"regexp"
)

var delegateName = regexp.MustCompile(`^deployment:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$`)

var errDelegateClaim = errors.New("azp claim missing or malformed")

// delegateClaim reads the `azp` claim of a token from an issuer other than the
// realm: the delegate the token was issued to, `deployment:<uuid>` with the
// UUID in lowercase canonical form. Whether that deployment exists is the
// API's to decide.
func delegateClaim(raw json.RawMessage) (string, error) {
	var claim string
	if len(raw) == 0 || json.Unmarshal(raw, &claim) != nil || !delegateName.MatchString(claim) {
		return "", errDelegateClaim
	}
	return claim, nil
}
