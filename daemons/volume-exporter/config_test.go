package main

import (
	"reflect"
	"strings"
	"testing"
	"time"
)

func env(values map[string]string) func(string) string {
	return func(key string) string { return values[key] }
}

func with(overrides map[string]string) map[string]string {
	merged := map[string]string{
		"CEPH_MONITORS": "mon-a, mon-b:3300,",
		"CEPH_USER":     "freepod-dev-volume-exporter",
		"CEPH_KEY":      "k",
		"CEPH_POOL":     "freepod-dev",
	}
	for k, v := range overrides {
		merged[k] = v
	}
	return merged
}

func TestConfigDefaults(t *testing.T) {
	c, err := loadConfig(env(with(nil)))
	if err != nil {
		t.Fatal(err)
	}
	want := Config{
		Monitors: []string{"mon-a", "mon-b:3300"},
		User:     "freepod-dev-volume-exporter", Key: "k", Pool: "freepod-dev",
		RefreshInterval: 5 * time.Minute, RequestTimeout: 2 * time.Minute, Listen: ":9100",
	}
	if !reflect.DeepEqual(c, want) {
		t.Fatalf("got %+v, want %+v", c, want)
	}
}

func TestConfigOverrides(t *testing.T) {
	c, err := loadConfig(env(with(map[string]string{"REFRESH_INTERVAL": "30s", "REQUEST_TIMEOUT": "10s", "LISTEN_ADDR": ":1"})))
	if err != nil || c.RefreshInterval != 30*time.Second || c.RequestTimeout != 10*time.Second || c.Listen != ":1" {
		t.Fatalf("%+v, %v", c, err)
	}
}

func TestConfigRequiresEverything(t *testing.T) {
	_, err := loadConfig(env(nil))
	for _, name := range []string{"CEPH_MONITORS", "CEPH_USER", "CEPH_KEY", "CEPH_POOL"} {
		if err == nil || !strings.Contains(err.Error(), name+" is required") {
			t.Errorf("%s not reported: %v", name, err)
		}
	}
}

func TestConfigRejectsBadValues(t *testing.T) {
	for name, value := range map[string]string{
		"CEPH_USER":        "client.x",
		"REFRESH_INTERVAL": "0s",
		"REQUEST_TIMEOUT":  "1s",
	} {
		if _, err := loadConfig(env(with(map[string]string{name: value}))); err == nil || !strings.Contains(err.Error(), name) {
			t.Errorf("%s=%s: %v", name, value, err)
		}
	}
	if _, err := loadConfig(env(with(map[string]string{"REFRESH_INTERVAL": "soon"}))); err == nil {
		t.Error("an unreadable duration was accepted")
	}
}
