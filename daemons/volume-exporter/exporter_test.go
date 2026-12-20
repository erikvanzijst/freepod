package main

import (
	"bytes"
	"context"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

var t0 = time.Date(2026, 12, 19, 12, 0, 0, 0, time.UTC)

func newExporter(t *testing.T, managers ...*fakeManager) *Exporter {
	t.Helper()
	return &Exporter{
		dashboard: newClient(t, pinOf(managers[0]), managers...),
		state:     NewState(),
		log:       slog.New(slog.NewTextHandler(io.Discard, nil)),
	}
}

func scrape(t *testing.T, state *State) string {
	t.Helper()
	rec := httptest.NewRecorder()
	routes(state).ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/metrics", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("scrape: HTTP %d", rec.Code)
	}
	return rec.Body.String()
}

func mustContain(t *testing.T, body string, wants ...string) {
	t.Helper()
	for _, want := range wants {
		if !strings.Contains(body, want) {
			t.Errorf("no %q in\n%s", want, body)
		}
	}
}

const recordedVolume = `caelus_volume_bytes{pv="pvc-0b2b102b-d4a2-a86f-c951-e2f919ee3e94",claim="mysql-data",claim_namespace="app-a-x7k2q9"} 335544320`

func TestPublishesTheListing(t *testing.T) {
	e := newExporter(t, newManager(t, "active", nil))
	e.Refresh(context.Background(), t0)
	mustContain(t, scrape(t, e.state),
		recordedVolume+"\n",
		"caelus_volume_exporter_volumes 3\n",
		"caelus_volume_exporter_unmeasured_volumes 0\n",
		"caelus_volume_exporter_unclaimed_images 0\n",
		"caelus_volume_exporter_last_success_timestamp_seconds 1797681600.000\n",
		"caelus_volume_exporter_refresh_errors_total 0\n",
	)
}

func TestNothingButErrorsBeforeTheFirstListing(t *testing.T) {
	down := newManager(t, "active", nil)
	down.srv.Close()
	e := newExporter(t, down)
	e.Refresh(context.Background(), t0)
	body := scrape(t, e.state)
	for _, absent := range []string{
		"caelus_volume_bytes{",
		"caelus_volume_exporter_volumes ",
		"caelus_volume_exporter_unmeasured_volumes ",
		"caelus_volume_exporter_unclaimed_images ",
		"caelus_volume_exporter_last_success_timestamp_seconds ",
	} {
		if strings.Contains(body, absent) {
			t.Errorf("%q published before any listing:\n%s", absent, body)
		}
	}
	mustContain(t, body, "caelus_volume_exporter_refresh_errors_total 1\n")
}

func TestAnEmptyPoolPublishesZero(t *testing.T) {
	s := NewState()
	s.Succeeded(Listing{}, t0)
	body := scrape(t, s)
	mustContain(t, body, "caelus_volume_exporter_volumes 0\n")
	if strings.Contains(body, "caelus_volume_bytes{") {
		t.Errorf("sizes for an empty pool:\n%s", body)
	}
}

func TestAFailedRefreshKeepsTheLastListing(t *testing.T) {
	active := newManager(t, "active", nil)
	e := newExporter(t, active)
	e.Refresh(context.Background(), t0)

	// Twenty minutes without a manager.
	active.srv.Close()
	for i := 1; i <= 4; i++ {
		e.Refresh(context.Background(), t0.Add(time.Duration(i)*5*time.Minute))
	}
	mustContain(t, scrape(t, e.state),
		recordedVolume+"\n",
		"caelus_volume_exporter_volumes 3\n",
		"caelus_volume_exporter_last_success_timestamp_seconds 1797681600.000\n",
		"caelus_volume_exporter_refresh_errors_total 4\n",
	)
}

func TestADeletedVolumeDisappears(t *testing.T) {
	s := NewState()
	a := Volume{PV: "pvc-a", Claim: "data", ClaimNamespace: "app-a", Bytes: 10}
	b := Volume{PV: "pvc-b", Claim: "data", ClaimNamespace: "app-b", Bytes: 20}
	s.Succeeded(Listing{Volumes: []Volume{a, b}}, t0)
	s.Succeeded(Listing{Volumes: []Volume{b}}, t0.Add(5*time.Minute))
	body := scrape(t, s)
	if strings.Contains(body, `pv="pvc-a"`) {
		t.Errorf("a deleted volume is still published:\n%s", body)
	}
	mustContain(t, body, `caelus_volume_bytes{pv="pvc-b",claim="data",claim_namespace="app-b"} 20`, "caelus_volume_exporter_volumes 1\n")
}

func TestUnmeasuredAndUnclaimedAreCounted(t *testing.T) {
	s := NewState()
	s.Succeeded(Listing{Volumes: []Volume{{PV: "pvc-a", Claim: "data", ClaimNamespace: "app-a"}}, Unmeasured: 2, Unclaimed: 5}, t0)
	mustContain(t, scrape(t, s),
		`caelus_volume_bytes{pv="pvc-a",claim="data",claim_namespace="app-a"} 0`,
		"caelus_volume_exporter_volumes 3\n",
		"caelus_volume_exporter_unmeasured_volumes 2\n",
		"caelus_volume_exporter_unclaimed_images 5\n",
	)
}

func TestScrapesDoNotReachTheDashboard(t *testing.T) {
	active := newManager(t, "active", nil)
	e := newExporter(t, active)
	e.Refresh(context.Background(), t0)
	for i := 0; i < 10; i++ {
		scrape(t, e.state)
	}
	if requests, _, lists, _ := active.counts(); lists != 1 || requests != 2 {
		t.Fatalf("%d requests, %d listings for one refresh and ten scrapes", requests, lists)
	}
}

func TestLabelsAreEscaped(t *testing.T) {
	s := NewState()
	s.Succeeded(Listing{Volumes: []Volume{{PV: `pvc-"x"`, Claim: "a\\b", ClaimNamespace: "n\nl", Bytes: 1}}}, t0)
	mustContain(t, scrape(t, s), `caelus_volume_bytes{pv="pvc-\"x\"",claim="a\\b",claim_namespace="n\nl"} 1`)
}

func TestHealthz(t *testing.T) {
	rec := httptest.NewRecorder()
	routes(NewState()).ServeHTTP(rec, httptest.NewRequest(http.MethodGet, "/healthz", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("HTTP %d", rec.Code)
	}
}

func TestEachRefreshLogsOneSummaryLine(t *testing.T) {
	var out bytes.Buffer
	e := newExporter(t, newManager(t, "active", nil))
	e.log = slog.New(slog.NewTextHandler(&out, nil))
	e.Refresh(context.Background(), t0)

	lines := strings.Split(strings.TrimSpace(out.String()), "\n")
	if len(lines) != 1 {
		t.Fatalf("%d lines:\n%s", len(lines), out.String())
	}
	// The recorded listing: 0.6 GiB used of 5 + 10 + 10 GiB.
	mustContain(t, lines[0], `msg="pool listed" volumes=3 used=0.6GiB capacity=25.0GiB in_use=2.4% unmeasured=0 unclaimed=0`)
}

func TestTheSummaryOfAnEmptyPool(t *testing.T) {
	var out bytes.Buffer
	slog.New(slog.NewTextHandler(&out, nil)).Info("pool listed", summary(Listing{})...)
	mustContain(t, out.String(), "volumes=0 used=0.0GiB capacity=0.0GiB in_use=0.0%")
}
