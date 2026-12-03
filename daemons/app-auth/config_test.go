package main

import (
	"strings"
	"testing"
)

func setValidConfig(t *testing.T) {
	t.Helper()
	for k, v := range map[string]string{
		"APP_AUTH_DATABASE_URL":       "postgres://app-auth@db/caelus",
		"APP_AUTH_SESSION_KEYS":       "k1:" + testKey('a'),
		"APP_AUTH_LOGIN_URL":          "https://login.dev.freepod.eu",
		"APP_AUTH_OIDC_ISSUER":        testIssuer,
		"APP_AUTH_OIDC_CLIENT_ID":     "freepod-apps-dev",
		"APP_AUTH_OIDC_CLIENT_SECRET": "secret",
		"APP_AUTH_TENANT_DOMAIN":      "dev.freepod.app",
		"APP_AUTH_PLATFORM_URL":       "https://Dev.Freepod.eu/",
		"APP_AUTH_API_AUDIENCE":       "freepod-dev",
		"APP_AUTH_PLATFORM_GROUP":     "freepod-dev",
	} {
		t.Setenv(k, v)
	}
}

func TestLoadConfig(t *testing.T) {
	setValidConfig(t)
	c, err := loadConfig()
	if err != nil {
		t.Fatal(err)
	}
	if c.platformHost != "dev.freepod.eu" || c.platformURL != "https://Dev.Freepod.eu" || c.apiAudience != "freepod-dev" || c.platformGroup != "freepod-dev" {
		t.Fatalf("%+v", c)
	}

	t.Setenv("APP_AUTH_PLATFORM_GROUP", "")
	if c, err := loadConfig(); err != nil || c.platformGroup != "" {
		t.Fatalf("without a group: %v %q", err, c.platformGroup)
	}
}

func TestLoadConfigRequiresThePlatform(t *testing.T) {
	for _, k := range []string{"APP_AUTH_PLATFORM_URL", "APP_AUTH_API_AUDIENCE"} {
		t.Run(k, func(t *testing.T) {
			setValidConfig(t)
			t.Setenv(k, "")
			if _, err := loadConfig(); err == nil || !strings.Contains(err.Error(), k) {
				t.Fatalf("missing %s: %v", k, err)
			}
		})
	}
}

func TestLoadConfigRejectsMalformedPlatformURL(t *testing.T) {
	for _, u := range []string{"http://dev.freepod.eu", "dev.freepod.eu", "https://", "https://dev.freepod.eu:8443", "https://dev.freepod.eu/app", "https://dev.freepod.eu?x=1", "https://u@dev.freepod.eu"} {
		t.Run(u, func(t *testing.T) {
			setValidConfig(t)
			t.Setenv("APP_AUTH_PLATFORM_URL", u)
			if _, err := loadConfig(); err == nil {
				t.Fatalf("%q accepted", u)
			}
		})
	}
}
