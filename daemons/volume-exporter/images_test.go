package main

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"
)

// fakePool serves images by name, in order. An error stands in for the image.
type fakePool struct {
	names  []string
	images map[string]any
	reads  int
	closed bool
	onRead func()
}

func (p *fakePool) Names() ([]string, error) { return p.names, nil }
func (p *fakePool) Close()                   { p.closed = true }
func (p *fakePool) Read(name string) (image, error) {
	p.reads++
	if p.onRead != nil {
		p.onRead()
	}
	if err, ok := p.images[name].(error); ok {
		return image{}, err
	}
	return p.images[name].(image), nil
}

func claimed(pv string, bytes int64) image {
	return image{
		Metadata: map[string]string{metaPV: pv, metaClaim: "data", metaClaimNamespace: "app-" + pv},
		Capacity: 1 << 30, Bytes: bytes, Measured: true,
	}
}

func list(t *testing.T, ctx context.Context, p *fakePool) (Listing, error) {
	t.Helper()
	l, err := listPool(ctx, Config{RequestTimeout: time.Minute}, func(Config) (pool, error) { return p, nil })
	if !p.closed {
		t.Error("the connection outlives the refresh")
	}
	return l, err
}

func TestListingSortsImagesIntoClaimedUnclaimedAndUnmeasured(t *testing.T) {
	unmeasured := claimed("c", 0)
	unmeasured.Measured = false
	partial := claimed("d", 5)
	delete(partial.Metadata, metaClaimNamespace)
	l, err := list(t, context.Background(), &fakePool{
		names:  []string{"a", "b", "c", "d", "e"},
		images: map[string]any{"a": claimed("a", 7), "b": claimed("b", 0), "c": unmeasured, "d": partial, "e": image{}},
	})
	if err != nil {
		t.Fatal(err)
	}
	want := Listing{Volumes: []Volume{
		{PV: "a", Claim: "data", ClaimNamespace: "app-a", Bytes: 7, Capacity: 1 << 30},
		{PV: "b", Claim: "data", ClaimNamespace: "app-b", Bytes: 0, Capacity: 1 << 30},
	}, Unmeasured: 1, Unclaimed: 2}
	if !reflect.DeepEqual(l, want) {
		t.Fatalf("got %+v, want %+v", l, want)
	}
}

func TestAnImageDeletedDuringTheRefreshIsSkipped(t *testing.T) {
	l, err := list(t, context.Background(), &fakePool{
		names:  []string{"a", "b"},
		images: map[string]any{"a": errGone, "b": claimed("b", 1)},
	})
	if err != nil || len(l.Volumes) != 1 || l.Volumes[0].PV != "b" || l.Claimed() != 1 {
		t.Fatalf("%+v, %v", l, err)
	}
}

func TestOneUnreadableImageFailsTheRefresh(t *testing.T) {
	broken := errors.New("input/output error")
	l, err := list(t, context.Background(), &fakePool{
		names:  []string{"a", "b"},
		images: map[string]any{"a": claimed("a", 1), "b": broken},
	})
	if !errors.Is(err, broken) || !strings.Contains(err.Error(), "image b") || len(l.Volumes) != 0 {
		t.Fatalf("%+v, %v", l, err)
	}
}

func TestARefreshStopsWhenItsTimeIsUp(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	p := &fakePool{
		names:  []string{"a", "b"},
		images: map[string]any{"a": claimed("a", 1), "b": claimed("b", 1)},
		onRead: cancel,
	}
	if _, err := list(t, ctx, p); !errors.Is(err, context.Canceled) || p.reads != 1 {
		t.Fatalf("%d reads, %v", p.reads, err)
	}
}

// Through the real client library: nothing listens on this port.
func TestAnUnreachableClusterFailsWithinTheTimeout(t *testing.T) {
	cfg := Config{
		Monitors: []string{"127.0.0.1:1"}, User: "x", Pool: "p",
		Key:            "AQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==",
		RequestTimeout: 8 * time.Second,
	}
	start := time.Now()
	if _, err := listPool(context.Background(), cfg, openCephPool); err == nil {
		t.Fatal("no error")
	}
	if took := time.Since(start); took > cfg.RequestTimeout {
		t.Fatalf("took %s", took)
	}
}
