package main

import (
	"os"
	"strings"
	"testing"
)

func TestParseRecordedListing(t *testing.T) {
	f, err := os.Open("testdata/v20.2.5-block-image-list.json")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	l, err := parseImages(f, "freepod-dev")
	if err != nil {
		t.Fatal(err)
	}
	if l.Unmeasured != 0 || l.Unclaimed != 0 || len(l.Volumes) != 3 {
		t.Fatalf("listing: %+v", l)
	}
	want := Volume{
		PV:             "pvc-0b2b102b-d4a2-a86f-c951-e2f919ee3e94",
		Claim:          "mysql-data",
		ClaimNamespace: "app-a-x7k2q9",
		Bytes:          335544320,
		Capacity:       5368709120,
	}
	if l.Volumes[0] != want {
		t.Fatalf("first volume: %+v, want %+v", l.Volumes[0], want)
	}
}

func TestParseCountsUnclaimedAndUnmeasured(t *testing.T) {
	body := `[{"pool_name": "freepod-dev", "value": [
	  {"name": "a", "pool_name": "freepod-dev", "disk_usage": 4096, "metadata": {
	    "csi.storage.k8s.io/pv/name": "pvc-a", "csi.storage.k8s.io/pvc/name": "data",
	    "csi.storage.k8s.io/pvc/namespace": "app-a"}},
	  {"name": "no-fast-diff", "pool_name": "freepod-dev", "disk_usage": null, "metadata": {
	    "csi.storage.k8s.io/pv/name": "pvc-b", "csi.storage.k8s.io/pvc/name": "data",
	    "csi.storage.k8s.io/pvc/namespace": "app-b"}},
	  {"name": "made-by-hand", "pool_name": "freepod-dev", "disk_usage": 1, "metadata": {}},
	  {"name": "half-claimed", "pool_name": "freepod-dev", "disk_usage": 1, "metadata": {
	    "csi.storage.k8s.io/pv/name": "pvc-c"}},
	  {"name": "no-metadata", "pool_name": "freepod-dev", "disk_usage": 1},
	  {"name": "empty", "pool_name": "freepod-dev", "disk_usage": 0, "metadata": {
	    "csi.storage.k8s.io/pv/name": "pvc-d", "csi.storage.k8s.io/pvc/name": "data",
	    "csi.storage.k8s.io/pvc/namespace": "app-d"}}
	]}]`
	l, err := parseImages(strings.NewReader(body), "freepod-dev")
	if err != nil {
		t.Fatal(err)
	}
	if len(l.Volumes) != 2 || l.Unmeasured != 1 || l.Unclaimed != 3 || l.Claimed() != 3 {
		t.Fatalf("listing: %+v", l)
	}
	if l.Volumes[1].PV != "pvc-d" || l.Volumes[1].Bytes != 0 {
		t.Fatalf("an empty volume must be kept, at zero: %+v", l.Volumes)
	}
}

func TestParseReadsOnlyItsPool(t *testing.T) {
	body := `[
	  {"pool_name": "freepod", "value": [{"name": "p", "pool_name": "freepod", "disk_usage": 1, "metadata": {
	    "csi.storage.k8s.io/pv/name": "pvc-prod", "csi.storage.k8s.io/pvc/name": "data",
	    "csi.storage.k8s.io/pvc/namespace": "app-p"}}]},
	  {"pool_name": "freepod-dev", "value": []}
	]`
	l, err := parseImages(strings.NewReader(body), "freepod-dev")
	if err != nil {
		t.Fatal(err)
	}
	if l.Claimed() != 0 || l.Unclaimed != 0 {
		t.Fatalf("another pool's image counted: %+v", l)
	}
}

func TestParseEmptyPool(t *testing.T) {
	// With pool_name given, the dashboard answers [] for a pool without images.
	l, err := parseImages(strings.NewReader(`[]`), "freepod-dev")
	if err != nil || l.Claimed() != 0 {
		t.Fatalf("listing %+v, err %v", l, err)
	}
}

func TestParseRejectsOtherShapes(t *testing.T) {
	for _, body := range []string{`{"detail": "nope"}`, `not json`, ``} {
		if _, err := parseImages(strings.NewReader(body), "freepod-dev"); err == nil {
			t.Errorf("%q: accepted", body)
		}
	}
}
