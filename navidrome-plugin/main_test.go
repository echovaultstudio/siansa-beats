package main

import (
	"encoding/json"
	"os"
	"testing"
)

func TestSimilarityIsOneForTheSameSongAndNeverOutOfRange(t *testing.T) {
	for distance, want := range map[float64]float64{0: 1, 0.25: 0.75, 1: 0, 1.7: 0, -0.2: 1} {
		if got := similarity(distance); got != want {
			t.Errorf("similarity(%v) = %v, want %v", distance, got, want)
		}
	}
}

func TestCountFallsBackWhenNavidromeAsksForNone(t *testing.T) {
	if count(0, 50) != "50" || count(-3, 25) != "25" || count(7, 50) != "7" {
		t.Errorf("count: got %s, %s, %s", count(0, 50), count(-3, 25), count(7, 50))
	}
}

func TestSongsWithoutAnIdAreLeftOut(t *testing.T) {
	found := refs([]song{{ItemID: "a", Title: "One", Author: "Ana", Album: "Up"}, {Title: "Nameless"}})
	if len(found) != 1 || found[0].ID != "a" || found[0].Name != "One" || found[0].Artist != "Ana" || found[0].Album != "Up" {
		t.Errorf("refs: %+v", found)
	}
	alike := matches([]song{{ItemID: "a", Distance: 0.1}, {Distance: 0.2}})
	if len(alike.Matches) != 1 || alike.Matches[0].Similarity != 0.9 {
		t.Errorf("matches: %+v", alike)
	}
}

func TestTheVersionItNamesItselfWithIsTheManifests(t *testing.T) {
	raw, err := os.ReadFile("manifest.json")
	if err != nil {
		t.Fatal(err)
	}
	var manifest struct {
		Version string `json:"version"`
	}
	if err := json.Unmarshal(raw, &manifest); err != nil {
		t.Fatal(err)
	}
	if manifest.Version != version || userAgent != "SiansaBeatsNavidrome/"+manifest.Version {
		t.Fatalf("the plugin says %q, its manifest %q", userAgent, manifest.Version)
	}
}
