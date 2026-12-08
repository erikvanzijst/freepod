package main

import (
	"crypto"
	"crypto/rsa"
	"crypto/x509"
	"encoding/base64"
	"encoding/pem"
	"log/slog"
	"strings"
	"testing"
	"time"

	jose "github.com/go-jose/go-jose/v4"
)

// The API's token endpoint as a second issuer (deployment-credentials D7, D8).

const (
	testAPIIssuer = "https://dev.freepod.eu/api/oauth"
	testDelegate  = "deployment:7c1e2f4a-0b3d-4e5f-8a9b-0c1d2e3f4a5b"
)

func publicPEM(t *testing.T, k *rsa.PrivateKey) string {
	t.Helper()
	der, err := x509.MarshalPKIXPublicKey(&k.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	return string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der}))
}

// apiIssuer is the API's signing key, configured on a platform verifier.
type apiIssuer struct {
	t   *testing.T
	key *rsa.PrivateKey
	kid string
}

func newAPIPlatformVerifier(t *testing.T, group string) (*verifier, *realm, *apiIssuer) {
	t.Helper()
	v, _, _, r := newPlatformVerifier(t, group)
	a := &apiIssuer{t: t, key: mustRSA(t)}
	keys, err := parsePlatformTokenKeys(publicPEM(t, a.key))
	if err != nil {
		t.Fatal(err)
	}
	for kid := range keys {
		a.kid = kid
	}
	v.platform.bearer.trustingAPI(testAPIIssuer, keys)
	return v, r, a
}

// apiClaims are a studio's token, as the token endpoint issues it.
func apiClaims(now time.Time) map[string]any {
	return map[string]any{
		"iss": testAPIIssuer, "aud": "freepod-dev", "typ": "Bearer",
		"iat": now.Unix(), "exp": now.Add(5 * time.Minute).Unix(),
		"sub": "b0b", "email": "bob@example.com", "email_verified": true, "name": "Bob",
		"azp": testDelegate, "scope": "deployments:write git:write",
	}
}

func (a *apiIssuer) sign(claims map[string]any) string {
	return signWith(a.t, jose.SigningKey{Algorithm: jose.RS256, Key: a.key}, a.kid, claims)
}

func TestPlatformAPITokenIsAdmitted(t *testing.T) {
	v, _, a := newAPIPlatformVerifier(t, "")
	w := v.do(api(bearer(a.sign(apiClaims(t0))), "/api/me"))
	if w.Code != 200 {
		t.Fatalf("status %d: %s", w.Code, w.Body)
	}
	want := map[string]string{
		"X-Freepod-User": "b0b", "X-Freepod-Email": "bob@example.com", "X-Freepod-Name": "Bob",
		credentialHeader: "bearer", scopeHeader: "deployments:write git:write", delegateHeader: testDelegate,
	}
	for k, val := range want {
		if got := w.Header().Get(k); got != val {
			t.Errorf("%s = %q, want %q", k, got, val)
		}
	}
}

func TestPlatformRealmTokenHasNoDelegate(t *testing.T) {
	v, r, _ := newAPIPlatformVerifier(t, "")
	w := v.do(api(bearer(r.sign("k1", cliClaims(t0))), "/api/me"))
	if w.Code != 200 || w.Header().Get(scopeHeader) != "*" || w.Header().Get(delegateHeader) != "" {
		t.Fatalf("%d scope %q delegate %q", w.Code, w.Header().Get(scopeHeader), w.Header().Get(delegateHeader))
	}
}

func TestPlatformAPITokenRefusals(t *testing.T) {
	v, r, a := newAPIPlatformVerifier(t, "")
	cases := map[string]string{
		"API key, realm issuer":   a.sign(with(apiClaims(t0), "iss", testIssuer)),
		"realm key, API issuer":   r.sign("k1", with(cliClaims(t0), "iss", testAPIIssuer)),
		"unrestricted scope":      a.sign(with(apiClaims(t0), "scope", "*")),
		"no scope":                a.sign(with(apiClaims(t0), "scope", nil)),
		"scope not a string":      a.sign(with(apiClaims(t0), "scope", []string{"git:write"})),
		"no delegate":             a.sign(with(apiClaims(t0), "azp", nil)),
		"malformed delegate":      a.sign(with(apiClaims(t0), "azp", "deployment:*")),
		"delegate not a string":   a.sign(with(apiClaims(t0), "azp", 7)),
		"expired":                 a.sign(with(apiClaims(t0), "exp", t0.Unix())),
		"wrong audience":          a.sign(with(apiClaims(t0), "aud", "freepod-prod")),
		"ID token":                a.sign(with(apiClaims(t0), "typ", "ID")),
		"unverified email":        a.sign(with(apiClaims(t0), "email_verified", false)),
		"API kid, another key":    signWith(t, jose.SigningKey{Algorithm: jose.RS256, Key: mustRSA(t)}, a.kid, apiClaims(t0)),
		"API claims, unknown key": signWith(t, jose.SigningKey{Algorithm: jose.RS256, Key: mustRSA(t)}, "nope", apiClaims(t0)),
	}
	for name, tok := range cases {
		t.Run(name, func(t *testing.T) {
			wantChallenge(t, v.do(api(bearer(tok), "/api/me")), 401, invalidToken)
		})
	}
}

func TestPlatformAPITokenSkipsTheGroupGate(t *testing.T) {
	v, r, a := newAPIPlatformVerifier(t, "freepod-dev")
	if w := v.do(api(bearer(a.sign(apiClaims(t0))), "/api/me")); w.Code != 200 {
		t.Fatalf("API token on a gated environment: %d %s", w.Code, w.Body)
	}
	w := v.do(api(bearer(r.sign("k1", with(cliClaims(t0), "groups", nil))), "/api/me"))
	wantChallenge(t, w, 403, insufficientScope)
}

func TestPlatformAPITokenWorksWhileTheRealmIsDown(t *testing.T) {
	v, r, a := newAPIPlatformVerifier(t, "")
	r.down.Store(true)
	if w := v.do(api(bearer(a.sign(apiClaims(t0))), "/api/me")); w.Code != 200 {
		t.Fatalf("API token with the realm down: %d", w.Code)
	}
}

func TestPlatformAPITokenAdmissionIsLogged(t *testing.T) {
	var logs strings.Builder
	v, _, a := newAPIPlatformVerifier(t, "")
	v.platform.bearer.log = slog.New(slog.NewTextHandler(&logs, nil))
	if w := v.do(api(bearer(a.sign(apiClaims(t0))), "/api/me")); w.Code != 200 {
		t.Fatalf("%d", w.Code)
	}
	if !strings.Contains(logs.String(), "azp="+testDelegate) {
		t.Fatalf("log %q does not name the delegate", logs.String())
	}
}

func TestParsePlatformTokenKeys(t *testing.T) {
	k1, k2 := mustRSA(t), mustRSA(t)
	keys, err := parsePlatformTokenKeys(publicPEM(t, k1) + "\n" + publicPEM(t, k2))
	if err != nil || len(keys) != 2 {
		t.Fatalf("%v %d", err, len(keys))
	}
	thumbprint, _ := (&jose.JSONWebKey{Key: &k1.PublicKey}).Thumbprint(crypto.SHA256)
	if keys[base64.RawURLEncoding.EncodeToString(thumbprint)] == nil {
		t.Fatal("keys are not keyed by RFC 7638 thumbprint")
	}
	if keys, err := parsePlatformTokenKeys(""); err != nil || len(keys) != 0 {
		t.Fatalf("empty: %v %d", err, len(keys))
	}
	der := x509.MarshalPKCS1PrivateKey(k1)
	for name, spec := range map[string]string{
		"garbage":     "not a key",
		"trailing":    publicPEM(t, k1) + "junk",
		"private key": string(pem.EncodeToMemory(&pem.Block{Type: "RSA PRIVATE KEY", Bytes: der})),
		"bad body":    "-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n",
	} {
		if _, err := parsePlatformTokenKeys(spec); err == nil {
			t.Errorf("%s: parsed", name)
		}
	}
}

func TestLoadConfigReadsPlatformTokenKeys(t *testing.T) {
	setValidConfig(t)
	k := mustRSA(t)
	t.Setenv("APP_AUTH_PLATFORM_TOKEN_KEYS", publicPEM(t, k))
	c, err := loadConfig()
	if err != nil {
		t.Fatal(err)
	}
	if len(c.platformTokenKeys) != 1 || c.platformTokenIssuer != "https://dev.freepod.eu/api/oauth" {
		t.Fatalf("%d keys, issuer %q", len(c.platformTokenKeys), c.platformTokenIssuer)
	}
	t.Setenv("APP_AUTH_PLATFORM_TOKEN_KEYS", "not a key")
	if _, err := loadConfig(); err == nil || !strings.Contains(err.Error(), "APP_AUTH_PLATFORM_TOKEN_KEYS") {
		t.Fatalf("unparsable keys: %v", err)
	}
	t.Setenv("APP_AUTH_PLATFORM_TOKEN_KEYS", "")
	if c, err := loadConfig(); err != nil || len(c.platformTokenKeys) != 0 {
		t.Fatalf("no keys: %v %d", err, len(c.platformTokenKeys))
	}
}
