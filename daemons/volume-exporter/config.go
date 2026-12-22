package main

import (
	"errors"
	"fmt"
	"os"
	"strings"
	"time"
)

type Config struct {
	// Every monitor's address; any one that answers leads to the whole cluster.
	Monitors []string
	// A Ceph login that can read Pool and nothing else, without "client.".
	User string
	Key  string
	// The environment's RBD pool, the one its tenant StorageClass provisions into.
	Pool string

	// How often the pool is read. This alone sets the load on the storage cluster.
	RefreshInterval time.Duration
	// The longest one refresh may take.
	RequestTimeout time.Duration

	Listen string
}

// opTimeout is how long one call to the storage cluster may go unanswered.
func (c Config) opTimeout() time.Duration { return c.RequestTimeout / 4 }

func loadConfig(getenv func(string) string) (Config, error) {
	c := Config{
		Monitors: splitList(getenv("CEPH_MONITORS")),
		User:     getenv("CEPH_USER"),
		Key:      getenv("CEPH_KEY"),
		Pool:     getenv("CEPH_POOL"),
		Listen:   orDefault(getenv("LISTEN_ADDR"), ":9100"),
	}
	var errs []error
	for _, v := range []struct{ name, value string }{
		{"CEPH_MONITORS", strings.Join(c.Monitors, ",")},
		{"CEPH_USER", c.User},
		{"CEPH_KEY", c.Key},
		{"CEPH_POOL", c.Pool},
	} {
		if v.value == "" {
			errs = append(errs, fmt.Errorf("%s is required", v.name))
		}
	}
	if strings.HasPrefix(c.User, "client.") {
		errs = append(errs, errors.New(`CEPH_USER is the login's name without "client."`))
	}

	var err error
	if c.RefreshInterval, err = parseDuration(getenv("REFRESH_INTERVAL"), 5*time.Minute); err != nil {
		errs = append(errs, fmt.Errorf("REFRESH_INTERVAL: %w", err))
	} else if c.RefreshInterval <= 0 {
		errs = append(errs, errors.New("REFRESH_INTERVAL must be positive"))
	}
	if c.RequestTimeout, err = parseDuration(getenv("REQUEST_TIMEOUT"), 2*time.Minute); err != nil {
		errs = append(errs, fmt.Errorf("REQUEST_TIMEOUT: %w", err))
	} else if c.RequestTimeout < 4*time.Second {
		errs = append(errs, errors.New("REQUEST_TIMEOUT must be at least 4s"))
	}
	return c, errors.Join(errs...)
}

func loadConfigFromEnv() (Config, error) { return loadConfig(os.Getenv) }

func splitList(value string) []string {
	var items []string
	for _, item := range strings.Split(value, ",") {
		if item = strings.TrimSpace(item); item != "" {
			items = append(items, item)
		}
	}
	return items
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
