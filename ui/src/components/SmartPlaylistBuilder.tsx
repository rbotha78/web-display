import { useEffect, useRef, useState } from "react";
import type { MusicBrowseItem, MusicFilters, MusicStation, SmartPlaylistCriteria } from "../api";
import { useDeviceApi } from "../DeviceApiContext";
import { useSettingsDraft } from "./SettingsDrafts";

export function SmartPlaylistBuilder({ disabled, onCreated, onClose, fail }: {
  disabled: boolean;
  onCreated: (playlist: MusicStation) => void;
  onClose: () => void;
  fail: (error: unknown) => void;
}) {
  const api = useDeviceApi();
  const [libraries, setLibraries] = useState<MusicBrowseItem[]>([]);
  const [criteria, setCriteria] = useState<SmartPlaylistCriteria>({
    library: "", decade: "", genre: "", mood: "", rating: "", play_comparison: "", play_count: "",
  });
  const [filters, setFilters] = useState<MusicFilters | null>(null);
  const [title, setTitle] = useState("");
  const [loading, setLoading] = useState(true);
  const [filtersLoading, setFiltersLoading] = useState(false);
  const [filterAttempt, setFilterAttempt] = useState(0);
  const [working, setWorking] = useState(false);
  const [count, setCount] = useState<number | null>(null);
  const initialLibrary = useRef("");
  const dirty = criteria.library !== initialLibrary.current || !!title || !!(criteria.decade || criteria.genre || criteria.mood ||
    criteria.rating || criteria.play_comparison || criteria.play_count);
  useSettingsDraft("Smart playlist", dirty, working);

  useEffect(() => {
    let active = true;
    api.musicBrowse().then((result) => {
      if (!active) return;
      setLibraries(result.items);
      initialLibrary.current = result.items[0]?.id ?? "";
      setCriteria({
        library: result.items[0]?.id ?? "", decade: "", genre: "", mood: "", rating: "",
        play_comparison: "", play_count: "",
      });
    }).catch((error) => { if (active) fail(error); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [fail]);

  useEffect(() => {
    if (!criteria.library) return;
    let active = true;
    setFilters(null);
    setFiltersLoading(true);
    api.musicFilters(criteria.library).then((result) => {
      if (active) setFilters(result);
    }).catch((error) => { if (active) fail(error); }).finally(() => { if (active) setFiltersLoading(false); });
    return () => { active = false; };
  }, [criteria.library, filterAttempt, fail]);

  function change(field: keyof SmartPlaylistCriteria, value: string) {
    if (field === "library" && value !== criteria.library &&
      (criteria.decade || criteria.genre || criteria.mood || criteria.rating || criteria.play_comparison || criteria.play_count) &&
      !window.confirm("Changing libraries clears the selected filters. Continue?")) return;
    setCount(null);
    if (field === "library") {
      setFilters(null);
      setCriteria({
        library: value, decade: "", genre: "", mood: "", rating: "",
        play_comparison: "", play_count: "",
      });
    } else if (field === "play_comparison" && !value) {
      setCriteria((current) => ({ ...current, play_comparison: "", play_count: "" }));
    } else {
      setCriteria((current) => ({ ...current, [field]: value } as SmartPlaylistCriteria));
    }
  }

  async function submit(create: boolean) {
    setWorking(true);
    try {
      if (create) {
        const playlist = await api.createSmartPlaylist({ ...criteria, title: title.trim() });
        onCreated(playlist);
      } else {
        setCount((await api.previewSmartPlaylist(criteria)).count);
      }
    } catch (error) {
      fail(error);
    } finally {
      setWorking(false);
    }
  }

  const playCountValid = !!criteria.play_comparison && /^\d+$/.test(criteria.play_count);
  const valid = !!filters && !!criteria.library
    && !!(criteria.decade || criteria.genre || criteria.mood || criteria.rating || playCountValid)
    && (!criteria.play_comparison && !criteria.play_count || playCountValid);
  return <fieldset disabled={disabled || working} onKeyDown={(event) => {
    if (event.key === "Enter" && event.target instanceof HTMLInputElement) event.preventDefault();
  }}>
    <legend>Create Plex smart playlist</legend>
    <p className="muted">Saved in the connected Plex account and available to other Plex clients.
      Tracks must match all selected criteria. Plex updates the playlist as library metadata changes,
      with a shuffled order. Creating a playlist does not change this display's playback.</p>
    <label>Playlist name
      <input value={title} maxLength={100} onChange={(event) => setTitle(event.target.value)} />
    </label>
    <label>Smart playlist library
      <select value={criteria.library} disabled={loading} onChange={(event) => change("library", event.target.value)}>
        {!libraries.length && <option value="">No music libraries available</option>}
        {libraries.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select>
    </label>
    {loading && <p role="status">Loading music libraries...</p>}
    {filtersLoading && <p role="status">Loading playlist filters...</p>}
    {criteria.library && !filters && !filtersLoading &&
      <button type="button" onClick={() => setFilterAttempt((current) => current + 1)}>Retry playlist filters</button>}
    {(["decade", "genre", "mood"] as const).map((field) => <label key={field}>
      {{ decade: "Album decade", genre: "Track genre", mood: "Track mood" }[field]}
      <select value={criteria[field]} disabled={!filters} onChange={(event) => change(field, event.target.value)}>
        <option value="">Any {field}</option>
        {filters?.[field].map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select>
    </label>)}
    <label>Plex rating
      <select value={criteria.rating} disabled={!filters}
        onChange={(event) => change("rating", event.target.value)}>
        <option value="">Any rating</option>
        <option value="unrated">Unrated only</option>
        {[1, 2, 3, 4, 5].map((stars) =>
          <option key={stars} value={stars}>{stars} star{stars === 1 ? "" : "s"} or more</option>)}
      </select>
    </label>
    <label>Times heard
      <select value={criteria.play_comparison} disabled={!filters}
        onChange={(event) => change("play_comparison", event.target.value)}>
        <option value="">Any play count</option>
        <option value="lt">Fewer than</option>
        <option value="lte">At most</option>
        <option value="eq">Exactly</option>
        <option value="gte">At least</option>
        <option value="gt">More than</option>
      </select>
      <input aria-label="Number of times heard" type="number" min="0" step="1"
        value={criteria.play_count} disabled={!filters || !criteria.play_comparison}
        onChange={(event) => change("play_count", event.target.value)} />
    </label>
    <p className="muted">Choices come from your library's Plex metadata. Decade uses the album release year;
      genre and mood use track tags. A minimum rating uses each track's Plex user rating; unrated only
      includes tracks that have no user rating. Times heard uses Plex's per-account track play count,
      so "at most 0" selects never-heard songs. Missing metadata cannot match a selected filter.</p>
    {filters && !filters.mood.length && <p>No track moods are available in this library.</p>}
    {count !== null && <p role="status">{count} tracks match all selected criteria.</p>}
    {working && <p role="status">Contacting Plex...</p>}
    <div className="actions">
      <button type="button" disabled={!valid} onClick={() => void submit(false)}>Preview matching tracks</button>
      <button type="button" disabled={!valid || !title.trim() || count === 0}
        onClick={() => void submit(true)}>Create playlist in Plex</button>
      <button type="button" onClick={() => {
        if (!dirty || window.confirm("Discard the unsaved smart playlist and close the builder?")) onClose();
      }}>Close smart playlist builder</button>
    </div>
  </fieldset>;
}
