package main

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"sync"
	"time"

	"github.com/coreos/go-oidc/v3/oidc"
	"golang.org/x/oauth2"
)

const (
	flowTTL    = 10 * time.Minute
	consentTTL = 10 * time.Minute
	logoutTTL  = 10 * time.Minute
)

// flow is the broker's state for one sign-in while the browser is away at
// Keycloak. It is sealed into a cookie on the login host named after the OIDC
// state, so two tabs signing in at once do not overwrite each other.
type flow struct {
	Host      string `json:"host"`
	RD        string `json:"rd"`
	NonceHash string `json:"n"` // digest of the app host's login cookie
	State     string `json:"state"`
	OIDCNonce string `json:"nonce"`
	Verifier  string `json:"pkce"`
	// OIDC marks a sign-in for an app's OIDC client rather than for its
	// verifier; /callback finishes the two differently.
	OIDC *oidcRequest `json:"oidc,omitempty"`
}

// pendingConsent carries an authenticated identity across the consent page.
// CSRF is the token the form must echo back; the cookie is SameSite=Lax, so a
// cross-site POST does not carry it in the first place.
type pendingConsent struct {
	Host         string       `json:"host"`
	RD           string       `json:"rd"`
	NonceHash    string       `json:"n"`
	DeploymentID string       `json:"d"`
	Sub          string       `json:"sub"`
	Email        string       `json:"email"`
	Name         string       `json:"name"`
	Handle       string       `json:"h,omitempty"`
	CSRF         string       `json:"csrf"`
	OIDC         *oidcRequest `json:"oidc,omitempty"`
	AuthTime     int64        `json:"at,omitempty"`
	KeycloakSID  string       `json:"ksid,omitempty"`
}

// logoutState is where to send the browser once Keycloak has ended its session.
// It travels sealed in the end-session request's `state`, which Keycloak hands
// back verbatim, so no cookie is needed and nothing else can mint one.
type logoutState struct {
	Host string `json:"host"`
	RD   string `json:"rd"`
	// URI and State are an OIDC client's validated post-logout redirect.
	URI   string `json:"uri,omitempty"`
	State string `json:"state,omitempty"`
}

type identity struct {
	Sub   string
	Email string
	Name  string
	// Handle is the platform account's handle, disclosed as
	// preferred_username and the X-Freepod-Username header.
	Handle   string
	AuthTime time.Time
	// KeycloakSID is the Keycloak session the user signed in with, which
	// every app session issued from this sign-in names (app-sign-out).
	KeycloakSID string
	// Groups is the ID token's `groups` claim as sent, read only for the
	// platform host's group gate and never passed on.
	Groups json.RawMessage
}

// authParams are what a sign-in passes on to Keycloak: an OIDC client's
// prompt and max_age, and for every sign-in, the app it is for.
type authParams struct {
	prompt string
	maxAge string
	brand  appBrand
}

// authenticator is the Keycloak leg. Tests substitute a stub provider through
// the same interface the real one satisfies.
type authenticator interface {
	authURL(state, nonce, verifier string, p authParams) (string, error)
	exchange(ctx context.Context, code, verifier, nonce string) (identity, error)
	endSessionURL(state, postLogoutRedirect string, brand appBrand) (string, error)
	// verifyLogout checks a back-channel logout token and returns the
	// session it ends.
	verifyLogout(ctx context.Context, raw string, now time.Time) (string, error)
}

var (
	errEmailUnverified = errors.New("email not verified")
	// errNoSession is an ID token without `sid`: nothing could ever sign the
	// resulting app sessions out, so the sign-in fails closed.
	errNoSession = errors.New("id_token names no session")
)

type broker struct {
	chrome   chrome
	loginURL string
	keys     *keyring
	store    store
	auth     authenticator
	now      func() time.Time
	log      *slog.Logger
	// tenantDomain is the only domain whose `preview-` names are previews; the
	// platform reserves that prefix there and nowhere else.
	tenantDomain string
	// platformURL is where product icons are served from (/api/static/);
	// empty leaves icons off the sign-in page.
	platformURL string
	// platformHost is the platform's own host, served without a deployment
	// record; platformGroup, when set, is the group its users must be in.
	platformHost  string
	platformGroup string
	// oidc is the OpenID Provider; nil leaves its routes out.
	oidc *provider
	// logoutClient sends apps their logout tokens; signOuts tracks the
	// deliveries in flight.
	logoutClient *http.Client
	signOuts     sync.WaitGroup
}

func (b *broker) routes() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /start", b.start)
	mux.HandleFunc("GET /callback", b.callback)
	mux.HandleFunc("POST /consent", b.consent)
	mux.HandleFunc("GET /logout", b.logout)
	mux.HandleFunc("GET /signed-out", b.signedOut)
	mux.HandleFunc("POST /backchannel-logout", b.backchannelLogout)
	mux.Handle("GET /assets/", assetHandler())
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) { w.Write([]byte("ok\n")) })
	mux.HandleFunc("GET /robots.txt", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.Write([]byte("User-agent: *\nDisallow: /\n"))
	})
	if b.oidc != nil {
		b.providerRoutes(mux)
	}
	return mux
}

var nonceHashPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{43}$`)

func (b *broker) start(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	host := normalizeHost(q.Get("host"))
	nonceHash := q.Get("n")
	if host == "" || !nonceHashPattern.MatchString(nonceHash) {
		b.errorPage(w, http.StatusBadRequest, "This sign-in link is incomplete", "Part of the link is missing. Go back to the app and sign in again.")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	app, ok := b.eligible(ctx, w, host)
	if !ok {
		return
	}

	f := flow{
		Host:      host,
		RD:        safeReturnPath(q.Get("rd")),
		NonceHash: nonceHash,
		State:     randomToken(),
		OIDCNonce: randomToken(),
		Verifier:  oauth2.GenerateVerifier(),
	}
	sealed, err := b.keys.seal("flow", f, flowTTL, b.now())
	if err != nil {
		b.internal(w, "sealing flow", err)
		return
	}
	target, err := b.auth.authURL(f.State, f.OIDCNonce, f.Verifier, authParams{brand: b.appBrand(ctx, app, host)})
	if err != nil {
		b.log.Error("identity provider unavailable", "err", err)
		b.errorPage(w, http.StatusServiceUnavailable, "Sign-in is temporarily unavailable", "Something on our side isn't answering. Please try again in a moment.")
		return
	}
	setCookie(w, flowCookie+f.State[:16], sealed, int(flowTTL.Seconds()))
	redirect(w, target)
}

func (b *broker) callback(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	state := q.Get("state")
	if len(state) < 16 {
		b.errorPage(w, http.StatusBadRequest, "This sign-in link is incomplete", "Part of the link is missing. Go back to the app and sign in again.")
		return
	}
	cookieName := flowCookie + state[:16]
	var f flow
	var opened bool
	for _, raw := range cookieValues(r.Header, cookieName) {
		if b.keys.open("flow", raw, &f, b.now()) == nil {
			opened = true
			break
		}
	}
	clearCookie(w, cookieName)
	if !opened || subtle.ConstantTimeCompare([]byte(f.State), []byte(state)) != 1 {
		b.errorPage(w, http.StatusBadRequest, "This sign-in expired", "It took too long, or it was started in another browser. Go back to the app and try again.")
		return
	}
	if f.OIDC != nil {
		b.oidcCallback(w, r, f)
		return
	}
	if errCode := q.Get("error"); errCode != "" {
		b.log.Info("identity provider returned an error", "error", errCode)
		renderPage(w, http.StatusBadRequest, page{chrome: b.chrome, Kind: "info", Title: "Sign-in canceled", Message: "Nothing was shared. You can close this page, or go back to the app to try again."})
		return
	}

	ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
	defer cancel()
	id, ok := b.exchange(ctx, w, q.Get("code"), f)
	if !ok {
		return
	}

	app, ok := b.eligible(ctx, w, f.Host)
	if !ok {
		return
	}
	if app.Platform {
		b.platformCallback(ctx, w, app, f, id)
		return
	}
	if !b.admits(ctx, w, app, f.Host, id) || !b.withHandle(ctx, w, &id) {
		return
	}
	consented, err := b.consented(ctx, app.ID, id.Sub, claimsFor(id))
	if err != nil {
		b.internal(w, "reading consent", err)
		return
	}
	if consented {
		b.issueCode(ctx, w, app, f.Host, f.RD, f.NonceHash, id)
		return
	}

	pc := pendingConsent{
		Host: f.Host, RD: f.RD, NonceHash: f.NonceHash, DeploymentID: app.ID,
		Sub: id.Sub, Email: id.Email, Name: id.Name, Handle: id.Handle, CSRF: randomToken(), KeycloakSID: id.KeycloakSID,
	}
	sealed, err := b.keys.seal("consent", pc, consentTTL, b.now())
	if err != nil {
		b.internal(w, "sealing consent", err)
		return
	}
	setCookie(w, consentCookie, sealed, int(consentTTL.Seconds()))
	renderConsent(w, b.consentView(ctx, pc))
}

// consentView is the consent page for pc, naming the app as its owner does.
func (b *broker) consentView(ctx context.Context, pc pendingConsent) consentView {
	brand := b.brand(ctx, pc.DeploymentID, pc.Host)
	return consentView{chrome: b.chrome, Host: pc.Host, AppName: brand.Name, AppIcon: brand.Icon,
		Email: pc.Email, Name: pc.Name, Handle: pc.Handle, CSRF: pc.CSRF}
}

func (b *broker) consent(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 4096)
	if err := r.ParseForm(); err != nil {
		b.errorPage(w, http.StatusBadRequest, "Something went wrong", "The form could not be read. Go back to the app and sign in again.")
		return
	}
	var pc pendingConsent
	var opened bool
	for _, raw := range cookieValues(r.Header, consentCookie) {
		if b.keys.open("consent", raw, &pc, b.now()) == nil {
			opened = true
			break
		}
	}
	clearCookie(w, consentCookie)
	// A consent page from before sign-ins named their Keycloak session has
	// none, and is as good as expired.
	if !opened || subtle.ConstantTimeCompare([]byte(pc.CSRF), []byte(r.PostForm.Get("csrf"))) != 1 || pc.KeycloakSID == "" {
		b.errorPage(w, http.StatusBadRequest, "This page expired", "Nothing was shared. Go back to the app and sign in again.")
		return
	}
	if pc.OIDC != nil {
		b.oidcConsent(w, r, pc)
		return
	}
	if r.PostForm.Get("decision") != "allow" {
		renderPage(w, http.StatusOK, page{chrome: b.chrome, Kind: "done", Title: "Nothing was shared",
			Message: pc.Host + " did not receive your name or email address. You can close this page."})
		return
	}

	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	app, ok := b.eligible(ctx, w, pc.Host)
	if !ok {
		return
	}
	if app.Platform {
		b.errorPage(w, http.StatusBadRequest, "This page expired", "Nothing was shared. Go back to the app and sign in again.")
		return
	}
	// The app at this hostname may have been replaced while the page was open;
	// consent given to one deployment is never recorded against another.
	if app.ID != pc.DeploymentID {
		b.errorPage(w, http.StatusConflict, "This app changed", "It was replaced while you were deciding, and nothing was shared. Go back to it and sign in again.")
		return
	}
	id := identity{Sub: pc.Sub, Email: pc.Email, Name: pc.Name, Handle: pc.Handle, KeycloakSID: pc.KeycloakSID}
	if !b.admits(ctx, w, app, pc.Host, id) {
		return
	}
	if err := b.store.recordConsent(ctx, pc.Sub, app.ID, claimsFor(id)); err != nil {
		b.internal(w, "recording consent", err)
		return
	}
	b.issueCode(ctx, w, app, pc.Host, pc.RD, pc.NonceHash, id)
}

// exchange redeems Keycloak's code and, when that fails, answers the browser.
func (b *broker) exchange(ctx context.Context, w http.ResponseWriter, code string, f flow) (identity, bool) {
	id, err := b.auth.exchange(ctx, code, f.Verifier, f.OIDCNonce)
	if errors.Is(err, errEmailUnverified) {
		renderPage(w, http.StatusForbidden, page{chrome: b.chrome, Kind: "info", Title: "Verify your email first", Message: "Apps can only receive a verified email address. Open the verification email Freepod sent you, then sign in again."})
		return identity{}, false
	}
	if errors.Is(err, errNoSession) {
		b.log.Error("identity provider sent an ID token without sid")
		b.errorPage(w, http.StatusServiceUnavailable, "Sign-in is temporarily unavailable", "Something on our side isn't working as it should. Please try again later.")
		return identity{}, false
	}
	if err != nil {
		b.log.Warn("code exchange failed", "err", err)
		b.errorPage(w, http.StatusBadRequest, "Sign-in couldn't be completed", "Go back to the app and try again.")
		return identity{}, false
	}
	return id, true
}

// logout ends the user's Keycloak session on the way back to an app that has
// already dropped its own. Keycloak asks the user to confirm, because the
// broker keeps no ID token to vouch for the request with.
func (b *broker) logout(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	host := normalizeHost(q.Get("host"))
	if host == "" {
		b.errorPage(w, http.StatusBadRequest, "This sign-out link is incomplete", "Part of the link is missing. Go back to the app and sign out again.")
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()
	app, ok := b.eligible(ctx, w, host)
	if !ok {
		return
	}
	state, err := b.keys.seal("logout", logoutState{Host: host, RD: safeReturnPath(q.Get("rd"))}, logoutTTL, b.now())
	if err != nil {
		b.internal(w, "sealing logout state", err)
		return
	}
	target, err := b.auth.endSessionURL(state, b.loginURL+"/signed-out", b.appBrand(ctx, app, host))
	if err != nil {
		b.log.Error("identity provider unavailable", "err", err)
		b.errorPage(w, http.StatusServiceUnavailable, "Sign-out is temporarily unavailable", "Something on our side isn't answering. Please try again in a moment.")
		return
	}
	redirect(w, target)
}

// signedOut is Keycloak's post-logout landing. Without a state only the broker
// could have sealed, there is no host it is safe to send the browser to.
func (b *broker) signedOut(w http.ResponseWriter, r *http.Request) {
	var s logoutState
	if b.keys.open("logout", r.URL.Query().Get("state"), &s, b.now()) == nil {
		switch {
		case s.URI != "" && s.State != "":
			redirect(w, withQuery(s.URI, url.Values{"state": {s.State}}))
			return
		case s.URI != "":
			redirect(w, s.URI)
			return
		case s.Host != "":
			redirect(w, "https://"+s.Host+safeReturnPath(s.RD))
			return
		}
	}
	renderPage(w, http.StatusOK, page{chrome: b.chrome, Kind: "done", Title: "You're signed out of Freepod",
		Message: "You can close this page, or go back to the app to sign in again."})
}

// eligible checks the host against the platform's records and, when it is not
// an auth-enabled deployment, answers the browser itself -- never with a
// redirect, so the broker cannot be used to bounce anyone anywhere.
func (b *broker) eligible(ctx context.Context, w http.ResponseWriter, host string) (headerApp, bool) {
	if b.platformHost != "" && host == b.platformHost {
		return headerApp{Platform: true}, true
	}
	app, ok, err := resolveHeaderApp(ctx, b.store, host, b.tenantDomain)
	if err != nil {
		b.internal(w, "checking eligibility", err)
		return headerApp{}, false
	}
	if !ok {
		b.errorPage(w, http.StatusNotFound, "Sign-in isn't available here", host+" does not offer Sign in with Freepod.")
		return headerApp{}, false
	}
	return app, true
}

// platformCallback finishes a sign-in to the platform host: the group gate
// where one is configured, then a code. The platform is the first party, so
// there is no consent page and no access list.
func (b *broker) platformCallback(ctx context.Context, w http.ResponseWriter, app headerApp, f flow, id identity) {
	if b.platformGroup != "" && !memberOf(id.Groups, b.platformGroup) {
		b.log.Info("platform sign-in refused", "reason", "group", "sub", id.Sub)
		renderPage(w, http.StatusForbidden, page{chrome: b.chrome, Title: f.Host + " is for the Freepod team",
			Message:  "You're signed in as " + id.Email + ", which is not a member of " + b.platformGroup + ". Sign out to use another account.",
			Link:     b.loginURL + "/logout?" + url.Values{"host": {f.Host}, "rd": {"/"}}.Encode(),
			LinkText: "Sign out"})
		return
	}
	if !b.withHandle(ctx, w, &id) {
		return
	}
	b.issueCode(ctx, w, app, f.Host, f.RD, f.NonceHash, id)
}

// appBrand is what Keycloak shows for a sign-in: nothing for the platform,
// whose own pages are Keycloak's default.
func (b *broker) appBrand(ctx context.Context, app headerApp, host string) appBrand {
	if app.Platform {
		return appBrand{}
	}
	return b.brand(ctx, app.ID, host)
}

// resolveHeaderApp finds the header app at host. A preview hostname with no
// deployment of its own is the deployment it previews (see previewBase), so
// the two share that deployment's consent and access list.
func resolveHeaderApp(ctx context.Context, st store, host, tenantDomain string) (headerApp, bool, error) {
	app, ok, err := st.eligible(ctx, host)
	if err == nil && !ok {
		if base, isPreview := previewBase(host, tenantDomain); isPreview {
			app, ok, err = st.eligible(ctx, base)
		}
	}
	return app, ok, err
}

// admits applies a listed app's access list to someone who just authenticated
// for host, and shows the no-access page when it refuses them.
func (b *broker) admits(ctx context.Context, w http.ResponseWriter, app headerApp, host string, id identity) bool {
	if !app.Listed {
		return true
	}
	ok, err := admitted(ctx, b.store, app.ID, id, false)
	if err != nil {
		b.internal(w, "reading the access list", err)
		return false
	}
	if !ok {
		b.refuseHeader(w, host, id.Email)
	}
	return ok
}

// noAccess is the verifier's no-access page, on the login host. It names the
// app by its host: the app's name reaches only the verifier (D10). Signing out
// ends the identity provider's session, which would otherwise sign the same
// account straight back in.
func (b *broker) noAccess(w http.ResponseWriter, host, email, signOut string) {
	renderNoAccess(w, noAccessView{App: host, URL: "https://" + host, Email: email, SignOut: signOut})
}

// refuseHeader signs out through /logout, which returns to the app's sign-in.
func (b *broker) refuseHeader(w http.ResponseWriter, host, email string) {
	b.noAccess(w, host, email, b.loginURL+"/logout?"+url.Values{"host": {host}, "rd": {"/"}}.Encode())
}

// withHandle reads the handle of the account bound to id's subject into id.
func (b *broker) withHandle(ctx context.Context, w http.ResponseWriter, id *identity) bool {
	handle, err := b.store.handle(ctx, id.Sub)
	if err != nil {
		b.internal(w, "reading the handle", err)
		return false
	}
	id.Handle = handle
	return true
}

// issueCode binds the entry that admitted id, if it is not yet bound, then
// hands the app host its code.
func (b *broker) issueCode(ctx context.Context, w http.ResponseWriter, app headerApp, host, rd, nonceHash string, id identity) {
	nonceDigest, err := decodeNonceHash(nonceHash)
	if err != nil {
		b.errorPage(w, http.StatusBadRequest, "This sign-in link is incomplete", "Part of the link is missing. Go back to the app and sign in again.")
		return
	}
	if app.Listed {
		ok, err := admitted(ctx, b.store, app.ID, id, true)
		if err != nil {
			b.internal(w, "binding the access list", err)
			return
		}
		if !ok {
			b.refuseHeader(w, host, id.Email)
			return
		}
	}
	code := randomToken()
	if err := b.store.insertCode(ctx, sha256Bytes(code), codeRecord{
		Host: host, Subject: id.Sub, Email: id.Email, Name: id.Name, Handle: id.Handle, ReturnPath: rd, NonceHash: nonceDigest,
		KeycloakSID: id.KeycloakSID,
	}); err != nil {
		b.internal(w, "storing code", err)
		return
	}
	redirect(w, "https://"+host+reservedPrefix+"callback?"+url.Values{"code": {code}}.Encode())
}

func (b *broker) errorPage(w http.ResponseWriter, status int, title, msg string) {
	renderPage(w, status, page{chrome: b.chrome, Title: title, Message: msg})
}

func (b *broker) internal(w http.ResponseWriter, what string, err error) {
	b.log.Error(what, "err", err)
	b.errorPage(w, http.StatusServiceUnavailable, "Sign-in is temporarily unavailable", "Something on our side isn't answering. Please try again in a moment.")
}

// oidcAuth is the real authenticator: Keycloak through go-oidc. Discovery is
// lazy and retried, so the broker starts even while Keycloak is down and
// recovers without a restart.
type oidcAuth struct {
	issuer, clientID, clientSecret, redirectURL string

	mu       sync.Mutex
	provider *oidc.Provider
}

func (a *oidcAuth) config(ctx context.Context) (*oauth2.Config, *oidc.IDTokenVerifier, error) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.provider == nil {
		p, err := oidc.NewProvider(ctx, a.issuer)
		if err != nil {
			return nil, nil, err
		}
		a.provider = p
	}
	cfg := &oauth2.Config{
		ClientID:     a.clientID,
		ClientSecret: a.clientSecret,
		Endpoint:     a.provider.Endpoint(),
		RedirectURL:  a.redirectURL,
		Scopes:       []string{oidc.ScopeOpenID, "email", "profile"},
	}
	return cfg, a.provider.Verifier(&oidc.Config{ClientID: a.clientID}), nil
}

func (a *oidcAuth) authURL(state, nonce, verifier string, p authParams) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	cfg, _, err := a.config(ctx)
	if err != nil {
		return "", err
	}
	opts := []oauth2.AuthCodeOption{oidc.Nonce(nonce), oauth2.S256ChallengeOption(verifier)}
	if p.prompt != "" {
		opts = append(opts, oauth2.SetAuthURLParam("prompt", p.prompt))
	}
	if p.maxAge != "" {
		opts = append(opts, oauth2.SetAuthURLParam("max_age", p.maxAge))
	}
	if v := p.brand.sign(a.clientSecret); v != "" {
		opts = append(opts, oauth2.SetAuthURLParam(brandParam, v))
	}
	return cfg.AuthCodeURL(state, opts...), nil
}

// endSessionURL builds Keycloak's RP-initiated logout request from the
// discovered end_session_endpoint.
func (a *oidcAuth) endSessionURL(state, postLogoutRedirect string, brand appBrand) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if _, _, err := a.config(ctx); err != nil {
		return "", err
	}
	var meta struct {
		EndSession string `json:"end_session_endpoint"`
	}
	a.mu.Lock()
	err := a.provider.Claims(&meta)
	a.mu.Unlock()
	if err != nil {
		return "", err
	}
	if meta.EndSession == "" {
		return "", errors.New("provider publishes no end_session_endpoint")
	}
	u, err := url.Parse(meta.EndSession)
	if err != nil {
		return "", err
	}
	q := u.Query()
	q.Set("client_id", a.clientID)
	q.Set("post_logout_redirect_uri", postLogoutRedirect)
	q.Set("state", state)
	if v := brand.sign(a.clientSecret); v != "" {
		q.Set(brandParam, v)
	}
	u.RawQuery = q.Encode()
	return u.String(), nil
}

// exchange trades the code for tokens, verifies the ID token, and keeps only
// the three claims the consent page names, the session they came from, and the
// groups the platform's group gate reads.
// The tokens themselves go out of scope here: nothing stores them, and nothing
// sends them anywhere.
func (a *oidcAuth) exchange(ctx context.Context, code, verifier, nonce string) (identity, error) {
	cfg, idVerifier, err := a.config(ctx)
	if err != nil {
		return identity{}, err
	}
	tok, err := cfg.Exchange(ctx, code, oauth2.VerifierOption(verifier))
	if err != nil {
		return identity{}, err
	}
	rawID, _ := tok.Extra("id_token").(string)
	if rawID == "" {
		return identity{}, errors.New("no id_token in token response")
	}
	idt, err := idVerifier.Verify(ctx, rawID)
	if err != nil {
		return identity{}, err
	}
	if subtle.ConstantTimeCompare([]byte(idt.Nonce), []byte(nonce)) != 1 {
		return identity{}, errors.New("id_token nonce mismatch")
	}
	var claims struct {
		Email             string          `json:"email"`
		EmailVerified     bool            `json:"email_verified"`
		Name              string          `json:"name"`
		PreferredUsername string          `json:"preferred_username"`
		AuthTime          int64           `json:"auth_time"`
		SID               string          `json:"sid"`
		Groups            json.RawMessage `json:"groups"`
	}
	if err := idt.Claims(&claims); err != nil {
		return identity{}, err
	}
	if !claims.EmailVerified || claims.Email == "" {
		return identity{}, errEmailUnverified
	}
	if claims.SID == "" {
		return identity{}, errNoSession
	}
	name := strings.TrimSpace(claims.Name)
	if name == "" {
		name = claims.PreferredUsername
	}
	authTime := idt.IssuedAt
	if claims.AuthTime > 0 {
		authTime = time.Unix(claims.AuthTime, 0)
	}
	return identity{Sub: idt.Subject, Email: claims.Email, Name: name, AuthTime: authTime, KeycloakSID: claims.SID, Groups: claims.Groups}, nil
}

// previewPrefix marks the live preview of an app:
// `preview-<label>.<tenant domain>` is the preview of the app at
// `<label>.<tenant domain>`. Hostname validation reserves the prefix under the
// tenant domain only, so a custom domain such as `preview-acme.example` can
// belong to anyone and must never stand in for `acme.example`.
const previewPrefix = "preview-"

// previewBase returns the hostname that a preview hostname previews.
func previewBase(host, tenantDomain string) (string, bool) {
	label, rest, found := strings.Cut(strings.ToLower(host), ".")
	if !found || tenantDomain == "" || rest != strings.ToLower(tenantDomain) ||
		!strings.HasPrefix(label, previewPrefix) || label == previewPrefix {
		return "", false
	}
	return strings.TrimPrefix(label, previewPrefix) + "." + rest, true
}
