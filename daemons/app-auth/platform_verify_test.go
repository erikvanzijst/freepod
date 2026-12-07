package main

import (
	"bytes"
	"crypto/rand"
	"crypto/rsa"
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	jose "github.com/go-jose/go-jose/v4"
)

const testIssuer = "https://keycloak.example/realms/freepod"

// realm is a stand-in Keycloak: discovery and a JWKS, with a counter of key
// fetches and a switch that takes it down.
type realm struct {
	t       *testing.T
	srv     *httptest.Server
	keys    map[string]*rsa.PrivateKey
	fetches atomic.Int32
	down    atomic.Bool
}

func newRealm(t *testing.T) *realm {
	t.Helper()
	r := &realm{t: t, keys: map[string]*rsa.PrivateKey{}}
	r.addKey("k1")
	mux := http.NewServeMux()
	mux.HandleFunc("/realms/freepod/.well-known/openid-configuration", func(w http.ResponseWriter, _ *http.Request) {
		if r.down.Load() {
			http.Error(w, "down", 503)
			return
		}
		json.NewEncoder(w).Encode(map[string]string{"jwks_uri": r.srv.URL + "/certs"})
	})
	mux.HandleFunc("/certs", func(w http.ResponseWriter, _ *http.Request) {
		r.fetches.Add(1)
		if r.down.Load() {
			http.Error(w, "down", 503)
			return
		}
		var set jose.JSONWebKeySet
		for kid, k := range r.keys {
			set.Keys = append(set.Keys, jose.JSONWebKey{Key: &k.PublicKey, KeyID: kid, Algorithm: "RS256", Use: "sig"})
		}
		json.NewEncoder(w).Encode(set)
	})
	r.srv = httptest.NewServer(mux)
	t.Cleanup(r.srv.Close)
	return r
}

func (r *realm) addKey(kid string) {
	k, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		r.t.Fatal(err)
	}
	r.keys[kid] = k
}

// claims are a valid dev CLI access token's, as the design records them.
func cliClaims(now time.Time) map[string]any {
	return map[string]any{
		"iss": testIssuer, "aud": "freepod-dev", "azp": "freepod-cli-dev", "typ": "Bearer",
		"exp": now.Add(5 * time.Minute).Unix(), "iat": now.Unix(),
		"sub": "b0b", "email": "bob@example.com", "email_verified": true,
		"name": "Bob Bøb", "preferred_username": "bob", "groups": []string{"freepod-dev"}, "sid": "kc-bob",
	}
}

func (r *realm) sign(kid string, claims map[string]any) string {
	r.t.Helper()
	key := r.keys[kid]
	if key == nil {
		var err error
		if key, err = rsa.GenerateKey(rand.Reader, 2048); err != nil {
			r.t.Fatal(err)
		}
	}
	return signWith(r.t, jose.SigningKey{Algorithm: jose.RS256, Key: key}, kid, claims)
}

func signWith(t *testing.T, key jose.SigningKey, kid string, claims map[string]any) string {
	t.Helper()
	opts := (&jose.SignerOptions{}).WithType("JWT")
	if kid != "" {
		opts = opts.WithHeader("kid", kid)
	}
	s, err := jose.NewSigner(key, opts)
	if err != nil {
		t.Fatal(err)
	}
	payload, _ := json.Marshal(claims)
	jws, err := s.Sign(payload)
	if err != nil {
		t.Fatal(err)
	}
	out, err := jws.CompactSerialize()
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func with(c map[string]any, kv ...any) map[string]any {
	for i := 0; i < len(kv); i += 2 {
		if kv[i+1] == nil {
			delete(c, kv[i].(string))
		} else {
			c[kv[i].(string)] = kv[i+1]
		}
	}
	return c
}

const devApex = "dev.freepod.eu"

var apiPublic = publicParam(`^/api/products/?$`, `^/api/static/.*`)

func newPlatformVerifier(t *testing.T, group string) (*verifier, *memStore, *clock, *realm) {
	t.Helper()
	v, st, c := newTestVerifier(t)
	r := newRealm(t)
	bv := newBearerVerifier(r.srv.URL+"/realms/freepod", "freepod-dev", group, c.now, quiet)
	bv.issuer = testIssuer
	bv.keys.issuer = r.srv.URL + "/realms/freepod"
	v.platform = &platform{host: devApex, group: group, bearer: bv}
	return v, st, c, r
}

func bearer(tok string) http.Header { return http.Header{"Authorization": {"Bearer " + tok}} }

func api(h http.Header, uri string) fwd {
	return fwd{host: devApex, uri: uri, public: apiPublic, header: h}
}

func wantChallenge(t *testing.T, w *httptest.ResponseRecorder, status int, challenge string) {
	t.Helper()
	if w.Code != status || w.Header().Get("WWW-Authenticate") != challenge {
		t.Fatalf("got %d %q, want %d %q", w.Code, w.Header().Get("WWW-Authenticate"), status, challenge)
	}
	if w.Header().Get("Location") != "" || !strings.HasPrefix(w.Header().Get("Content-Type"), "text/plain") {
		t.Fatalf("refusal has Location %q, Content-Type %q", w.Header().Get("Location"), w.Header().Get("Content-Type"))
	}
	noIdentity(t, w)
}

func noIdentity(t *testing.T, w *httptest.ResponseRecorder) {
	t.Helper()
	for _, h := range append(identityHeaders, credentialHeader, scopeHeader, delegateHeader, "Authorization") {
		if w.Header().Get(h) != "" {
			t.Fatalf("response sets %s", h)
		}
	}
}

const (
	invalidToken      = `Bearer realm="freepod", error="invalid_token"`
	insufficientScope = `Bearer realm="freepod", error="insufficient_scope"`
	noCredential      = `Bearer realm="freepod"`
)

func TestPlatformBearerValid(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "freepod-dev")
	w := v.do(api(bearer(r.sign("k1", cliClaims(t0))), "/api/me"))
	if w.Code != 200 {
		t.Fatalf("status %d: %s", w.Code, w.Body)
	}
	want := map[string]string{
		"X-Freepod-User": "b0b", "Remote-User": "b0b", "X-Forwarded-User": "b0b",
		"X-Freepod-Email": "bob@example.com", "X-Forwarded-Email": "bob@example.com",
		"X-Freepod-Name": "Bob%20B%C3%B8b", credentialHeader: "bearer", scopeHeader: "*",
	}
	for k, val := range want {
		if got := w.Header().Get(k); got != val {
			t.Errorf("%s = %q, want %q", k, got, val)
		}
	}
	for _, h := range []string{"X-Freepod-Username", "X-Forwarded-Preferred-Username", "Authorization"} {
		if w.Header().Get(h) != "" {
			t.Errorf("response sets %s", h)
		}
	}
}

func TestPlatformBearerScopeClaimIsNoGrant(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "")
	for _, claim := range []any{"openid email profile", "git:read", 42} {
		w := v.do(api(bearer(r.sign("k1", with(cliClaims(t0), "scope", claim))), "/api/me"))
		if w.Code != 200 || w.Header().Get(scopeHeader) != "*" {
			t.Errorf("scope claim %v: %d, scope %q", claim, w.Code, w.Header().Get(scopeHeader))
		}
	}
}

func TestPlatformBearerNameFallsBackToUsername(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "")
	w := v.do(api(bearer(r.sign("k1", with(cliClaims(t0), "name", nil))), "/api/me"))
	if w.Code != 200 || w.Header().Get("X-Freepod-Name") != "bob" {
		t.Fatalf("%d name %q", w.Code, w.Header().Get("X-Freepod-Name"))
	}
}

func TestPlatformBearerAudienceArray(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "")
	w := v.do(api(bearer(r.sign("k1", with(cliClaims(t0), "aud", []string{"account", "freepod-dev"}))), "/api/me"))
	if w.Code != 200 {
		t.Fatalf("status %d", w.Code)
	}
}

func TestPlatformBearerRefusals(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "freepod-dev")
	hs := signWith(t, jose.SigningKey{Algorithm: jose.HS512, Key: bytes.Repeat([]byte{1}, 64)}, "k1", with(cliClaims(t0), "typ", "Offline"))
	cases := map[string]string{
		"garbage":               "Bearer garbage",
		"HS512 refresh token":   "Bearer " + hs,
		"ID token":              "Bearer " + r.sign("k1", with(cliClaims(t0), "typ", "ID")),
		"offline token":         "Bearer " + r.sign("k1", with(cliClaims(t0), "typ", "Offline")),
		"account audience only": "Bearer " + r.sign("k1", with(cliClaims(t0), "aud", "account")),
		"other environment":     "Bearer " + r.sign("k1", with(cliClaims(t0), "aud", "freepod-prod")),
		"expired":               "Bearer " + r.sign("k1", with(cliClaims(t0), "exp", t0.Unix())),
		"no expiry":             "Bearer " + r.sign("k1", with(cliClaims(t0), "exp", nil)),
		"nbf in the future":     "Bearer " + r.sign("k1", with(cliClaims(t0), "nbf", t0.Add(2*time.Minute).Unix())),
		"other issuer":          "Bearer " + r.sign("k1", with(cliClaims(t0), "iss", "https://keycloak.example/realms/other")),
		"email unverified":      "Bearer " + r.sign("k1", with(cliClaims(t0), "email_verified", false)),
		"email_verified string": "Bearer " + r.sign("k1", with(cliClaims(t0), "email_verified", "true")),
		"email_verified absent": "Bearer " + r.sign("k1", with(cliClaims(t0), "email_verified", nil)),
		"no email":              "Bearer " + r.sign("k1", with(cliClaims(t0), "email", nil)),
		"no subject":            "Bearer " + r.sign("k1", with(cliClaims(t0), "sub", nil)),
		"signed by another key": "Bearer " + signWith(t, jose.SigningKey{Algorithm: jose.RS256, Key: mustRSA(t)}, "k1", cliClaims(t0)),
		"no key id":             "Bearer " + signWith(t, jose.SigningKey{Algorithm: jose.RS256, Key: r.keys["k1"]}, "", cliClaims(t0)),
		"basic scheme":          "Basic Ym9iOnB3",
		"oversized":             "Bearer " + strings.Repeat("a", maxBearerLen) + ".b.c",
		"two spaces":            "Bearer  " + r.sign("k1", cliClaims(t0)),
	}
	for name, header := range cases {
		t.Run(name, func(t *testing.T) {
			wantChallenge(t, v.do(api(http.Header{"Authorization": {header}}, "/api/me")), 401, invalidToken)
		})
	}
	t.Run("two Authorization headers", func(t *testing.T) {
		tok := "Bearer " + r.sign("k1", cliClaims(t0))
		wantChallenge(t, v.do(api(http.Header{"Authorization": {tok, tok}}, "/api/me")), 401, invalidToken)
	})
}

func TestPlatformBearerNbfLeeway(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "")
	if w := v.do(api(bearer(r.sign("k1", with(cliClaims(t0), "nbf", t0.Add(30*time.Second).Unix()))), "/api/me")); w.Code != 200 {
		t.Fatalf("nbf 30 s ahead: %d", w.Code)
	}
}

func mustRSA(t *testing.T) *rsa.PrivateKey {
	k, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	return k
}

func TestPlatformBearerGroup(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "freepod-dev")
	for name, claims := range map[string]map[string]any{
		"non-member": with(cliClaims(t0), "groups", []string{"staff"}),
		"no claim":   with(cliClaims(t0), "groups", nil),
		"malformed":  with(cliClaims(t0), "groups", []any{"freepod-dev", 1}),
	} {
		t.Run(name, func(t *testing.T) {
			w := v.do(api(bearer(r.sign("k1", claims)), "/api/me"))
			wantChallenge(t, w, 403, insufficientScope)
			if !strings.Contains(w.Body.String(), "freepod-dev") {
				t.Fatalf("body %q does not name the group", w.Body)
			}
		})
	}
	prod, _, _, pr := newPlatformVerifier(t, "")
	if w := prod.do(api(bearer(pr.sign("k1", with(cliClaims(t0), "groups", nil))), "/api/me")); w.Code != 200 {
		t.Fatalf("ungated environment: %d", w.Code)
	}
}

func TestPlatformBearerPrecedesTheSession(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "")
	cookie := sessionCookie + "=" + v.sessionFor(t, alice, devApex)
	h := cookieHeader(cookie)
	h.Set("Authorization", "Bearer garbage")
	wantChallenge(t, v.do(api(h, "/api/me")), 401, invalidToken)

	h = cookieHeader(cookie)
	h.Set("Authorization", "Bearer "+r.sign("k1", cliClaims(t0)))
	w := v.do(api(h, "/api/me"))
	if w.Code != 200 || w.Header().Get("X-Freepod-User") != "b0b" || w.Header().Get(credentialHeader) != "bearer" {
		t.Fatalf("%d as %q", w.Code, w.Header().Get("X-Freepod-User"))
	}
}

func TestPlatformBearerOnPublicPaths(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "freepod-dev")
	expired := r.sign("k1", with(cliClaims(t0), "exp", t0.Unix()))
	outsider := r.sign("k1", with(cliClaims(t0), "groups", nil))
	for name, h := range map[string]http.Header{"invalid": bearer(expired), "group-denied": bearer(outsider)} {
		w := v.do(api(h, "/api/products"))
		if w.Code != 200 {
			t.Fatalf("%s: %d", name, w.Code)
		}
		noIdentity(t, w)
	}
	w := v.do(api(bearer(r.sign("k1", cliClaims(t0))), "/api/products"))
	if w.Code != 200 || w.Header().Get("X-Freepod-User") != "b0b" || w.Header().Get(credentialHeader) != "bearer" {
		t.Fatalf("valid token on a public path: %d %q", w.Code, w.Header().Get("X-Freepod-User"))
	}
}

func TestPlatformBearerCrossOrigin(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "")
	h := bearer(r.sign("k1", cliClaims(t0)))
	h.Set("Origin", "https://evil.example")
	h.Set("Sec-Fetch-Site", "cross-site")
	f := api(h, "/api/deployments")
	f.method = "POST"
	if w := v.do(f); w.Code != 200 || w.Header().Get("X-Freepod-User") != "b0b" {
		t.Fatalf("cross-origin bearer POST: %d", w.Code)
	}
}

func TestPlatformKeys(t *testing.T) {
	t.Run("unreachable at start", func(t *testing.T) {
		v, _, c, r := newPlatformVerifier(t, "")
		r.down.Store(true)
		tok := r.sign("k1", cliClaims(t0))
		if w := v.do(api(bearer(tok), "/api/me")); w.Code != 503 {
			t.Fatalf("status %d", w.Code)
		}
		if w := v.do(api(bearer(tok), "/api/products")); w.Code != 200 {
			t.Fatalf("public path: %d", w.Code)
		}
		r.down.Store(false)
		c.t = c.t.Add(keyRefetchWait)
		if w := v.do(api(bearer(tok), "/api/me")); w.Code != 200 {
			t.Fatalf("after recovery: %d", w.Code)
		}
	})
	t.Run("rotation", func(t *testing.T) {
		v, _, c, r := newPlatformVerifier(t, "")
		v.do(api(bearer(r.sign("k1", cliClaims(t0))), "/api/me"))
		c.t = c.t.Add(keyRefetchWait)
		r.addKey("k2")
		if w := v.do(api(bearer(r.sign("k2", cliClaims(c.t))), "/api/me")); w.Code != 200 {
			t.Fatalf("token signed with the new key: %d", w.Code)
		}
	})
	t.Run("random key IDs", func(t *testing.T) {
		v, _, _, r := newPlatformVerifier(t, "")
		v.do(api(bearer(r.sign("k1", cliClaims(t0))), "/api/me"))
		before := r.fetches.Load()
		for i := range 50 {
			kid := "unknown-" + string(rune('a'+i%26)) + string(rune('a'+i/26))
			wantChallenge(t, v.do(api(bearer(r.sign(kid, cliClaims(t0))), "/api/me")), 401, invalidToken)
		}
		if n := r.fetches.Load() - before; n > 1 {
			t.Fatalf("%d key fetches within 30 s", n)
		}
	})
	t.Run("unknown key refetched once", func(t *testing.T) {
		v, _, c, r := newPlatformVerifier(t, "")
		v.do(api(bearer(r.sign("k1", cliClaims(t0))), "/api/me"))
		c.t = c.t.Add(keyRefetchWait)
		before := r.fetches.Load()
		wantChallenge(t, v.do(api(bearer(r.sign("nope", cliClaims(c.t))), "/api/me")), 401, invalidToken)
		if n := r.fetches.Load() - before; n != 1 {
			t.Fatalf("%d fetches for an unknown key", n)
		}
	})
}

func TestPlatformSessions(t *testing.T) {
	v, _, c, _ := newPlatformVerifier(t, "freepod-dev")
	cookie := sessionCookie + "=" + v.sessionFor(t, session{Sub: "3f2a", Email: "alice@example.com", Name: "Alice", Handle: "alice"}, devApex)
	w := v.do(api(cookieHeader(cookie, "theme=dark"), "/api/me"))
	if w.Code != 200 || w.Header().Get(credentialHeader) != "session" || w.Header().Get(scopeHeader) != "*" || w.Header().Get("X-Freepod-Username") != "alice" || w.Header().Get("Cookie") != "theme=dark" {
		t.Fatalf("%d credential %q scope %q cookie %q", w.Code, w.Header().Get(credentialHeader), w.Header().Get(scopeHeader), w.Header().Get("Cookie"))
	}

	t.Run("a tenant session is no platform session", func(t *testing.T) {
		tenant := sessionCookie + "=" + v.sessionFor(t, alice, milk)
		wantChallenge(t, v.do(api(cookieHeader(tenant), "/api/me")), 401, noCredential)
	})
	t.Run("a platform session is no tenant session", func(t *testing.T) {
		if w := v.do(fwd{host: milk, uri: "/", header: cookieHeader(cookie)}); w.Code != 401 {
			t.Fatalf("status %d", w.Code)
		}
	})
	t.Run("cross-origin POST", func(t *testing.T) {
		h := cookieHeader(cookie)
		h.Set("Sec-Fetch-Site", "cross-site")
		f := api(h, "/api/deployments")
		f.method = "POST"
		wantChallenge(t, v.do(f), 401, noCredential)
	})
	t.Run("the access list parameter is ignored", func(t *testing.T) {
		f := api(cookieHeader(cookie), "/api/me")
		f.edge = map[string][]string{"l": {"1"}}
		if w := v.do(f); w.Code != 200 {
			t.Fatalf("status %d", w.Code)
		}
	})
	t.Run("anonymous", func(t *testing.T) {
		w := v.do(api(nil, "/api/products"))
		if w.Code != 200 {
			t.Fatalf("public: %d", w.Code)
		}
		noIdentity(t, w)
		wantChallenge(t, v.do(api(http.Header{"Accept": {"application/json"}, "Sec-Fetch-Mode": {"cors"}}, "/api/me")), 401, noCredential)
		wantChallenge(t, v.do(api(nil, "/api/me?x=/api/products")), 401, noCredential)
		nav := v.do(api(navigate(nil), "/api/me"))
		if nav.Code != 302 || !strings.Contains(nav.Header().Get("Location"), "rd=%2Fapi%2Fme") {
			t.Fatalf("navigation: %d %s", nav.Code, nav.Header().Get("Location"))
		}
	})
	t.Run("expires after 12 hours", func(t *testing.T) {
		defer func() { c.t = t0 }()
		c.t = t0.Add(platformSessionTTL - time.Minute)
		if w := v.do(api(cookieHeader(cookie), "/api/me")); w.Code != 200 {
			t.Fatalf("a minute before: %d", w.Code)
		}
		c.t = t0.Add(platformSessionTTL + time.Minute)
		wantChallenge(t, v.do(api(cookieHeader(cookie), "/api/me")), 401, noCredential)
		tenant := sessionCookie + "=" + v.sessionFor(t, alice, milk)
		if w := v.do(fwd{host: milk, uri: "/", header: cookieHeader(tenant)}); w.Code != 200 {
			t.Fatalf("a tenant session of the same age: %d", w.Code)
		}
	})
}

func TestPlatformCallbackSealsTwelveHours(t *testing.T) {
	v, st, c, _ := newPlatformVerifier(t, "")
	code := issue(t, st, devApex, "nonce", "/deployments")
	w := v.do(fwd{host: devApex, uri: reservedPrefix + "callback?code=" + code, header: cookieHeader(loginCookie + "=nonce")})
	if w.Code != 302 || w.Header().Get("Location") != "https://"+devApex+"/deployments" {
		t.Fatalf("%d %s", w.Code, w.Header().Get("Location"))
	}
	var sc *http.Cookie
	for _, k := range w.Result().Cookies() {
		if k.Name == sessionCookie {
			sc = k
		}
	}
	if sc == nil || sc.MaxAge != 43200 || sc.Domain != "" {
		t.Fatalf("session cookie %+v", sc)
	}
	c.t = t0.Add(platformSessionTTL + time.Minute)
	wantChallenge(t, v.do(api(cookieHeader(sessionCookie+"="+sc.Value), "/api/me")), 401, noCredential)

	tenantCode := issue(t, st, milk, "nonce", "/")
	c.t = t0
	tw := v.do(fwd{host: milk, uri: reservedPrefix + "callback?code=" + tenantCode, header: cookieHeader(loginCookie + "=nonce")})
	for _, k := range tw.Result().Cookies() {
		if k.Name == sessionCookie && k.MaxAge != int(sessionTTL.Seconds()) {
			t.Fatalf("tenant session Max-Age %d", k.MaxAge)
		}
	}
}

func TestPlatformCanonicalPaths(t *testing.T) {
	v, _, _, _ := newPlatformVerifier(t, "")
	for _, uri := range []string{"/api/static/../me", "/api/static%2F..%2Fme", "/api/static/%2e%2e/me", "/api/static//x", "/api/static/./x", `/api/static/a%5Cb`} {
		w := v.do(api(nil, uri))
		if w.Code != 401 {
			t.Errorf("%s: %d", uri, w.Code)
		}
	}
	for _, uri := range []string{"/api/static/icons/nextcloud.svg", "/api/products", "/api/products/"} {
		if w := v.do(api(nil, uri)); w.Code != 200 {
			t.Errorf("%s: %d", uri, w.Code)
		}
	}
}

func TestPlatformReservedPaths(t *testing.T) {
	v, _, _, _ := newPlatformVerifier(t, "")
	w := v.do(fwd{host: devApex, uri: reservedPrefix + "login?rd=//evil.example/"})
	loc, _ := url.Parse(w.Header().Get("Location"))
	if w.Code != 302 || loc.Query().Get("host") != devApex || loc.Query().Get("rd") != "/" {
		t.Fatalf("%d %s", w.Code, loc)
	}
}

func TestTenantHostsIgnoreBearerTokens(t *testing.T) {
	v, _, _, r := newPlatformVerifier(t, "")
	tok := r.sign("k1", cliClaims(t0))
	w := v.do(fwd{host: milk, uri: "/items", header: bearer(tok)})
	if w.Code != 401 || w.Header().Get("WWW-Authenticate") != "" || w.Header().Get("X-Freepod-User") != "" {
		t.Fatalf("%d %q", w.Code, w.Header().Get("WWW-Authenticate"))
	}
	cookie := sessionCookie + "=" + v.sessionFor(t, alice, milk)
	h := cookieHeader(cookie)
	h.Set("Authorization", "Basic YXBwOnB3")
	w = v.do(fwd{host: milk, uri: "/items", header: h})
	if w.Code != 200 || w.Header().Get("X-Freepod-User") != "3f2a" || w.Header().Get("Authorization") != "" || w.Header().Get(credentialHeader) != "" {
		t.Fatalf("%d", w.Code)
	}
}

func TestBearerRefusalsLogNoSecrets(t *testing.T) {
	var buf bytes.Buffer
	v, _, _, r := newPlatformVerifier(t, "freepod-dev")
	v.platform.bearer.log = slog.New(slog.NewTextHandler(&buf, nil))
	v.platform.bearer.keys.log = v.platform.bearer.log
	tokens := []string{
		r.sign("k1", with(cliClaims(t0), "aud", "account")),
		r.sign("secret-kid-xyz", cliClaims(t0)),
		r.sign("k1", with(cliClaims(t0), "groups", nil)),
	}
	cookie := sessionCookie + "=" + v.sessionFor(t, alice, devApex)
	for _, tok := range tokens {
		h := cookieHeader(cookie)
		h.Set("Authorization", "Bearer "+tok)
		v.do(api(h, "/api/me"))
	}
	logs := buf.String()
	if !strings.Contains(logs, "reason=audience") || !strings.Contains(logs, "azp=freepod-cli-dev") || !strings.Contains(logs, "sub=b0b") {
		t.Fatalf("refusal not logged with its reason: %s", logs)
	}
	for _, tok := range tokens {
		for _, part := range strings.Split(tok, ".") {
			if strings.Contains(logs, part) {
				t.Fatalf("log contains part of a token")
			}
		}
	}
	for _, secret := range []string{"secret-kid-xyz", strings.SplitN(cookie, "=", 2)[1]} {
		if strings.Contains(logs, secret) {
			t.Fatalf("log contains %q", secret)
		}
	}
}
