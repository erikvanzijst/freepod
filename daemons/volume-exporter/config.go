package main

import (
	"crypto/x509"
	"encoding/pem"
	"errors"
	"fmt"
	"net/url"
	"os"
	"strings"
	"time"
)

type Config struct {
	// Every Ceph manager's dashboard. Only the active one answers the API; the
	// exporter finds it by trying each.
	DashboardURLs []string
	// A dashboard user whose role reads RBD images and nothing else.
	User     string
	Password string
	// DER of each certificate the dashboard may present. The leaf must equal one
	// of them; there is no chain or hostname check.
	Certificates [][]byte
	// The environment's RBD pool, the one its tenant StorageClass provisions into.
	Pool string

	// How often the pool is listed. This alone sets the load on the manager.
	RefreshInterval time.Duration
	// The longest one manager may take to log in and list the pool.
	RequestTimeout time.Duration

	Listen string
}

func loadConfig(getenv func(string) string) (Config, error) {
	c := Config{
		User:     getenv("CEPH_DASHBOARD_USER"),
		Password: getenv("CEPH_DASHBOARD_PASSWORD"),
		Pool:     getenv("CEPH_POOL"),
		Listen:   orDefault(getenv("LISTEN_ADDR"), ":9100"),
	}
	var errs []error
	for _, v := range []struct{ name, value string }{
		{"CEPH_DASHBOARD_URLS", getenv("CEPH_DASHBOARD_URLS")},
		{"CEPH_DASHBOARD_USER", c.User},
		{"CEPH_DASHBOARD_PASSWORD", c.Password},
		{"CEPH_DASHBOARD_CERTIFICATES", getenv("CEPH_DASHBOARD_CERTIFICATES")},
		{"CEPH_POOL", c.Pool},
	} {
		if v.value == "" {
			errs = append(errs, fmt.Errorf("%s is required", v.name))
		}
	}

	var err error
	if c.DashboardURLs, err = parseURLs(getenv("CEPH_DASHBOARD_URLS")); err != nil {
		errs = append(errs, fmt.Errorf("CEPH_DASHBOARD_URLS: %w", err))
	}
	if c.Certificates, err = parseCertificates(getenv("CEPH_DASHBOARD_CERTIFICATES")); err != nil {
		errs = append(errs, fmt.Errorf("CEPH_DASHBOARD_CERTIFICATES: %w", err))
	}
	if c.RefreshInterval, err = parseDuration(getenv("REFRESH_INTERVAL"), 5*time.Minute); err != nil {
		errs = append(errs, fmt.Errorf("REFRESH_INTERVAL: %w", err))
	} else if c.RefreshInterval <= 0 {
		errs = append(errs, errors.New("REFRESH_INTERVAL must be positive"))
	}
	if c.RequestTimeout, err = parseDuration(getenv("REQUEST_TIMEOUT"), 2*time.Minute); err != nil {
		errs = append(errs, fmt.Errorf("REQUEST_TIMEOUT: %w", err))
	} else if c.RequestTimeout <= 0 {
		errs = append(errs, errors.New("REQUEST_TIMEOUT must be positive"))
	}
	return c, errors.Join(errs...)
}

func loadConfigFromEnv() (Config, error) { return loadConfig(os.Getenv) }

// parseURLs reads a comma-separated list of https base URLs, trailing slashes
// dropped. An empty list is reported by the required check.
func parseURLs(value string) ([]string, error) {
	var urls []string
	for _, raw := range strings.Split(value, ",") {
		raw = strings.TrimSpace(raw)
		if raw == "" {
			continue
		}
		u, err := url.Parse(raw)
		if err != nil {
			return nil, err
		}
		if u.Scheme != "https" || u.Host == "" {
			return nil, fmt.Errorf("%q: want https://host:port", raw)
		}
		urls = append(urls, strings.TrimRight(raw, "/"))
	}
	return urls, nil
}

// parseCertificates reads one or more PEM certificates. Anything else in the
// value is an error, so a pasted key or a truncated block is caught at start.
func parseCertificates(value string) ([][]byte, error) {
	var certs [][]byte
	rest := []byte(value)
	for {
		var block *pem.Block
		block, rest = pem.Decode(rest)
		if block == nil {
			break
		}
		if block.Type != "CERTIFICATE" {
			return nil, fmt.Errorf("a %s block, want CERTIFICATE", block.Type)
		}
		if _, err := x509.ParseCertificate(block.Bytes); err != nil {
			return nil, err
		}
		certs = append(certs, block.Bytes)
	}
	if strings.TrimSpace(string(rest)) != "" {
		return nil, errors.New("text that is not a PEM certificate")
	}
	return certs, nil
}

func orDefault(value, fallback string) string {
	if value == "" {
		return fallback
	}
	return value
}

func parseDuration(value string, fallback time.Duration) (time.Duration, error) {
	if value == "" {
		return fallback, nil
	}
	return time.ParseDuration(value)
}
