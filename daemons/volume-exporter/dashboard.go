package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	acceptV1 = "application/vnd.ceph.api.v1.0+json"
	acceptV2 = "application/vnd.ceph.api.v2.0+json"
)

var (
	// The manager isn't the active one: a standby's redirect, or its error.
	errNotActive = errors.New("not the active manager")
	// The dashboard refused the user or password. Other managers share its users,
	// and each refusal counts toward the dashboard's lockout, so the refresh stops.
	errCredentials  = errors.New("credentials refused")
	errUnauthorized = errors.New("token refused")
)

type dashboardClient struct {
	urls     []string
	user     string
	password string
	pool     string
	timeout  time.Duration
	http     *http.Client

	// The manager that last answered, tried first. Refreshes run one at a time, so
	// neither field needs a lock.
	preferred int
	// The dashboard's JWT. Managers share its signing secret, so it is good on
	// whichever is active.
	token string
}

func newDashboardClient(cfg Config) *dashboardClient {
	return &dashboardClient{
		urls:     cfg.DashboardURLs,
		user:     cfg.User,
		password: cfg.Password,
		pool:     cfg.Pool,
		timeout:  cfg.RequestTimeout,
		http:     pinnedClient(cfg.Certificates),
	}
}

// pinnedClient trusts exactly the given certificates, compared byte for byte
// with the leaf the server presents, and never follows a redirect. The check
// runs in the handshake, before any request, so credentials only ever reach a
// server holding one of them.
func pinnedClient(certs [][]byte) *http.Client {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.Proxy = nil
	transport.TLSClientConfig = &tls.Config{
		MinVersion: tls.VersionTLS12,
		// The dashboard's self-signed certificate, reached by address: no chain or
		// name to verify. VerifyConnection does the checking instead.
		InsecureSkipVerify: true,
		VerifyConnection: func(cs tls.ConnectionState) error {
			if len(cs.PeerCertificates) == 0 {
				return errors.New("no certificate presented")
			}
			leaf := cs.PeerCertificates[0].Raw
			for _, c := range certs {
				if bytes.Equal(leaf, c) {
					return nil
				}
			}
			return errors.New("the presented certificate is not a configured one")
		},
	}
	return &http.Client{
		Transport: transport,
		// A standby's redirect names the active manager by a hostname the cluster
		// may not resolve, and a followed POST turns into a GET.
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}

// List reads the pool from the first manager that answers: the one that last
// did, then the others in order.
func (c *dashboardClient) List(ctx context.Context) (Listing, error) {
	var errs []error
	for i := range c.urls {
		idx := (c.preferred + i) % len(c.urls)
		l, err := c.listFrom(ctx, c.urls[idx])
		if err == nil {
			c.preferred = idx
			return l, nil
		}
		errs = append(errs, fmt.Errorf("%s: %w", c.urls[idx], err))
		if errors.Is(err, errCredentials) || ctx.Err() != nil {
			break
		}
	}
	return Listing{}, errors.Join(errs...)
}

func (c *dashboardClient) listFrom(ctx context.Context, base string) (Listing, error) {
	ctx, cancel := context.WithTimeout(ctx, c.timeout)
	defer cancel()
	if c.token == "" {
		if err := c.login(ctx, base); err != nil {
			return Listing{}, err
		}
	}
	l, err := c.listImages(ctx, base)
	if errors.Is(err, errUnauthorized) {
		// Expired, or the dashboard's secret changed: log in again, once.
		c.token = ""
		if err := c.login(ctx, base); err != nil {
			return Listing{}, err
		}
		l, err = c.listImages(ctx, base)
	}
	return l, err
}

func (c *dashboardClient) login(ctx context.Context, base string) error {
	body, _ := json.Marshal(map[string]string{"username": c.user, "password": c.password})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, base+"/api/auth", bytes.NewReader(body))
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Accept", acceptV1)
	resp, err := c.http.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	switch {
	case resp.StatusCode == http.StatusOK || resp.StatusCode == http.StatusCreated:
	case resp.StatusCode == http.StatusBadRequest || resp.StatusCode == http.StatusUnauthorized:
		return fmt.Errorf("login: %w (%s)", errCredentials, detail(resp))
	default:
		return fmt.Errorf("login: %w", status(resp))
	}
	var auth struct {
		Token string `json:"token"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&auth); err != nil {
		return fmt.Errorf("login: %w", err)
	}
	if auth.Token == "" {
		return errors.New("login: no token in the response")
	}
	c.token = auth.Token
	return nil
}

func (c *dashboardClient) listImages(ctx context.Context, base string) (Listing, error) {
	q := url.Values{"pool_name": {c.pool}, "offset": {"0"}, "limit": {"-1"}}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, base+"/api/block/image?"+q.Encode(), nil)
	if err != nil {
		return Listing{}, err
	}
	req.Header.Set("Authorization", "Bearer "+c.token)
	req.Header.Set("Accept", acceptV2)
	resp, err := c.http.Do(req)
	if err != nil {
		return Listing{}, err
	}
	defer resp.Body.Close()
	switch {
	case resp.StatusCode == http.StatusOK:
		return parseImages(resp.Body, c.pool)
	case resp.StatusCode == http.StatusUnauthorized:
		return Listing{}, errUnauthorized
	default:
		return Listing{}, fmt.Errorf("image list: %w", status(resp))
	}
}

// status describes a response other than the expected one. A redirect is a
// standby's, pointing at the active manager.
func status(resp *http.Response) error {
	if resp.StatusCode >= 300 && resp.StatusCode < 400 {
		return fmt.Errorf("%w: HTTP %d to %s", errNotActive, resp.StatusCode, resp.Header.Get("Location"))
	}
	return fmt.Errorf("HTTP %d: %s", resp.StatusCode, detail(resp))
}

func detail(resp *http.Response) string {
	b, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
	return strings.TrimSpace(string(b))
}
