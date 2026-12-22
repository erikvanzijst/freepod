package main

import (
	"context"
	"errors"
	"fmt"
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
	// Claimed volumes with a measured size.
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

// image is what one image's read returns.
type image struct {
	Metadata map[string]string
	// Provisioned size.
	Capacity int64
	// Allocated bytes, without snapshots. Only if Measured: an image without
	// fast-diff isn't.
	Bytes    int64
	Measured bool
}

// pool is one connection to the environment's pool.
type pool interface {
	Names() ([]string, error)
	// Read returns errGone for an image that no longer exists.
	Read(name string) (image, error)
	Close()
}

var errGone = errors.New("image no longer exists")

// listPool reads every image once, over a connection of its own. It stops at the
// first error: a listing is the whole pool or nothing. Calls into Ceph can't be
// interrupted, so ctx and the deadline are checked between images.
func listPool(ctx context.Context, cfg Config, open func(Config) (pool, error)) (Listing, error) {
	// The last call may take a whole opTimeout to give up.
	ctx, cancel := context.WithTimeout(ctx, cfg.RequestTimeout-cfg.opTimeout())
	defer cancel()

	p, err := open(cfg)
	if err != nil {
		return Listing{}, err
	}
	defer p.Close()
	names, err := p.Names()
	if err != nil {
		return Listing{}, fmt.Errorf("image list: %w", err)
	}
	var l Listing
	for i, name := range names {
		if err := ctx.Err(); err != nil {
			return Listing{}, fmt.Errorf("%d of %d images read: %w", i, len(names), err)
		}
		img, err := p.Read(name)
		if errors.Is(err, errGone) {
			continue
		}
		if err != nil {
			return Listing{}, fmt.Errorf("image %s: %w", name, err)
		}
		pv, claim, ns := img.Metadata[metaPV], img.Metadata[metaClaim], img.Metadata[metaClaimNamespace]
		switch {
		case pv == "" || claim == "" || ns == "":
			l.Unclaimed++
		case !img.Measured:
			l.Unmeasured++
		default:
			l.Volumes = append(l.Volumes, Volume{
				PV: pv, Claim: claim, ClaimNamespace: ns, Bytes: img.Bytes, Capacity: img.Capacity,
			})
		}
	}
	return l, nil
}
