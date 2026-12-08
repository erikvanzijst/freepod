package main

import (
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"
)

// platformSessionTTL bounds how long a platform session outlives a change at
// the identity provider: every renewal re-runs Keycloak's checks and the group
// gate (platform-authentication D4).
const platformSessionTTL = 12 * time.Hour

const (
	credentialHeader = "X-Freepod-Credential"
	scopeHeader      = "X-Freepod-Scope"
	delegateHeader   = "X-Freepod-Delegate"
	// unrestricted is the scope of a session and of a realm-issued token: a
	// person signed in through the browser holds the account's full power.
	unrestricted = "*"
)

// platform is the platform's own host (the dashboard and its API), known from
// configuration and never from the database.
type platform struct {
	host   string
	group  string
	bearer *bearerVerifier
}

func (p *platform) is(host string) bool { return p != nil && p.host != "" && host == p.host }

// sessionTTL is how long a session sealed for host lasts.
func (v *verifier) sessionTTL(host string) time.Duration {
	if v.platform.is(host) {
		return platformSessionTTL
	}
	return sessionTTL
}

// servePlatform decides a request on the platform host (design D6). A bearer
// token, when present, decides alone; otherwise the session cookie does, as on
// a header app but without an access list.
func (v *verifier) servePlatform(w http.ResponseWriter, r *http.Request, host, method string, target *url.URL) {
	public := canonicalPath(target) && v.patterns.match(r.URL.Query().Get("p"), target.Path)

	if auth := r.Header.Values("Authorization"); len(auth) > 0 {
		id, verdict := v.platform.bearer.verify(auth)
		switch {
		case verdict == bearerValid:
			v.admit(w, r.Header, &id.session, "bearer", id.scope, id.delegate)
		case public:
			v.admit(w, r.Header, nil, "", "", "")
		case verdict == bearerKeysUnavailable:
			http.Error(w, "sign-in is temporarily unavailable", http.StatusServiceUnavailable)
		case verdict == bearerGroupDenied:
			bearerRefusal(w, http.StatusForbidden, `, error="insufficient_scope"`,
				"This account is not a member of "+v.platform.group+", which "+host+" requires.\n")
		default:
			bearerRefusal(w, http.StatusUnauthorized, `, error="invalid_token"`,
				"The access token is invalid or expired.\n")
		}
		return
	}

	sess, ok := v.session(r.Header, host)
	if ok {
		ended, ready := v.ended.status(sess.KeycloakSID)
		if !ready {
			http.Error(w, "sign-in is temporarily unavailable", http.StatusServiceUnavailable)
			return
		}
		ok = !ended
	}
	if ok && foreignInitiated(method, r.Header, host) {
		ok = false
	}
	switch {
	case ok:
		v.admit(w, r.Header, &sess, "session", unrestricted, "")
	case public:
		v.admit(w, r.Header, nil, "", "", "")
	case isNavigation(method, r.Header):
		v.startLogin(w, host, safeReturnPath(target.RequestURI()))
	default:
		bearerRefusal(w, http.StatusUnauthorized, "", "Sign-in required. Navigate to /.freepod/auth/login to sign in.\n")
	}
}

// admit lets the request through, with the identity, how it was established,
// its scopes and its delegate when there is one.
func (v *verifier) admit(w http.ResponseWriter, h http.Header, sess *session, credential, scope, delegate string) {
	if cookies := filterCookies(h); cookies != "" {
		w.Header().Set("Cookie", cookies)
	}
	if sess != nil {
		setIdentity(w.Header(), *sess)
		w.Header().Set(credentialHeader, credential)
		w.Header().Set(scopeHeader, scope)
		if delegate != "" {
			w.Header().Set(delegateHeader, delegate)
		}
	}
	w.WriteHeader(http.StatusOK)
}

// bearerRefusal is RFC 6750 §3's answer: a Bearer challenge, plain text, no
// redirect.
func bearerRefusal(w http.ResponseWriter, status int, errParam, body string) {
	w.Header().Set("WWW-Authenticate", `Bearer realm="freepod"`+errParam)
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	w.Write([]byte(body))
}

var encodedSeparator = regexp.MustCompile(`(?i)%(2f|5c|2e)`)

// canonicalPath reports whether a path may be matched against public patterns
// on the platform host: no dot or empty segments (one trailing slash aside),
// and nothing in its raw form that decodes to a separator or a dot.
func canonicalPath(u *url.URL) bool {
	if encodedSeparator.MatchString(u.EscapedPath()) || strings.Contains(u.Path, `\`) {
		return false
	}
	segments := strings.Split(strings.TrimPrefix(u.Path, "/"), "/")
	for i, s := range segments {
		switch {
		case s == "." || s == "..":
			return false
		case s == "" && i != len(segments)-1:
			return false
		}
	}
	return true
}
