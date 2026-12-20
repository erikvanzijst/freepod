package main

import (
	"sort"
	"sync"
	"time"
)

// State is the last successful listing and the refresh counters. In memory only:
// one listing after a restart restores everything.
type State struct {
	mu sync.Mutex
	// Whether a listing has succeeded since start. Until then nothing but the
	// error counter is published, so a restart during an outage can't pass for an
	// empty pool.
	listed      bool
	listing     Listing
	lastSuccess time.Time
	errors      uint64
}

func NewState() *State { return &State{} }

// Succeeded replaces the listing: volumes it lacks stop being published.
func (s *State) Succeeded(l Listing, at time.Time) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.listed, s.listing, s.lastSuccess = true, l, at
}

// Failed counts a failed refresh. The last listing stays published.
func (s *State) Failed() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.errors++
}

type Snapshot struct {
	Listed      bool
	Listing     Listing
	LastSuccess time.Time
	Errors      uint64
}

// Snapshot copies the state, its volumes sorted by PersistentVolume.
func (s *State) Snapshot() Snapshot {
	s.mu.Lock()
	defer s.mu.Unlock()
	l := s.listing
	l.Volumes = append([]Volume(nil), l.Volumes...)
	sort.Slice(l.Volumes, func(i, j int) bool { return l.Volumes[i].PV < l.Volumes[j].PV })
	return Snapshot{Listed: s.listed, Listing: l, LastSuccess: s.lastSuccess, Errors: s.errors}
}
