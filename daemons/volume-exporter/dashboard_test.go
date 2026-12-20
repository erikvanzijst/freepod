package main

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"testing"
	"time"
)

const (
	testUser     = "freepod-dev-volume-exporter"
	testPassword = "secret"
	testPool     = "freepod-dev"
)

// fakeManager is one Ceph manager's dashboard: active, a standby that redirects
// to `redirectTo`, or broken (HTTP 500 to everything).
type fakeManager struct {
	t          *testing.T
	srv        *httptest.Server
	role       string
	redirectTo string
	// The token the active manager accepts; a login issues it.
	validToken string

	mu       sync.Mutex
	requests int
	logins   int
	lists    int
	// Requests that carried the password or a token.
	credentialed int
}

func (m *fakeManager) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.requests++
	if r.Header.Get("Authorization") != "" || r.ContentLength > 0 {
		m.credentialed++
	}
	switch m.role {
	case "standby":
		http.Redirect(w, r, m.redirectTo+r.URL.Path, http.StatusSeeOther)
		return
	case "broken":
		http.Error(w, `{"status": "500 Internal Server Error"}`, http.StatusInternalServerError)
		return
	}
	switch {
	case r.Method == http.MethodPost && r.URL.Path == "/api/auth":
		m.logins++
		var creds struct{ Username, Password string }
		_ = json.NewDecoder(r.Body).Decode(&creds)
		if r.Header.Get("Accept") != acceptV1 || creds.Username != testUser || creds.Password != testPassword {
			w.WriteHeader(http.StatusBadRequest)
			fmt.Fprint(w, `{"detail": "Invalid credentials", "code": "invalid_credentials", "component": "auth"}`)
			return
		}
		auth, err := os.ReadFile("testdata/v20.2.5-auth.json")
		if err != nil {
			m.t.Error(err)
		}
		var resp map[string]any
		_ = json.Unmarshal(auth, &resp)
		resp["token"] = m.validToken
		w.Header().Set("Content-Type", acceptV1)
		w.WriteHeader(http.StatusCreated)
		_ = json.NewEncoder(w).Encode(resp)
	case r.Method == http.MethodGet && r.URL.Path == "/api/block/image":
		m.lists++
		q := r.URL.Query()
		if r.Header.Get("Authorization") != "Bearer "+m.validToken {
			w.WriteHeader(http.StatusUnauthorized)
			fmt.Fprint(w, `{"status": "401 Unauthorized", "detail": "You are not authorized to access that resource"}`)
			return
		}
		if r.Header.Get("Accept") != acceptV2 || q.Get("pool_name") != testPool || q.Get("limit") != "-1" || q.Get("offset") != "0" {
			m.t.Errorf("unexpected list request: %s %v", r.URL, r.Header)
		}
		list, err := os.ReadFile("testdata/v20.2.5-block-image-list.json")
		if err != nil {
			m.t.Error(err)
		}
		w.Header().Set("Content-Type", acceptV2)
		_, _ = w.Write(list)
	default:
		http.NotFound(w, r)
	}
}

func (m *fakeManager) counts() (requests, logins, lists, credentialed int) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.requests, m.logins, m.lists, m.credentialed
}

// newManager starts a manager on httptest's own certificate, or on `cert`.
func newManager(t *testing.T, role string, cert *tls.Certificate) *fakeManager {
	t.Helper()
	m := &fakeManager{t: t, role: role, validToken: "token-1"}
	m.srv = httptest.NewUnstartedServer(m)
	if cert != nil {
		m.srv.TLS = &tls.Config{Certificates: []tls.Certificate{*cert}}
	}
	m.srv.StartTLS()
	t.Cleanup(m.srv.Close)
	return m
}

func newClient(t *testing.T, pinned [][]byte, managers ...*fakeManager) *dashboardClient {
	t.Helper()
	var urls []string
	for _, m := range managers {
		urls = append(urls, m.srv.URL)
	}
	return &dashboardClient{
		urls: urls, user: testUser, password: testPassword, pool: testPool,
		timeout: 5 * time.Second, http: pinnedClient(pinned),
	}
}

// pinOf is the certificate every httptest server presents by default.
func pinOf(m *fakeManager) [][]byte { return [][]byte{m.srv.Certificate().Raw} }

func TestListsThroughTheActiveManager(t *testing.T) {
	active := newManager(t, "active", nil)
	c := newClient(t, pinOf(active), active)
	l, err := c.List(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(l.Volumes) != 3 {
		t.Fatalf("listing: %+v", l)
	}
	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	if _, logins, lists, _ := active.counts(); logins != 1 || lists != 2 {
		t.Fatalf("logins %d, lists %d: the token should be reused", logins, lists)
	}
}

func TestAStandbysRedirectIsNotFollowed(t *testing.T) {
	// The redirect points at a manager the exporter wasn't configured with.
	elsewhere := newManager(t, "active", nil)
	standby := newManager(t, "standby", nil)
	standby.redirectTo = elsewhere.srv.URL
	active := newManager(t, "active", nil)
	c := newClient(t, pinOf(active), standby, active)

	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	if requests, _, _, _ := elsewhere.counts(); requests != 0 {
		t.Fatalf("the redirect was followed: %d requests", requests)
	}
	if c.preferred != 1 {
		t.Fatalf("preferred %d, want the active manager", c.preferred)
	}

	// The next refresh goes straight to the manager that answered.
	before, _, _, _ := standby.counts()
	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	if after, _, _, _ := standby.counts(); after != before {
		t.Fatalf("the standby was asked again")
	}
}

func TestFailoverToAnotherManager(t *testing.T) {
	a := newManager(t, "active", nil)
	b := newManager(t, "standby", nil)
	b.redirectTo = a.srv.URL
	c := newClient(t, pinOf(a), a, b)
	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}

	// a fails; b takes over. Same users, same token secret.
	a.mu.Lock()
	a.role = "broken"
	a.mu.Unlock()
	b.mu.Lock()
	b.role = "active"
	b.mu.Unlock()
	if _, err := c.List(context.Background()); err != nil {
		t.Fatalf("no failover: %v", err)
	}
	if c.preferred != 1 {
		t.Fatalf("preferred %d after failover", c.preferred)
	}
}

func TestAManagerThatIsDown(t *testing.T) {
	down := newManager(t, "active", nil)
	down.srv.Close()
	active := newManager(t, "active", nil)
	c := newClient(t, pinOf(active), down, active)
	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}
}

func TestAnUnexpectedCertificateGetsNoCredentials(t *testing.T) {
	other := newCert(t)
	impostor := newManager(t, "active", &other)
	active := newManager(t, "active", nil)

	c := newClient(t, pinOf(active), impostor)
	_, err := c.List(context.Background())
	if err == nil {
		t.Fatal("listed through an unpinned certificate")
	}
	if requests, _, _, _ := impostor.counts(); requests != 0 {
		t.Fatalf("%d requests reached the impostor", requests)
	}

	// With the impostor first, the refresh still succeeds on the real one.
	c = newClient(t, pinOf(active), impostor, active)
	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	if requests, _, _, _ := impostor.counts(); requests != 0 {
		t.Fatalf("%d requests reached the impostor", requests)
	}
}

func TestAnExpiredTokenLogsInAgainOnce(t *testing.T) {
	active := newManager(t, "active", nil)
	c := newClient(t, pinOf(active), active)
	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	active.mu.Lock()
	active.validToken = "token-2"
	active.mu.Unlock()
	if _, err := c.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	if _, logins, lists, _ := active.counts(); logins != 2 || lists != 3 {
		t.Fatalf("logins %d, lists %d; want one re-login and one retry", logins, lists)
	}
	if c.token != "token-2" {
		t.Fatalf("token %q", c.token)
	}
}

func TestRefusedCredentialsStopTheRefresh(t *testing.T) {
	a := newManager(t, "active", nil)
	b := newManager(t, "active", nil)
	c := newClient(t, pinOf(a), a, b)
	c.password = "wrong"
	_, err := c.List(context.Background())
	if !errors.Is(err, errCredentials) {
		t.Fatalf("err %v", err)
	}
	// Each refusal counts toward the dashboard's lockout: don't spend one per manager.
	if requests, _, _, _ := b.counts(); requests != 0 {
		t.Fatalf("the second manager was asked too")
	}
}

func TestEveryManagerFailing(t *testing.T) {
	broken := newManager(t, "broken", nil)
	standby := newManager(t, "standby", nil)
	standby.redirectTo = "https://mgr-c.invalid:8443"
	down := newManager(t, "active", nil)
	down.srv.Close()
	c := newClient(t, pinOf(broken), broken, standby, down)
	_, err := c.List(context.Background())
	if err == nil {
		t.Fatal("no error")
	}
	for _, m := range []*fakeManager{broken, standby, down} {
		if !strings.Contains(err.Error(), m.srv.URL) {
			t.Errorf("the error doesn't name %s: %v", m.srv.URL, err)
		}
	}
	if !errors.Is(err, errNotActive) {
		t.Errorf("the standby's redirect isn't reported as such: %v", err)
	}
}
