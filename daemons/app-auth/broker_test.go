package main

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"slices"
	"strings"
	"testing"
	"time"
)

// fakeAuth stands in for Keycloak in the handler tests; the real exchange is
// covered against a stub provider in oidc_test.go.
type fakeAuth struct {
	id          identity
	err         error
	endSessions int
	params      authParams // of the last authorization request
	logoutBrand appBrand   // of the last end-session request
}

func (f *fakeAuth) authURL(state, nonce, verifier string, p authParams) (string, error) {
	f.params = p
	return "https://keycloak.example/auth?" + url.Values{"state": {state}}.Encode(), nil
}

func (f *fakeAuth) endSessionURL(state, postLogoutRedirect string, brand appBrand) (string, error) {
	f.endSessions++
	f.logoutBrand = brand
	return "https://keycloak.example/logout?" + url.Values{"state": {state}, "post_logout_redirect_uri": {postLogoutRedirect}}.Encode(), nil
}

func (f *fakeAuth) exchange(context.Context, string, string, string) (identity, error) {
	return f.id, f.err
}

func (f *fakeAuth) verifyLogout(context.Context, string, time.Time) (string, error) {
	return "", errors.New("fakeAuth verifies no logout tokens")
}

type brokerRig struct {
	t     *testing.T
	b     *broker
	st    *memStore
	auth  *fakeAuth
	clock *clock
	jar   map[string]string // the login host's cookies in the browser
	nonce string            // the app host's login cookie
}

func newBrokerRig(t *testing.T) *brokerRig {
	t.Helper()
	c := &clock{t: t0}
	st := newMemStore(c.now)
	st.hosts[milk] = "dep-milk"
	auth := &fakeAuth{id: identity{Sub: "3f2a", Email: "alice@example.com", Name: "Alice", KeycloakSID: "kc-session-1"}}
	return &brokerRig{
		t: t, st: st, auth: auth, clock: c, jar: map[string]string{}, nonce: "app-host-nonce",
		b: &broker{loginURL: login, keys: mustKeyring(t, "k1:"+testKey('a')), store: st, auth: auth, now: c.now, log: quiet, tenantDomain: "freepod.app"},
	}
}

func (g *brokerRig) do(method, target string, form url.Values) *httptest.ResponseRecorder {
	var r *http.Request
	if form != nil {
		r = httptest.NewRequest(method, target, strings.NewReader(form.Encode()))
		r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	} else {
		r = httptest.NewRequest(method, target, nil)
	}
	var pairs []string
	for k, v := range g.jar {
		pairs = append(pairs, k+"="+v)
	}
	if len(pairs) > 0 {
		r.Header.Set("Cookie", strings.Join(pairs, "; "))
	}
	w := httptest.NewRecorder()
	g.b.routes().ServeHTTP(w, r)
	for _, c := range w.Result().Cookies() {
		if c.MaxAge < 0 {
			delete(g.jar, c.Name)
		} else {
			g.jar[c.Name] = c.Value
		}
	}
	return w
}

func (g *brokerRig) start(host string) *httptest.ResponseRecorder {
	q := url.Values{"host": {host}, "rd": {"/lists"}, "n": {hashToken(g.nonce)}}
	return g.do("GET", "/start?"+q.Encode(), nil)
}

// returnFromIdP follows the broker's redirect to the IdP and comes back with
// the state it was given.
func (g *brokerRig) returnFromIdP(start *httptest.ResponseRecorder) *httptest.ResponseRecorder {
	loc, _ := url.Parse(start.Header().Get("Location"))
	return g.do("GET", "/callback?"+url.Values{"code": {"idp-code"}, "state": {loc.Query().Get("state")}}.Encode(), nil)
}

func formValue(t *testing.T, body, name string) string {
	t.Helper()
	i := strings.Index(body, `name="`+name+`" value="`)
	if i < 0 {
		t.Fatalf("no %s field in page", name)
	}
	rest := body[i+len(`name="`+name+`" value="`):]
	return rest[:strings.Index(rest, `"`)]
}

// redeemable checks a broker redirect points at the app host's callback with
// a code bound to that host, the return target, and the login cookie.
func (g *brokerRig) redeemable(w *httptest.ResponseRecorder, host string) {
	g.t.Helper()
	if w.Code != http.StatusFound {
		g.t.Fatalf("status %d: %s", w.Code, w.Body)
	}
	loc, _ := url.Parse(w.Header().Get("Location"))
	if loc.Scheme != "https" || loc.Host != host || loc.Path != reservedPrefix+"callback" {
		g.t.Fatalf("Location %s", loc)
	}
	code := loc.Query().Get("code")
	if len(code) < 43 {
		g.t.Fatalf("code %q is shorter than 256 random bits encode to", code)
	}
	rec, fresh, found, _ := g.st.redeemCode(context.Background(), sha256Bytes(code))
	if !found || !fresh || rec.Host != host || rec.ReturnPath != "/lists" || string(rec.NonceHash) != string(sha256Bytes(g.nonce)) || rec.Subject != "3f2a" ||
		rec.KeycloakSID != "kc-session-1" {
		g.t.Fatalf("code record %+v (found=%v fresh=%v)", rec, found, fresh)
	}
}

func TestBrokerFirstVisitAsksForConsent(t *testing.T) {
	g := newBrokerRig(t)
	start := g.start(milk)
	if start.Code != http.StatusFound || !strings.HasPrefix(start.Header().Get("Location"), "https://keycloak.example/") {
		t.Fatalf("start: %d %s", start.Code, start.Header().Get("Location"))
	}
	page := g.returnFromIdP(start)
	if page.Code != 200 {
		t.Fatalf("callback: %d", page.Code)
	}
	body := page.Body.String()
	for _, want := range []string{milk, "run by a Freepod user, not by Freepod", "Your name", "Alice", "Your email address", "alice@example.com"} {
		if !strings.Contains(body, want) {
			t.Errorf("consent page lacks %q", want)
		}
	}
	if len(g.st.codes) != 0 {
		t.Fatal("a code was issued before consent")
	}

	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"allow"}})
	g.redeemable(w, milk)
	if ok, _ := g.st.hasConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims); !ok {
		t.Fatal("consent not recorded")
	}
}

func TestBrokerDisclosesTheHandle(t *testing.T) {
	g := newBrokerRig(t)
	g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
	g.st.handles["3f2a"] = "alice"
	page := g.returnFromIdP(g.start(milk))
	body := page.Body.String()
	if page.Code != 200 || !strings.Contains(body, "Your handle") || !strings.Contains(body, "alice") {
		t.Fatalf("consent given before the handle was not asked again: %d", page.Code)
	}
	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"allow"}})
	g.redeemable(w, milk)
	if ok, _ := g.st.hasConsent(context.Background(), "3f2a", "dep-milk", []string{"preferred_username"}); !ok {
		t.Fatal("consent to the handle not recorded")
	}
	again := g.returnFromIdP(g.start(milk))
	if again.Code != http.StatusFound {
		t.Fatalf("asked again: %d", again.Code)
	}
	u, _ := url.Parse(again.Header().Get("Location"))
	rec, _, found, _ := g.st.redeemCode(context.Background(), sha256Bytes(u.Query().Get("code")))
	if !found || rec.Handle != "alice" {
		t.Fatalf("code record %+v", rec)
	}
}

func TestBrokerReturningVisitSkipsConsent(t *testing.T) {
	g := newBrokerRig(t)
	g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
	g.redeemable(g.returnFromIdP(g.start(milk)), milk)
}

func TestBrokerOwnerSkipsConsent(t *testing.T) {
	g := newBrokerRig(t)
	g.st.ownerSubjects["dep-milk"] = "3f2a"
	g.redeemable(g.returnFromIdP(g.start(milk)), milk)
	if len(g.st.consents) != 0 {
		t.Fatal("the owner's sign-in recorded consent")
	}

	t.Run("anyone else is still asked", func(t *testing.T) {
		g := newBrokerRig(t)
		g.st.ownerSubjects["dep-milk"] = "s-owner"
		w := g.returnFromIdP(g.start(milk))
		if w.Code != 200 || !strings.Contains(w.Body.String(), "Continue to") || len(g.st.codes) != 0 {
			t.Fatalf("%d codes=%d", w.Code, len(g.st.codes))
		}
	})
}

func TestConsentedOwnerNeedsABoundSubject(t *testing.T) {
	st := newMemStore(nil)
	st.owners["dep"] = "owner@example.com"
	b := &broker{store: st}
	for _, sub := range []string{"", "3f2a"} {
		if ok, err := b.consented(context.Background(), "dep", sub, disclosedClaims); ok || err != nil {
			t.Fatalf("subject %q consented=%v err=%v against an unbound owner", sub, ok, err)
		}
	}
	st.ownerSubjects["dep"] = "s-owner"
	if ok, _ := b.consented(context.Background(), "dep", "", disclosedClaims); ok {
		t.Fatal("an empty subject counts as the owner")
	}
	if ok, _ := b.consented(context.Background(), "dep", "s-owner", disclosedClaims); !ok {
		t.Fatal("the bound owner has not consented")
	}
}

func TestBrokerDecline(t *testing.T) {
	g := newBrokerRig(t)
	body := g.returnFromIdP(g.start(milk)).Body.String()
	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"deny"}})
	if w.Code != 200 || !strings.Contains(w.Body.String(), "did not receive") {
		t.Fatalf("%d %s", w.Code, w.Body)
	}
	if len(g.st.consents) != 0 || len(g.st.codes) != 0 {
		t.Fatal("declining recorded consent or issued a code")
	}
}

func TestBrokerConsentCSRF(t *testing.T) {
	g := newBrokerRig(t)
	g.returnFromIdP(g.start(milk))
	w := g.do("POST", "/consent", url.Values{"csrf": {"forged"}, "decision": {"allow"}})
	if w.Code != http.StatusBadRequest || len(g.st.consents) != 0 {
		t.Fatalf("%d, consents=%d", w.Code, len(g.st.consents))
	}

	g2 := newBrokerRig(t)
	body := g2.returnFromIdP(g2.start(milk)).Body.String()
	delete(g2.jar, consentCookie) // a cross-site POST carries no Lax cookie
	w = g2.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"allow"}})
	if w.Code != http.StatusBadRequest || len(g2.st.consents) != 0 {
		t.Fatalf("%d, consents=%d", w.Code, len(g2.st.consents))
	}
}

func TestBrokerRecreatedDeploymentAsksAgain(t *testing.T) {
	g := newBrokerRig(t)
	g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
	g.st.hosts[milk] = "dep-milk-2"
	w := g.returnFromIdP(g.start(milk))
	if w.Code != 200 || !strings.Contains(w.Body.String(), "Continue to") {
		t.Fatalf("%d", w.Code)
	}
}

func TestBrokerDeploymentReplacedWhileDeciding(t *testing.T) {
	g := newBrokerRig(t)
	body := g.returnFromIdP(g.start(milk)).Body.String()
	g.st.hosts[milk] = "dep-milk-2"
	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"allow"}})
	if w.Code != http.StatusConflict || len(g.st.consents) != 0 || len(g.st.codes) != 0 {
		t.Fatalf("%d consents=%d codes=%d", w.Code, len(g.st.consents), len(g.st.codes))
	}
}

func TestBrokerEligibility(t *testing.T) {
	for name, host := range map[string]string{
		"host without authentication": "plain-erik.freepod.app",
		"arbitrary host":              "evil.example",
	} {
		t.Run(name, func(t *testing.T) {
			g := newBrokerRig(t)
			w := g.start(host)
			if w.Code != http.StatusNotFound || w.Header().Get("Location") != "" {
				t.Fatalf("%d Location=%q", w.Code, w.Header().Get("Location"))
			}
		})
	}

	t.Run("custom domain", func(t *testing.T) {
		g := newBrokerRig(t)
		g.st.hosts["shop.example.com"] = "dep-shop"
		g.st.recordConsent(context.Background(), "3f2a", "dep-shop", disclosedClaims)
		g.redeemable(g.returnFromIdP(g.start("shop.example.com")), "shop.example.com")
	})

	t.Run("preview of an auth-enabled deployment", func(t *testing.T) {
		g := newBrokerRig(t)
		g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
		g.redeemable(g.returnFromIdP(g.start("preview-"+milk)), "preview-"+milk)
	})

	for name, host := range map[string]string{
		"preview of a host without authentication": "preview-plain-erik.freepod.app",
		"preview of an unknown host":               "preview-nothing-erik.freepod.app",
		"bare preview prefix":                      "preview-.freepod.app",
	} {
		t.Run(name, func(t *testing.T) {
			g := newBrokerRig(t)
			if w := g.start(host); w.Code != http.StatusNotFound || w.Header().Get("Location") != "" {
				t.Fatalf("%d Location=%q", w.Code, w.Header().Get("Location"))
			}
		})
	}

	t.Run("preview prefix on a custom domain", func(t *testing.T) {
		g := newBrokerRig(t)
		g.st.hosts["shop.example.com"] = "dep-shop"
		g.st.recordConsent(context.Background(), "3f2a", "dep-shop", disclosedClaims)
		if w := g.start("preview-shop.example.com"); w.Code != http.StatusNotFound || w.Header().Get("Location") != "" {
			t.Fatalf("%d Location=%q", w.Code, w.Header().Get("Location"))
		}
	})

	t.Run("authentication disabled mid-flow", func(t *testing.T) {
		g := newBrokerRig(t)
		g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
		start := g.start(milk)
		delete(g.st.hosts, milk)
		w := g.returnFromIdP(start)
		if w.Code != http.StatusNotFound || len(g.st.codes) != 0 {
			t.Fatalf("%d codes=%d", w.Code, len(g.st.codes))
		}
	})
}

func TestBrokerCallbackRejects(t *testing.T) {
	t.Run("state without its flow cookie", func(t *testing.T) {
		g := newBrokerRig(t)
		start := g.start(milk)
		g.jar = map[string]string{} // another browser
		if w := g.returnFromIdP(start); w.Code != http.StatusBadRequest {
			t.Fatalf("%d", w.Code)
		}
	})
	t.Run("forged state", func(t *testing.T) {
		g := newBrokerRig(t)
		g.start(milk)
		w := g.do("GET", "/callback?code=c&state=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", nil)
		if w.Code != http.StatusBadRequest {
			t.Fatalf("%d", w.Code)
		}
	})
	t.Run("unverified email", func(t *testing.T) {
		g := newBrokerRig(t)
		g.auth.err = errEmailUnverified
		w := g.returnFromIdP(g.start(milk))
		if w.Code != http.StatusForbidden || !strings.Contains(w.Body.String(), "verified") || len(g.st.codes) != 0 {
			t.Fatalf("%d", w.Code)
		}
	})
	t.Run("ID token without a session", func(t *testing.T) {
		g := newBrokerRig(t)
		idp := newStubIdP(t)
		g.b.auth = idp.auth()
		g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
		loc, _ := url.Parse(g.start(milk).Header().Get("Location"))
		code := idp.authorize(t, loc.String(), map[string]any{"email": "alice@example.com", "email_verified": true, "sid": nil})
		w := g.do("GET", "/callback?"+url.Values{"code": {code}, "state": {loc.Query().Get("state")}}.Encode(), nil)
		if w.Code != http.StatusServiceUnavailable || !strings.Contains(w.Body.String(), "try again later") || len(g.st.codes) != 0 {
			t.Fatalf("%d %s", w.Code, w.Body)
		}
	})
	t.Run("user cancelled at the identity provider", func(t *testing.T) {
		g := newBrokerRig(t)
		loc, _ := url.Parse(g.start(milk).Header().Get("Location"))
		w := g.do("GET", "/callback?error=access_denied&state="+loc.Query().Get("state"), nil)
		if w.Code != http.StatusBadRequest || len(g.st.codes) != 0 {
			t.Fatalf("%d", w.Code)
		}
	})
	t.Run("malformed start", func(t *testing.T) {
		g := newBrokerRig(t)
		if w := g.do("GET", "/start?host="+milk+"&n=short", nil); w.Code != http.StatusBadRequest {
			t.Fatalf("%d", w.Code)
		}
	})
}

func TestBrokerPagesAreHardened(t *testing.T) {
	g := newBrokerRig(t)
	w := g.returnFromIdP(g.start(milk))
	for _, h := range []string{"Content-Security-Policy", "X-Frame-Options", "Cache-Control"} {
		if w.Header().Get(h) == "" {
			t.Errorf("consent page without %s", h)
		}
	}
	if !strings.Contains(w.Header().Get("Content-Security-Policy"), "frame-ancestors 'none'") {
		t.Error("consent page can be framed (clickjacking)")
	}
}

func TestAssets(t *testing.T) {
	g := newBrokerRig(t)
	for path, ctype := range map[string]string{
		"/assets/app-auth.css": "text/css",
		"/assets/logo.svg":     "image/svg+xml",
		"/assets/fonts/schibsted-grotesk-wght-normal.woff2": "font/woff2",
	} {
		w := g.do("GET", path, nil)
		if w.Code != 200 || !strings.HasPrefix(w.Header().Get("Content-Type"), ctype) {
			t.Errorf("%s: %d %q", path, w.Code, w.Header().Get("Content-Type"))
		}
		// The verifier's page loads these from an app's host.
		if w.Header().Get("Access-Control-Allow-Origin") != "*" {
			t.Errorf("%s without CORS", path)
		}
	}
	for _, path := range []string{"/assets/", "/assets/fonts/", "/assets/../broker.go"} {
		if w := g.do("GET", path, nil); w.Code == 200 {
			t.Errorf("%s served: %d", path, w.Code)
		}
	}
}

func TestPagesLoadOnlyFromTheLoginHost(t *testing.T) {
	g := newBrokerRig(t)
	g.b.chrome = newChrome("https://login.dev.freepod.eu")
	w := g.returnFromIdP(g.start(milk))
	body := w.Body.String()
	if !strings.Contains(body, `href="https://login.dev.freepod.eu/assets/app-auth.css?v=`+cssVersion+`"`) {
		t.Fatal("stylesheet not loaded from the login host")
	}
	if !strings.Contains(body, `href="https://dev.freepod.eu/legal/privacy"`) {
		t.Fatal("no privacy policy link")
	}
	csp := w.Header().Get("Content-Security-Policy")
	for _, want := range []string{"default-src 'none'", "style-src https://login.dev.freepod.eu", "font-src https://login.dev.freepod.eu", "frame-ancestors 'none'"} {
		if !strings.Contains(csp, want) {
			t.Errorf("CSP %q lacks %q", csp, want)
		}
	}
	if strings.Contains(csp, "unsafe-inline") {
		t.Error("inline styles allowed")
	}
}

// logout starts sign-out for host and returns the state Keycloak would hand back.
func (g *brokerRig) logout(host, rd string) (*httptest.ResponseRecorder, string) {
	w := g.do("GET", "/logout?"+url.Values{"host": {host}, "rd": {rd}}.Encode(), nil)
	loc, _ := url.Parse(w.Header().Get("Location"))
	return w, loc.Query().Get("state")
}

func TestBrokerLogout(t *testing.T) {
	t.Run("eligible host goes to the identity provider and back", func(t *testing.T) {
		g := newBrokerRig(t)
		w, state := g.logout(milk, "/lists")
		loc, _ := url.Parse(w.Header().Get("Location"))
		if w.Code != http.StatusFound || loc.Host != "keycloak.example" || state == "" ||
			loc.Query().Get("post_logout_redirect_uri") != login+"/signed-out" {
			t.Fatalf("%d %s", w.Code, loc)
		}
		back := g.do("GET", "/signed-out?"+url.Values{"state": {state}}.Encode(), nil)
		if back.Code != http.StatusFound || back.Header().Get("Location") != "https://"+milk+"/lists" {
			t.Fatalf("%d %s", back.Code, back.Header().Get("Location"))
		}
	})

	for name, host := range map[string]string{
		"host without authentication": "plain-erik.freepod.app",
		"arbitrary host":              "evil.example",
		"no host":                     "",
	} {
		t.Run(name, func(t *testing.T) {
			g := newBrokerRig(t)
			w, _ := g.logout(host, "/")
			if w.Code < 400 || w.Header().Get("Location") != "" || g.auth.endSessions != 0 {
				t.Fatalf("%d Location=%q endSessions=%d", w.Code, w.Header().Get("Location"), g.auth.endSessions)
			}
		})
	}

	t.Run("return target is sanitized", func(t *testing.T) {
		g := newBrokerRig(t)
		_, state := g.logout(milk, "//evil.example/")
		back := g.do("GET", "/signed-out?"+url.Values{"state": {state}}.Encode(), nil)
		if back.Header().Get("Location") != "https://"+milk+"/" {
			t.Fatalf("Location %s", back.Header().Get("Location"))
		}
	})
}

func TestBrokerSignedOutRefusesUntrustedState(t *testing.T) {
	g := newBrokerRig(t)
	_, state := g.logout(milk, "/lists")
	flow, _ := g.b.keys.seal("flow", logoutState{Host: "evil.example", RD: "/"}, logoutTTL, g.clock.now())
	i := len(state) / 2
	tampered := state[:i] + map[bool]string{true: "B", false: "A"}[state[i] == 'A'] + state[i+1:]

	cases := map[string]func() string{
		"missing":       func() string { return "" },
		"tampered":      func() string { return tampered },
		"wrong purpose": func() string { return flow },
		"expired": func() string {
			g.clock.t = g.clock.t.Add(logoutTTL + time.Second)
			return state
		},
	}
	for _, name := range []string{"missing", "tampered", "wrong purpose", "expired"} {
		t.Run(name, func(t *testing.T) {
			w := g.do("GET", "/signed-out?"+url.Values{"state": {cases[name]()}}.Encode(), nil)
			if w.Code != http.StatusOK || w.Header().Get("Location") != "" || !strings.Contains(w.Body.String(), "signed out of Freepod") {
				t.Fatalf("%d Location=%q", w.Code, w.Header().Get("Location"))
			}
		})
	}
}

// One consent covers a deployment and its preview, whichever is visited first.
func TestBrokerPreviewSharesConsent(t *testing.T) {
	g := newBrokerRig(t)
	page := g.returnFromIdP(g.start("preview-" + milk))
	if page.Code != 200 || !strings.Contains(page.Body.String(), "preview-"+milk) {
		t.Fatalf("callback: %d", page.Code)
	}
	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, page.Body.String(), "csrf")}, "decision": {"allow"}})
	g.redeemable(w, "preview-"+milk)
	if ok, _ := g.st.hasConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims); !ok {
		t.Fatal("consent on the preview was not recorded for its deployment")
	}
	g.redeemable(g.returnFromIdP(g.start(milk)), milk)
}

func TestPreviewBase(t *testing.T) {
	for host, want := range map[string]string{
		"preview-studio-alice.freepod.app":     "studio-alice.freepod.app",
		"Preview-Studio-alice.freepod.app":     "studio-alice.freepod.app",
		"studio-alice.freepod.app":             "",
		"mypreview-studio-alice.freepod.app":   "",
		"preview-.freepod.app":                 "",
		"preview-studio":                       "",
		"preview-acme.example":                 "",
		"preview-photos.acme.example":          "",
		"preview-studio-alice.dev.freepod.app": "",
	} {
		got, ok := previewBase(host, "freepod.app")
		if got != want || ok != (want != "") {
			t.Errorf("previewBase(%q) = %q, %v; want %q", host, got, ok, want)
		}
	}
}

// listedRig is a broker rig whose milk deployment is `listed`, owned by
// owner@example.com, with Alice signing in.
func listedRig(t *testing.T) *brokerRig {
	g := newBrokerRig(t)
	g.st.listed["dep-milk"] = true
	g.st.owners["dep-milk"] = "owner@example.com"
	return g
}

func refusedWith(t *testing.T, w *httptest.ResponseRecorder, host, email, signOut string) {
	t.Helper()
	body := w.Body.String()
	if w.Code != http.StatusForbidden || w.Header().Get("Location") != "" {
		t.Fatalf("%d Location=%q", w.Code, w.Header().Get("Location"))
	}
	for _, want := range []string{"https://" + host, email, "ask whoever shared the link", `href="` + strings.ReplaceAll(signOut, "&", "&amp;") + `"`} {
		if !strings.Contains(body, want) {
			t.Errorf("no-access page lacks %q", want)
		}
	}
	if strings.Contains(body, "Continue to") {
		t.Error("a consent page was shown")
	}
}

func TestBrokerListedStranger(t *testing.T) {
	g := listedRig(t)
	g.st.list("dep-milk", "e-bob", "bob@example.com", "")
	w := g.returnFromIdP(g.start(milk))
	refusedWith(t, w, milk, "alice@example.com", login+"/logout?host="+milk+"&rd=%2F")
	if len(g.st.codes) != 0 || len(g.st.consents) != 0 || len(g.st.notices) != 0 {
		t.Fatal("a stranger got a code, recorded consent or notified the owner")
	}

	t.Run("even with consent from an earlier, open release", func(t *testing.T) {
		g := listedRig(t)
		g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
		refusedWith(t, g.returnFromIdP(g.start(milk)), milk, "alice@example.com", login+"/logout?host="+milk+"&rd=%2F")
		if len(g.st.codes) != 0 {
			t.Fatal("a code was issued")
		}
	})
}

func TestBrokerListedOwnerWithEmptyList(t *testing.T) {
	g := listedRig(t)
	g.auth.id.Email = "Owner@Example.com"
	body := g.returnFromIdP(g.start(milk)).Body.String()
	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"allow"}})
	g.redeemable(w, milk)
	if len(g.st.notices) != 0 {
		t.Fatalf("the owner's sign-in notified: %v", g.st.notices)
	}
}

func TestBrokerListedBoundOwner(t *testing.T) {
	t.Run("is admitted by subject under a changed email", func(t *testing.T) {
		g := listedRig(t)
		g.st.ownerSubjects["dep-milk"] = "3f2a"
		g.redeemable(g.returnFromIdP(g.start(milk)), milk)
	})

	t.Run("is not impersonated by another subject with the owner's email", func(t *testing.T) {
		g := listedRig(t)
		g.st.ownerSubjects["dep-milk"] = "s-owner"
		g.auth.id.Email = "owner@example.com"
		refusedWith(t, g.returnFromIdP(g.start(milk)), milk, "owner@example.com", login+"/logout?host="+milk+"&rd=%2F")
		if len(g.st.codes) != 0 {
			t.Fatal("a code was issued")
		}
	})
}

func TestBrokerListedFirstSignInBinds(t *testing.T) {
	g := listedRig(t)
	g.st.list("dep-milk", "e-alice", "alice@example.com", "")
	body := g.returnFromIdP(g.start(milk)).Body.String()
	if e := g.st.entry("dep-milk", "e-alice"); e.Subject != "" {
		t.Fatal("bound before a code was issued")
	}
	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"allow"}})
	g.redeemable(w, milk)
	if e := g.st.entry("dep-milk", "e-alice"); e.Subject != "3f2a" || g.st.names["e-alice"] != "Alice" {
		t.Fatalf("entry %+v", e)
	}
	if !slices.Equal(g.st.notices, []string{"e-alice"}) {
		t.Fatalf("notices %v", g.st.notices)
	}

	t.Run("a later sign-in does not notify again", func(t *testing.T) {
		g.redeemable(g.returnFromIdP(g.start(milk)), milk)
		if len(g.st.notices) != 1 {
			t.Fatalf("notices %v", g.st.notices)
		}
	})

	t.Run("without a consent page", func(t *testing.T) {
		g := listedRig(t)
		g.st.list("dep-milk", "e-alice", "alice@example.com", "")
		g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
		g.redeemable(g.returnFromIdP(g.start(milk)), milk)
		if e := g.st.entry("dep-milk", "e-alice"); e.Subject != "3f2a" {
			t.Fatalf("entry %+v", e)
		}
	})
}

func TestBrokerListedRemovedWhileDeciding(t *testing.T) {
	g := listedRig(t)
	g.st.list("dep-milk", "e-alice", "alice@example.com", "")
	body := g.returnFromIdP(g.start(milk)).Body.String()
	g.st.unlist("dep-milk", "e-alice")
	w := g.do("POST", "/consent", url.Values{"csrf": {formValue(t, body, "csrf")}, "decision": {"allow"}})
	refusedWith(t, w, milk, "alice@example.com", login+"/logout?host="+milk+"&rd=%2F")
	if len(g.st.codes) != 0 || len(g.st.consents) != 0 {
		t.Fatal("a removed person got a code or recorded consent")
	}
}

func TestBrokerListedPreviewUsesTheList(t *testing.T) {
	g := listedRig(t)
	preview := "preview-" + milk
	refusedWith(t, g.returnFromIdP(g.start(preview)), preview, "alice@example.com", login+"/logout?host="+preview+"&rd=%2F")
}

func TestBrokerListedListUnreadable(t *testing.T) {
	g := listedRig(t)
	g.st.accessErr = errors.New("database down")
	if w := g.returnFromIdP(g.start(milk)); w.Code != http.StatusServiceUnavailable || len(g.st.codes) != 0 {
		t.Fatalf("%d codes=%d", w.Code, len(g.st.codes))
	}
}

// TestSessionNamesTheKeycloakSession signs in through the broker and redeems
// the code at the verifier: the session names the Keycloak session the user
// signed in with, so that ending it ends the session (app-sign-out).
func TestSessionNamesTheKeycloakSession(t *testing.T) {
	g := newBrokerRig(t)
	g.st.recordConsent(context.Background(), "3f2a", "dep-milk", disclosedClaims)
	loc, _ := url.Parse(g.returnFromIdP(g.start(milk)).Header().Get("Location"))
	v := &verifier{keys: g.b.keys, store: g.st, loginURL: login, now: g.clock.now, log: quiet,
		patterns: newPatternCache(quiet), ended: readyEnded(g.st, g.clock.now)}
	w := v.do(fwd{host: milk, uri: loc.RequestURI(), header: cookieHeader(loginCookie + "=" + g.nonce)})
	var s session
	if err := v.keys.open("session", setCookieValue(t, w, sessionCookie), &s, v.now()); err != nil || s.KeycloakSID != "kc-session-1" {
		t.Fatalf("session %+v, %v", s, err)
	}

	t.Run("a session from before names none and is still valid", func(t *testing.T) {
		w := v.do(fwd{host: milk, uri: "/", header: cookieHeader(sessionCookie + "=" + v.sessionFor(t, alice, milk))})
		if w.Code != http.StatusOK || w.Header().Get("X-Freepod-User") != alice.Sub {
			t.Fatalf("status %d", w.Code)
		}
	})
}

func TestRobotsDisallowsAll(t *testing.T) {
	w := newBrokerRig(t).do("GET", "/robots.txt", nil)
	if w.Code != http.StatusOK || w.Body.String() != "User-agent: *\nDisallow: /\n" {
		t.Fatalf("status %d: %q", w.Code, w.Body)
	}
}
