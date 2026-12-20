package main

import (
	"fmt"
	"net/http"
	"strings"
)

// metricsHandler publishes the state in Prometheus's text format (design D4).
// It only reads the state: scrapes never reach the dashboard. Zeros are
// published; the usage source drops them.
func metricsHandler(state *State) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		snap := state.Snapshot()
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		var b strings.Builder

		gauge := func(name, help string, value any) {
			fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s gauge\n%s %v\n", name, help, name, name, value)
		}

		b.WriteString("# HELP caelus_volume_bytes A volume's allocated bytes, as of the last successful listing.\n")
		b.WriteString("# TYPE caelus_volume_bytes gauge\n")
		for _, v := range snap.Listing.Volumes {
			fmt.Fprintf(&b, "caelus_volume_bytes{pv=\"%s\",claim=\"%s\",claim_namespace=\"%s\"} %d\n",
				escapeLabel(v.PV), escapeLabel(v.Claim), escapeLabel(v.ClaimNamespace), v.Bytes)
		}

		if snap.Listed {
			gauge("caelus_volume_exporter_volumes",
				"Claimed volumes in the pool, measured or not; published once a listing has succeeded since start.",
				snap.Listing.Claimed())
			gauge("caelus_volume_exporter_unmeasured_volumes",
				"Claimed volumes whose allocated bytes the dashboard can't compute (no fast-diff).",
				snap.Listing.Unmeasured)
			gauge("caelus_volume_exporter_unclaimed_images",
				"Images in the pool without claim metadata, which are not published.",
				snap.Listing.Unclaimed)
			gauge("caelus_volume_exporter_last_success_timestamp_seconds",
				"When the pool was last listed successfully.",
				fmt.Sprintf("%.3f", float64(snap.LastSuccess.UnixMilli())/1000))
		}

		b.WriteString("# HELP caelus_volume_exporter_refresh_errors_total Refreshes in which no manager listed the pool.\n")
		b.WriteString("# TYPE caelus_volume_exporter_refresh_errors_total counter\n")
		fmt.Fprintf(&b, "caelus_volume_exporter_refresh_errors_total %d\n", snap.Errors)

		_, _ = w.Write([]byte(b.String()))
	})
}

var labelEscaper = strings.NewReplacer(`\`, `\\`, `"`, `\"`, "\n", `\n`)

func escapeLabel(value string) string { return labelEscaper.Replace(value) }
