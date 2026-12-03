package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/url"
	"strings"
	"testing"
)

const apex = "freepod.eu"

// deploymentBlindStore fails the test on any read that would consult a
// deployment, while handles and codes still work.
type deploymentBlindStore struct {
	*memStore
	t *testing.T
}

func (s deploymentBlindStore) eligible(context.Context, string) (headerApp, bool, error) {
	s.t.Fatal("the platform host was looked up among deployments")
	return headerApp{}, false, nil
}

func (s deploymentBlindStore) identity(context.Context, string) (appIdentity, error) {
	s.t.Fatal("the platform host's branding was looked up")
	return appIdentity{}, nil
}

func (s deploymentBlindStore) hasConsent(context.Context, string, string, []string) (bool, error) {
	s.t.Fatal("consent was read for the platform host")
	return false, nil
}

func (s deploymentBlindStore) recordConsent(context.Context, string, string, []string) error {
	s.t.Fatal("consent was recorded for the platform host")
	return nil
}

func (s deploymentBlindStore) accessList(context.Context, string) (accessList, error) {
	s.t.Fatal("an access list was read for the platform host")
	return accessList{}, nil
}

func newPlatformBrokerRig(t *testing.T, group string) *brokerRig {
	g := newBrokerRig(t)
	g.b.store = deploymentBlindStore{g.st, t}
	g.b.platformHost = apex
	g.b.platformGroup = group
	return g
}

func groups(names ...string) json.RawMessage {
	b, _ := json.Marshal(names)
	return b
}

func TestPlatformSignInSkipsDeploymentsConsentAndBranding(t *testing.T) {
	g := newPlatformBrokerRig(t, "")
	start := g.start(apex)
	if start.Code != http.StatusFound {
		t.Fatalf("start: %d %s", start.Code, start.Body)
	}
	if g.auth.params.brand != (appBrand{}) {
		t.Fatalf("the platform sign-in sent branding %+v", g.auth.params.brand)
	}
	g.redeemable(g.returnFromIdP(start), apex)
	if len(g.st.consents) != 0 {
		t.Fatal("consent recorded for the platform host")
	}
}

func TestPlatformHostRowIsNeverConsulted(t *testing.T) {
	g := newPlatformBrokerRig(t, "")
	g.st.hosts[apex] = "dep-squatter"
	g.st.listed["dep-squatter"] = true
	g.redeemable(g.returnFromIdP(g.start(apex)), apex)
}

func TestOtherEnvironmentsPlatformHostIsRefused(t *testing.T) {
	g := newBrokerRig(t)
	g.b.platformHost = apex
	w := g.start("dev.freepod.eu")
	if w.Code != http.StatusNotFound || w.Header().Get("Location") != "" {
		t.Fatalf("dev apex on the prod broker: %d %s", w.Code, w.Header().Get("Location"))
	}
}

func TestPlatformSignOutSendsNoBranding(t *testing.T) {
	g := newPlatformBrokerRig(t, "")
	g.auth.logoutBrand = appBrand{Name: "stale"}
	w := g.do("GET", "/logout?"+url.Values{"host": {apex}, "rd": {"/"}}.Encode(), nil)
	if w.Code != http.StatusFound || g.auth.logoutBrand != (appBrand{}) {
		t.Fatalf("logout: %d brand %+v", w.Code, g.auth.logoutBrand)
	}
}

func TestPlatformGroupGate(t *testing.T) {
	cases := []struct {
		name   string
		group  string
		claim  json.RawMessage
		admits bool
	}{
		{"member", "freepod-dev", groups("staff", "freepod-dev"), true},
		{"non-member", "freepod-dev", groups("staff"), false},
		{"no claim", "freepod-dev", nil, false},
		{"not an array", "freepod-dev", json.RawMessage(`"freepod-dev"`), false},
		{"non-string entry", "freepod-dev", json.RawMessage(`["freepod-dev", 7]`), false},
		{"path, not a name", "freepod-dev", groups("/freepod-dev"), false},
		{"no group configured", "", nil, true},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			g := newPlatformBrokerRig(t, c.group)
			g.auth.id.Groups = c.claim
			w := g.returnFromIdP(g.start(apex))
			if c.admits {
				g.redeemable(w, apex)
				return
			}
			body := w.Body.String()
			if w.Code != http.StatusForbidden || len(g.st.codes) != 0 {
				t.Fatalf("refusal: %d, %d codes", w.Code, len(g.st.codes))
			}
			signOut := "https://login.freepod.eu/logout?" + url.Values{"host": {apex}, "rd": {"/"}}.Encode()
			for _, want := range []string{apex, "freepod-dev", "alice@example.com", strings.ReplaceAll(signOut, "&", "&amp;")} {
				if !strings.Contains(body, want) {
					t.Errorf("refusal page lacks %q", want)
				}
			}
		})
	}
}

func TestTenantSignInIgnoresThePlatformGroup(t *testing.T) {
	g := newBrokerRig(t)
	g.b.platformHost = apex
	g.b.platformGroup = "freepod-dev"
	g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
	g.redeemable(g.returnFromIdP(g.start(milk)), milk)
}
