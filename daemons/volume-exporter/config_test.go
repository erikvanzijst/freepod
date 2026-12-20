package main

import (
	"bytes"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"math/big"
	"strings"
	"testing"
	"time"
)

func env(values map[string]string) func(string) string {
	return func(key string) string { return values[key] }
}

// newCert is a throwaway self-signed certificate, with its key.
func newCert(t *testing.T) tls.Certificate {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	tmpl := &x509.Certificate{
		SerialNumber: big.NewInt(1),
		Subject:      pkix.Name{CommonName: "ceph-dashboard"},
		NotBefore:    time.Now().Add(-time.Hour),
		NotAfter:     time.Now().Add(time.Hour),
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: key}
}

// selfSigned is a throwaway certificate in PEM and DER.
func selfSigned(t *testing.T) (string, []byte) {
	t.Helper()
	der := newCert(t).Certificate[0]
	return string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der})), der
}

func required(t *testing.T) map[string]string {
	t.Helper()
	cert, _ := selfSigned(t)
	return map[string]string{
		"CEPH_DASHBOARD_URLS":         "https://mgr-a:8443, https://mgr-b:8443/",
		"CEPH_DASHBOARD_USER":         "freepod-dev-volume-exporter",
		"CEPH_DASHBOARD_PASSWORD":     "p",
		"CEPH_DASHBOARD_CERTIFICATES": cert,
		"CEPH_POOL":                   "freepod-dev",
	}
}

func with(base, overrides map[string]string) map[string]string {
	merged := map[string]string{}
	for k, v := range base {
		merged[k] = v
	}
	for k, v := range overrides {
		merged[k] = v
	}
	return merged
}

func TestConfigDefaults(t *testing.T) {
	c, err := loadConfig(env(required(t)))
	if err != nil {
		t.Fatal(err)
	}
	if c.RefreshInterval != 5*time.Minute || c.RequestTimeout != 2*time.Minute || c.Listen != ":9100" {
		t.Fatalf("defaults: %+v", c)
	}
	if len(c.DashboardURLs) != 2 || c.DashboardURLs[0] != "https://mgr-a:8443" || c.DashboardURLs[1] != "https://mgr-b:8443" {
		t.Fatalf("urls: %q", c.DashboardURLs)
	}
	if len(c.Certificates) != 1 || c.Pool != "freepod-dev" {
		t.Fatalf("certificates %d, pool %q", len(c.Certificates), c.Pool)
	}
}

func TestConfigOverrides(t *testing.T) {
	c, err := loadConfig(env(with(required(t), map[string]string{
		"REFRESH_INTERVAL": "90s",
		"REQUEST_TIMEOUT":  "30s",
		"LISTEN_ADDR":      ":8080",
	})))
	if err != nil {
		t.Fatal(err)
	}
	if c.RefreshInterval != 90*time.Second || c.RequestTimeout != 30*time.Second || c.Listen != ":8080" {
		t.Fatalf("overrides: %+v", c)
	}
}

func TestConfigRequiresEverything(t *testing.T) {
	_, err := loadConfig(env(nil))
	if err == nil {
		t.Fatal("no error")
	}
	for _, name := range []string{
		"CEPH_DASHBOARD_URLS", "CEPH_DASHBOARD_USER", "CEPH_DASHBOARD_PASSWORD",
		"CEPH_DASHBOARD_CERTIFICATES", "CEPH_POOL",
	} {
		if !strings.Contains(err.Error(), name+" is required") {
			t.Errorf("no complaint about %s: %v", name, err)
		}
	}
}

func TestConfigRejectsBadValues(t *testing.T) {
	cert, _ := selfSigned(t)
	for name, overrides := range map[string]map[string]string{
		"plain http":        {"CEPH_DASHBOARD_URLS": "http://mgr-a:8443"},
		"no host":           {"CEPH_DASHBOARD_URLS": "https://"},
		"a key, not a cert": {"CEPH_DASHBOARD_CERTIFICATES": "-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n"},
		"truncated pem":     {"CEPH_DASHBOARD_CERTIFICATES": cert[:len(cert)/2]},
		"garbage after":     {"CEPH_DASHBOARD_CERTIFICATES": cert + "oops"},
		"zero interval":     {"REFRESH_INTERVAL": "0s"},
		"bad interval":      {"REFRESH_INTERVAL": "often"},
		"negative timeout":  {"REQUEST_TIMEOUT": "-1s"},
	} {
		if _, err := loadConfig(env(with(required(t), overrides))); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}

func TestConfigReadsSeveralCertificates(t *testing.T) {
	a, derA := selfSigned(t)
	b, derB := selfSigned(t)
	c, err := loadConfig(env(with(required(t), map[string]string{"CEPH_DASHBOARD_CERTIFICATES": a + "\n" + b})))
	if err != nil {
		t.Fatal(err)
	}
	if len(c.Certificates) != 2 || !bytes.Equal(c.Certificates[0], derA) || !bytes.Equal(c.Certificates[1], derB) {
		t.Fatalf("certificates: %d", len(c.Certificates))
	}
}
