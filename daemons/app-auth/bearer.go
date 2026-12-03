package main

import (
	"bytes"
	"context"
	"crypto/rsa"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"regexp"
	"strings"
	"sync"
	"time"

	jose "github.com/go-jose/go-jose/v4"
)

const (
	maxBearerLen   = 8 << 10
	keyRefetchWait = 30 * time.Second
	nbfLeeway      = 60 * time.Second
)

// bearerAlgs is every algorithm a platform bearer token may be signed with:
// the realm's. Anything else, `none` and HMAC above all, is refused before a
// key is looked up.
var bearerAlgs = []jose.SignatureAlgorithm{jose.RS256}

var compactJWS = regexp.MustCompile(`^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$`)

type bearerVerdict int

const (
	bearerValid bearerVerdict = iota
	bearerInvalid
	bearerGroupDenied
	bearerKeysUnavailable
)

var errKeysUnavailable = errors.New("signing keys never obtained")

// bearerVerifier checks a Keycloak access token presented on the platform
// host: signature against the realm's published keys, issuer, audience,
// lifetime, type, verified email and, when one is configured, the group.
type bearerVerifier struct {
	issuer   string
	audience string
	group    string
	now      func() time.Time
	log      *slog.Logger
	keys     *jwksCache
}

func newBearerVerifier(issuer, audience, group string, now func() time.Time, log *slog.Logger) *bearerVerifier {
	return &bearerVerifier{
		issuer: issuer, audience: audience, group: group, now: now, log: log,
		keys: &jwksCache{issuer: issuer, now: now, log: log, client: &http.Client{Timeout: 5 * time.Second}},
	}
}

// warm fetches the keys once at start, so the first token need not wait.
func (b *bearerVerifier) warm() { b.keys.refetch() }

type bearerClaims struct {
	Iss               string          `json:"iss"`
	Aud               json.RawMessage `json:"aud"`
	Exp               *float64        `json:"exp"`
	Nbf               *float64        `json:"nbf"`
	Typ               string          `json:"typ"`
	Azp               string          `json:"azp"`
	Sub               string          `json:"sub"`
	Email             string          `json:"email"`
	EmailVerified     json.RawMessage `json:"email_verified"`
	Name              string          `json:"name"`
	PreferredUsername string          `json:"preferred_username"`
	Groups            json.RawMessage `json:"groups"`
}

// verify decides one request by its Authorization header values. The returned
// session carries the token's identity when the verdict is bearerValid.
func (b *bearerVerifier) verify(values []string) (session, bearerVerdict) {
	reject := func(reason string, c *bearerClaims) (session, bearerVerdict) {
		attrs := []any{"reason", reason}
		if c != nil {
			attrs = append(attrs, "azp", c.Azp, "sub", c.Sub)
		}
		b.log.Info("bearer token refused", attrs...)
		return session{}, bearerInvalid
	}
	if len(values) != 1 {
		return reject("header-count", nil)
	}
	scheme, token, ok := strings.Cut(values[0], " ")
	if !ok || !strings.EqualFold(scheme, "Bearer") || len(token) > maxBearerLen || !compactJWS.MatchString(token) {
		return reject("malformed", nil)
	}
	if !algAllowed(token) {
		return reject("alg", nil)
	}
	jws, err := jose.ParseSigned(token, bearerAlgs)
	if err != nil || len(jws.Signatures) != 1 {
		return reject("unparsable", nil)
	}
	key, err := b.keys.key(jws.Signatures[0].Header.KeyID)
	if errors.Is(err, errKeysUnavailable) {
		b.log.Warn("bearer token undecided: realm signing keys unavailable")
		return session{}, bearerKeysUnavailable
	}
	if err != nil {
		return reject("unknown-key", nil)
	}
	payload, err := jws.Verify(key)
	if err != nil {
		return reject("signature", nil)
	}
	var c bearerClaims
	if err := json.Unmarshal(payload, &c); err != nil {
		return reject("claims", nil)
	}
	now := b.now()
	switch {
	case c.Iss != b.issuer:
		return reject("issuer", &c)
	case !audienceContains(c.Aud, b.audience):
		return reject("audience", &c)
	case c.Exp == nil || !now.Before(unixTime(*c.Exp)):
		return reject("expired", &c)
	case c.Nbf != nil && now.Add(nbfLeeway).Before(unixTime(*c.Nbf)):
		return reject("not-yet-valid", &c)
	case c.Typ != "Bearer":
		return reject("type", &c)
	case c.Sub == "" || c.Email == "" || !bytes.Equal(bytes.TrimSpace(c.EmailVerified), []byte("true")):
		return reject("identity", &c)
	}
	if b.group != "" && !memberOf(c.Groups, b.group) {
		b.log.Info("bearer token refused", "reason", "group", "azp", c.Azp, "sub", c.Sub)
		return session{}, bearerGroupDenied
	}
	name := strings.TrimSpace(c.Name)
	if name == "" {
		name = c.PreferredUsername
	}
	return session{Sub: c.Sub, Email: c.Email, Name: name}, bearerValid
}

// algAllowed reads the JWS header's `alg` before anything else looks at the
// token.
func algAllowed(token string) bool {
	raw, err := base64.RawURLEncoding.DecodeString(token[:strings.IndexByte(token, '.')])
	if err != nil {
		return false
	}
	var h struct {
		Alg string `json:"alg"`
	}
	if json.Unmarshal(raw, &h) != nil {
		return false
	}
	for _, a := range bearerAlgs {
		if h.Alg == string(a) {
			return true
		}
	}
	return false
}

func unixTime(f float64) time.Time {
	return time.Unix(0, int64(f*float64(time.Second)))
}

// audienceContains accepts `aud` as a string or an array of strings.
func audienceContains(raw json.RawMessage, want string) bool {
	var one string
	if json.Unmarshal(raw, &one) == nil {
		return one == want
	}
	var many []string
	if json.Unmarshal(raw, &many) != nil {
		return false
	}
	for _, a := range many {
		if a == want {
			return true
		}
	}
	return false
}

// memberOf reports whether a `groups` claim is an array of strings naming
// group. Absent, not an array, or any non-string entry: not a member.
func memberOf(raw json.RawMessage, group string) bool {
	var groups []string
	if len(raw) == 0 || json.Unmarshal(raw, &groups) != nil {
		return false
	}
	for _, g := range groups {
		if g == group {
			return true
		}
	}
	return false
}

// jwksCache holds the realm's published signing keys. An unknown key ID
// fetches them again, but at most once per keyRefetchWait however many
// requests ask, so random key IDs cannot make the verifier hammer Keycloak.
type jwksCache struct {
	issuer string
	now    func() time.Time
	log    *slog.Logger
	client *http.Client

	fetchMu sync.Mutex // one fetch at a time

	mu        sync.Mutex
	keys      map[string]*rsa.PublicKey
	obtained  bool
	lastFetch time.Time
	jwksURL   string
}

func (c *jwksCache) lookup(kid string) (*rsa.PublicKey, bool, bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	k, ok := c.keys[kid]
	return k, ok, c.obtained
}

func (c *jwksCache) key(kid string) (*rsa.PublicKey, error) {
	if kid == "" {
		return nil, errors.New("token names no key")
	}
	if k, ok, _ := c.lookup(kid); ok {
		return k, nil
	}
	c.refetch()
	k, ok, obtained := c.lookup(kid)
	switch {
	case ok:
		return k, nil
	case !obtained:
		return nil, errKeysUnavailable
	}
	return nil, errors.New("unknown key")
}

// refetch fetches the keys unless a fetch started within keyRefetchWait.
// Concurrent callers wait for the fetch in progress instead of starting their
// own.
func (c *jwksCache) refetch() {
	c.fetchMu.Lock()
	defer c.fetchMu.Unlock()
	c.mu.Lock()
	if !c.lastFetch.IsZero() && c.now().Sub(c.lastFetch) < keyRefetchWait {
		c.mu.Unlock()
		return
	}
	c.lastFetch = c.now()
	jwksURL := c.jwksURL
	c.mu.Unlock()

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if jwksURL == "" {
		var meta struct {
			JWKS string `json:"jwks_uri"`
		}
		if err := c.getJSON(ctx, strings.TrimRight(c.issuer, "/")+"/.well-known/openid-configuration", &meta); err != nil || meta.JWKS == "" {
			c.log.Warn("reading the realm's discovery document", "err", err)
			return
		}
		jwksURL = meta.JWKS
	}
	var set jose.JSONWebKeySet
	if err := c.getJSON(ctx, jwksURL, &set); err != nil {
		c.log.Warn("reading the realm's signing keys", "err", err)
		return
	}
	keys := map[string]*rsa.PublicKey{}
	for _, k := range set.Keys {
		pub, ok := k.Key.(*rsa.PublicKey)
		if !ok || k.KeyID == "" || (k.Use != "" && k.Use != "sig") || (k.Algorithm != "" && k.Algorithm != string(jose.RS256)) {
			continue
		}
		keys[k.KeyID] = pub
	}
	c.mu.Lock()
	c.jwksURL, c.keys, c.obtained = jwksURL, keys, true
	c.mu.Unlock()
}

func (c *jwksCache) getJSON(ctx context.Context, url string, out any) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return err
	}
	resp, err := c.client.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("%s: status %d", url, resp.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(resp.Body, 1<<20)).Decode(out)
}
