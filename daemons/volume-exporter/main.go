// volume-exporter reads one Ceph pool's RBD images at a fixed interval,
// read-only, and publishes each claimed volume's allocated
// bytes to Prometheus, whether or not anything mounts it.
//
// Spec: openspec/specs/volume-size-exporter/spec.md
package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"
)

type Exporter struct {
	list  func(context.Context) (Listing, error)
	state *State
	log   *slog.Logger
}

// Refresh lists the pool once. A failure leaves the last listing published.
func (e *Exporter) Refresh(ctx context.Context, now time.Time) {
	l, err := e.list(ctx)
	if err != nil {
		e.state.Failed()
		e.log.Warn("pool not listed", "err", err)
		return
	}
	e.state.Succeeded(l, now)
	e.log.Info("pool listed", summary(l)...)
}

// summary describes a listing in a few log attributes: one line per refresh, so a
// glance at the log shows the exporter is alive and what it sees.
func summary(l Listing) []any {
	used, capacity := l.Totals()
	inUse := 0.0
	if capacity > 0 {
		inUse = 100 * float64(used) / float64(capacity)
	}
	return []any{
		"volumes", len(l.Volumes),
		"used", gib(used),
		"capacity", gib(capacity),
		"in_use", fmt.Sprintf("%.1f%%", inUse),
		"unmeasured", l.Unmeasured,
		"unclaimed", l.Unclaimed,
	}
}

func gib(bytes int64) string { return fmt.Sprintf("%.1fGiB", float64(bytes)/(1<<30)) }

func main() {
	log := slog.New(slog.NewTextHandler(os.Stdout, nil))
	if err := run(log); err != nil {
		log.Error("volume-exporter stopped", "err", err)
		os.Exit(1)
	}
}

func run(log *slog.Logger) error {
	cfg, err := loadConfigFromEnv()
	if err != nil {
		return err
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	e := &Exporter{
		list:  func(ctx context.Context) (Listing, error) { return listPool(ctx, cfg, openCephPool) },
		state: NewState(),
		log:   log,
	}

	server := &http.Server{Addr: cfg.Listen, Handler: routes(e.state), ReadHeaderTimeout: 10 * time.Second}
	serverErr := make(chan error, 1)
	go func() { serverErr <- server.ListenAndServe() }()
	log.Info("volume-exporter started", "pool", cfg.Pool, "monitors", len(cfg.Monitors),
		"refresh", cfg.RefreshInterval, "listen", cfg.Listen)

	go func() {
		e.Refresh(ctx, time.Now())
		every(ctx, cfg.RefreshInterval, e.Refresh)
	}()

	select {
	case <-ctx.Done():
	case err := <-serverErr:
		return err
	}
	shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := server.Shutdown(shutdown); err != nil && !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}

func routes(state *State) http.Handler {
	mux := http.NewServeMux()
	mux.Handle("GET /metrics", metricsHandler(state))
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusOK) })
	return mux
}

// every runs fn on a fixed schedule until ctx ends. A slow run delays the next
// rather than overlapping it.
func every(ctx context.Context, interval time.Duration, fn func(context.Context, time.Time)) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case now := <-ticker.C:
			fn(ctx, now)
		}
	}
}
