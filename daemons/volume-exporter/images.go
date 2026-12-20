package main

import (
	"encoding/json"
	"fmt"
	"io"
)

// The image metadata ceph-csi writes when it provisions a volume.
const (
	metaPV             = "csi.storage.k8s.io/pv/name"
	metaClaim          = "csi.storage.k8s.io/pvc/name"
	metaClaimNamespace = "csi.storage.k8s.io/pvc/namespace"
)

type Volume struct {
	PV             string
	Claim          string
	ClaimNamespace string
	// Allocated bytes, which are published.
	Bytes int64
	// The image's provisioned size, the claim's capacity. Logged, not published.
	Capacity int64
}

// Listing is one successful read of the pool.
type Listing struct {
	// Claimed volumes the dashboard measured.
	Volumes []Volume
	// Claimed volumes it couldn't: their images lack fast-diff.
	Unmeasured int
	// Images without the claim metadata, which are not published.
	Unclaimed int
}

// Claimed is every claimed volume, measured or not.
func (l Listing) Claimed() int { return len(l.Volumes) + l.Unmeasured }

// Totals are the measured volumes' allocated bytes and capacity.
func (l Listing) Totals() (used, capacity int64) {
	for _, v := range l.Volumes {
		used += v.Bytes
		capacity += v.Capacity
	}
	return used, capacity
}

// parseImages reads GET /api/block/image (API 2.0): one entry per pool, each
// with its images. Only pool's images count, should the dashboard answer with
// others. An image is claimed when its metadata names its PersistentVolume,
// claim and namespace; its size is disk_usage, which leaves out snapshots and
// is null when the image lacks fast-diff.
func parseImages(r io.Reader, pool string) (Listing, error) {
	var pools []struct {
		PoolName string `json:"pool_name"`
		Value    []struct {
			Name      string            `json:"name"`
			PoolName  string            `json:"pool_name"`
			Size      int64             `json:"size"`
			DiskUsage *int64            `json:"disk_usage"`
			Metadata  map[string]string `json:"metadata"`
		} `json:"value"`
	}
	if err := json.NewDecoder(r).Decode(&pools); err != nil {
		return Listing{}, fmt.Errorf("image list: %w", err)
	}
	var l Listing
	for _, p := range pools {
		if p.PoolName != pool {
			continue
		}
		for _, img := range p.Value {
			if img.PoolName != pool {
				continue
			}
			pv, claim, ns := img.Metadata[metaPV], img.Metadata[metaClaim], img.Metadata[metaClaimNamespace]
			switch {
			case pv == "" || claim == "" || ns == "":
				l.Unclaimed++
			case img.DiskUsage == nil:
				l.Unmeasured++
			default:
				l.Volumes = append(l.Volumes, Volume{
					PV: pv, Claim: claim, ClaimNamespace: ns, Bytes: *img.DiskUsage, Capacity: img.Size,
				})
			}
		}
	}
	return l, nil
}
