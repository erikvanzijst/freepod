package main

import (
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"

	"github.com/ceph/go-ceph/rados"
	"github.com/ceph/go-ceph/rbd"
)

// cephPool is one connection to the storage cluster, open on one pool.
type cephPool struct {
	conn  *rados.Conn
	ioctx *rados.IOContext
}

func openCephPool(cfg Config) (_ pool, err error) {
	conn, err := rados.NewConnWithUser(cfg.User)
	if err != nil {
		return nil, err
	}
	defer func() {
		if err != nil {
			conn.Shutdown()
		}
	}()
	// Whole seconds, at least one: by default librados waits forever.
	timeout := strconv.Itoa(max(1, int(cfg.opTimeout()/time.Second)))
	for _, o := range [][2]string{
		{"mon_host", strings.Join(cfg.Monitors, ",")},
		{"key", cfg.Key},
		{"client_mount_timeout", timeout},
		{"rados_mon_op_timeout", timeout},
		{"rados_osd_op_timeout", timeout},
	} {
		if err := conn.SetConfigOption(o[0], o[1]); err != nil {
			return nil, fmt.Errorf("set %s: %w", o[0], err)
		}
	}
	if err := conn.Connect(); err != nil {
		return nil, fmt.Errorf("connect: %w", err)
	}
	ioctx, err := conn.OpenIOContext(cfg.Pool)
	if err != nil {
		return nil, fmt.Errorf("open pool %s: %w", cfg.Pool, err)
	}
	return &cephPool{conn: conn, ioctx: ioctx}, nil
}

func (p *cephPool) Close() {
	p.ioctx.Destroy()
	p.conn.Shutdown()
}

func (p *cephPool) Names() ([]string, error) { return rbd.GetImageNames(p.ioctx) }

// Read opens the image read-only, and must: measuring through a read-write
// handle takes the image's lock, which blocklists an owner that has lost
// contact and costs its node every volume it has mounted from the pool.
func (p *cephPool) Read(name string) (img image, err error) {
	defer func() {
		if errors.Is(err, rbd.ErrNotFound) {
			err = errGone
		}
	}()
	h, err := rbd.OpenImageReadOnly(p.ioctx, name, rbd.NoSnapshot)
	if err != nil {
		return image{}, err
	}
	defer h.Close()

	if img.Metadata, err = h.ListMetadata(); err != nil {
		return image{}, fmt.Errorf("metadata: %w", err)
	}
	size, err := h.GetSize()
	if err != nil {
		return image{}, fmt.Errorf("size: %w", err)
	}
	img.Capacity = int64(size)
	features, err := h.GetFeatures()
	if err != nil {
		return image{}, fmt.Errorf("features: %w", err)
	}
	if features&rbd.FeatureFastDiff == 0 {
		return img, nil
	}
	img.Measured = true
	if size == 0 {
		return img, nil
	}
	// What `rbd du` adds up for the image itself.
	err = h.DiffIterate(rbd.DiffIterateConfig{
		Length:        size,
		IncludeParent: rbd.ExcludeParent,
		WholeObject:   rbd.EnableWholeObject,
		Callback: func(_, length uint64, exists int, _ interface{}) int {
			if exists != 0 {
				img.Bytes += int64(length)
			}
			return 0
		},
	})
	if err != nil {
		return image{}, fmt.Errorf("usage: %w", err)
	}
	return img, nil
}
