// Siansa Beats for Navidrome: Navidrome asks Siansa Beats which songs sound alike, so every app that plays from
// Navidrome gets its answers: Instant Mix and song radios (getSimilarSongs), artist radios and similar artists
// (getSimilarSongs2, getArtistInfo2), and OpenSubsonic's sonicSimilarity (getSonicSimilarTracks, findSonicPath).
//
// Build with:
//
//	tinygo build -o plugin.wasm -target wasip1 -scheduler=none -buildmode=c-shared .
package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strconv"
	"strings"

	"github.com/navidrome/navidrome/plugins/pdk/go/host"
	"github.com/navidrome/navidrome/plugins/pdk/go/metadata"
	"github.com/navidrome/navidrome/plugins/pdk/go/pdk"
	"github.com/navidrome/navidrome/plugins/pdk/go/sonicsimilarity"
	"github.com/navidrome/navidrome/plugins/pdk/go/types"
)

const (
	timeoutMs      = 20000
	defaultSongs   = 50
	defaultPath    = 25
	defaultArtists = 20
)

type plugin struct{}

var (
	_ metadata.SimilarSongsByTrackProvider  = (*plugin)(nil)
	_ metadata.SimilarSongsByArtistProvider = (*plugin)(nil)
	_ metadata.SimilarArtistsProvider       = (*plugin)(nil)
	_ sonicsimilarity.SonicSimilarity       = (*plugin)(nil)
)

// Navidrome starts the module anew for every call: nothing is kept here, and nothing is logged at the start (that
// would be a line for every call). Each ask of Siansa Beats is one line in Navidrome's log, and each failure a warning.
func init() {
	metadata.Register(&plugin{})
	sonicsimilarity.Register(&plugin{})
}

func main() {}

// A song as Siansa Beats answers it: the music server's own id, and how far it is from what was asked (0: the same).
type song struct {
	ItemID   string  `json:"item_id"`
	Title    string  `json:"title"`
	Author   string  `json:"author"`
	Album    string  `json:"album"`
	Distance float64 `json:"distance"`
}

// An artist as Siansa Beats answers it, with one of the artist's songs.
type artist struct {
	Artist  string  `json:"artist"`
	TrackID string  `json:"track_id"`
	Score   float64 `json:"score"`
}

func setting(key string) string {
	value, _ := pdk.GetConfig(key)
	return strings.TrimSpace(value)
}

// ask gets path from Siansa Beats with query, and reads its JSON answer into out.
// version is the plugin's own, kept equal to manifest.json's (a test checks).
const version = "1.1.0"

// userAgent is how the plugin names itself to Siansa Beats, whose request log (0.95) shows it on each line.
const userAgent = "SiansaBeatsNavidrome/" + version

func ask(path string, query url.Values, out any) error {
	base := strings.TrimRight(setting("url"), "/")
	if base == "" {
		return errors.New("Siansa Beats' address isn't set: enter it in this plugin's settings")
	}
	if server := setting("server"); server != "" {
		query.Set("server", server)
	}
	headers := map[string]string{"Accept": "application/json", "User-Agent": userAgent}
	if key := setting("key"); key != "" {
		headers["Authorization"] = "Bearer " + key
	}
	response, err := host.HTTPSend(host.HTTPRequest{Method: "GET", URL: base + path + "?" + query.Encode(), Headers: headers, TimeoutMs: timeoutMs})
	if err != nil {
		return fmt.Errorf("Siansa Beats can't be reached at %s: %w", base, err)
	}
	if response == nil {
		return errors.New("Siansa Beats sent no answer")
	}
	switch {
	case response.StatusCode == 401 || response.StatusCode == 403:
		return errors.New("Siansa Beats wants its key: enter it in this plugin's settings")
	case response.StatusCode == 404:
		return errNotKnown
	case response.StatusCode != 200:
		return fmt.Errorf("Siansa Beats answered HTTP %d", response.StatusCode)
	}
	if err := json.Unmarshal(response.Body, out); err != nil {
		return fmt.Errorf("the answer isn't Siansa Beats': check its address (%w)", err)
	}
	return nil
}

// errNotKnown: Siansa Beats hasn't heard this song (or artist) yet. Navidrome then asks its next agent.
var errNotKnown = errors.New("Siansa Beats doesn't know this one yet")

// said writes one line to Navidrome's log: what was asked of Siansa Beats and how many came back, or why none did
// (the owner, 2 Dec: with nothing in the log there was no telling whether Navidrome asked at all).
func said(what string, found int, err error) {
	switch {
	case err == nil:
		pdk.Log(pdk.LogInfo, fmt.Sprintf("[Siansa Beats] %s: %d found", what, found))
	case errors.Is(err, errNotKnown):
		pdk.Log(pdk.LogInfo, fmt.Sprintf("[Siansa Beats] %s: not known to Siansa Beats yet", what))
	default:
		pdk.Log(pdk.LogWarn, fmt.Sprintf("[Siansa Beats] %s: %v", what, err))
	}
}

func count(asked int32, fallback int) string {
	if asked <= 0 {
		return strconv.Itoa(fallback)
	}
	return strconv.Itoa(int(asked))
}

func ref(s song) types.SongRef {
	return types.SongRef{ID: s.ItemID, Name: s.Title, Artist: s.Author, Album: s.Album}
}

func refs(songs []song) []types.SongRef {
	out := make([]types.SongRef, 0, len(songs))
	for _, s := range songs {
		if s.ItemID != "" {
			out = append(out, ref(s))
		}
	}
	return out
}

// similarity turns Siansa Beats' distance (0: the same song) into OpenSubsonic's similarity (1: the same song).
func similarity(distance float64) float64 {
	return max(0, min(1, 1-distance))
}

func matches(songs []song) sonicsimilarity.SonicSimilarityResponse {
	out := make([]sonicsimilarity.SonicMatch, 0, len(songs))
	for _, s := range songs {
		if s.ItemID != "" {
			out = append(out, sonicsimilarity.SonicMatch{Song: ref(s), Similarity: similarity(s.Distance)})
		}
	}
	return sonicsimilarity.SonicSimilarityResponse{Matches: out}
}

func similarSongs(id string, n string) ([]song, error) {
	if id == "" {
		return nil, errNotKnown
	}
	var found []song
	err := ask("/api/v1/sound/similar", url.Values{"item_id": {id}, "n": {n}}, &found)
	return found, err
}

func similarArtists(name string, limit string) ([]artist, error) {
	if strings.TrimSpace(name) == "" {
		return nil, errNotKnown
	}
	var answer struct {
		Similar []artist `json:"similar"`
	}
	err := ask("/api/v1/similar/artists", url.Values{"artist": {name}, "limit": {limit}}, &answer)
	return answer.Similar, err
}

// GetSimilarSongsByTrack: a song's radio (Instant Mix, getSimilarSongs with a song).
func (p *plugin) GetSimilarSongsByTrack(input metadata.SimilarSongsByTrackRequest) (*metadata.SimilarSongsResponse, error) {
	found, err := similarSongs(input.ID, count(input.Count, defaultSongs))
	said(fmt.Sprintf("songs like \"%s\" by %s", input.Name, input.Artist), len(found), err)
	if err != nil {
		return nil, err
	}
	return &metadata.SimilarSongsResponse{Songs: refs(found)}, nil
}

// GetSimilarSongsByArtist: an artist's radio (getSimilarSongs2): songs that sound like a song of each artist who
// sounds like this one, taken in turns.
func (p *plugin) GetSimilarSongsByArtist(input metadata.SimilarSongsByArtistRequest) (*metadata.SimilarSongsResponse, error) {
	wanted, _ := strconv.Atoi(count(input.Count, defaultSongs))
	artists, err := similarArtists(input.Name, "10")
	if err != nil {
		said(fmt.Sprintf("an artist radio for %s", input.Name), 0, err)
		return nil, err
	}
	seen, out := map[string]bool{}, []types.SongRef{}
	lists := make([][]song, 0, len(artists))
	for _, a := range artists {
		if a.TrackID == "" {
			continue
		}
		found, err := similarSongs(a.TrackID, "8")
		if err != nil {
			continue
		}
		lists = append(lists, append([]song{{ItemID: a.TrackID, Author: a.Artist}}, found...))
	}
	for turn := 0; len(out) < wanted; turn++ {
		added := false
		for _, list := range lists {
			if turn < len(list) && !seen[list[turn].ItemID] && len(out) < wanted {
				seen[list[turn].ItemID] = true
				out = append(out, ref(list[turn]))
				added = true
			} else if turn < len(list) {
				added = true
			}
		}
		if !added {
			break
		}
	}
	if len(out) == 0 {
		said(fmt.Sprintf("an artist radio for %s", input.Name), 0, errNotKnown)
		return nil, errNotKnown
	}
	said(fmt.Sprintf("an artist radio for %s", input.Name), len(out), nil)
	return &metadata.SimilarSongsResponse{Songs: out}, nil
}

// GetSimilarArtists: artists who sound like this one (getArtistInfo2's similarArtist).
func (p *plugin) GetSimilarArtists(input metadata.SimilarArtistsRequest) (*metadata.SimilarArtistsResponse, error) {
	artists, err := similarArtists(input.Name, count(input.Limit, defaultArtists))
	said(fmt.Sprintf("artists like %s", input.Name), len(artists), err)
	if err != nil {
		return nil, err
	}
	out := make([]types.ArtistRef, 0, len(artists))
	for _, a := range artists {
		if a.Artist != "" {
			out = append(out, types.ArtistRef{Name: a.Artist})
		}
	}
	return &metadata.SimilarArtistsResponse{Artists: out}, nil
}

// GetSonicSimilarTracks: OpenSubsonic's getSonicSimilarTracks.
func (p *plugin) GetSonicSimilarTracks(input sonicsimilarity.GetSonicSimilarTracksRequest) (sonicsimilarity.SonicSimilarityResponse, error) {
	found, err := similarSongs(input.Song.ID, count(input.Count, 10))
	said(fmt.Sprintf("songs that sound like \"%s\" (getSonicSimilarTracks)", input.Song.Name), len(found), err)
	if err != nil {
		return sonicsimilarity.SonicSimilarityResponse{}, err
	}
	return matches(found), nil
}

// FindSonicPath: OpenSubsonic's findSonicPath, from one song to another, both in the answer.
func (p *plugin) FindSonicPath(input sonicsimilarity.FindSonicPathRequest) (sonicsimilarity.SonicSimilarityResponse, error) {
	if input.StartSong.ID == "" || input.EndSong.ID == "" {
		return sonicsimilarity.SonicSimilarityResponse{}, errNotKnown
	}
	var answer struct {
		Path []song `json:"path"`
	}
	query := url.Values{"start_song_id": {input.StartSong.ID}, "end_song_id": {input.EndSong.ID}, "max_steps": {count(input.Count, defaultPath)}}
	err := ask("/api/v1/sound/path", query, &answer)
	said(fmt.Sprintf("a path from \"%s\" to \"%s\" (findSonicPath)", input.StartSong.Name, input.EndSong.Name), len(answer.Path), err)
	if err != nil {
		return sonicsimilarity.SonicSimilarityResponse{}, err
	}
	return matches(answer.Path), nil
}
