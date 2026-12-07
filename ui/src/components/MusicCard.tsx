import { useEffect, useRef, useState, type FormEvent } from "react";
import { WEEKDAYS, type MusicBrowseItem, type MusicBrowseResult, type MusicConfig, type MusicStation,
  type MusicSyncStatus, type RadioSearchResult, type RadioStation, type Weekday } from "../api";
import { useDeviceApi } from "../DeviceApiContext";
import type { Notice } from "./Toast";
import { SmartPlaylistBuilder } from "./SmartPlaylistBuilder";
import { useSettingsDraft } from "./SettingsDrafts";

export function MusicCard({ configured, notify, fail, playbackConfig }: {
  configured: boolean;
  notify: (text: string, kind?: Notice["kind"]) => void;
  fail: (error: unknown) => void;
  playbackConfig?: MusicConfig;
}) {
  const api = useDeviceApi();
  const [config, setConfig] = useState<MusicConfig | null>(null);
  const [stations, setStations] = useState<MusicStation[]>([]);
  const [station, setStation] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [builder, setBuilder] = useState<"artist" | "album" | "">("");
  const [libraries, setLibraries] = useState<MusicBrowseItem[]>([]);
  const [library, setLibrary] = useState("");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [results, setResults] = useState<MusicBrowseResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [selected, setSelected] = useState<MusicBrowseItem[]>([]);
  const [loadingSaved, setLoadingSaved] = useState(false);
  const [smartBuilder, setSmartBuilder] = useState(false);
  const [days, setDays] = useState<Record<Weekday, string> | null>(null);
  const [sync, setSync] = useState<MusicSyncStatus | null>(null);
  const [radioStations, setRadioStations] = useState<RadioStation[] | null>(null);
  const [radioTerms, setRadioTerms] = useState({ name: "", tag: "", country: "" });
  const [radioResults, setRadioResults] = useState<RadioSearchResult | null>(null);
  const [radioSearching, setRadioSearching] = useState(false);
  const [savedDraft, setSavedDraft] = useState("");
  const savedDraftRef = useRef(savedDraft);
  savedDraftRef.current = savedDraft;
  const draft = JSON.stringify([enabled, station, days, radioStations]);
  useSettingsDraft("Background music", !!savedDraft && draft !== savedDraft, busy);

  useEffect(() => {
    let active = true;
    // Older firmware or manager proxies without sync support simply hide the section.
    api.musicSync().then((value) => { if (active) setSync(value); }).catch(() => undefined);
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!playbackConfig) return;
    setConfig(playbackConfig);
    if (!savedDraftRef.current) return;
    const [oldEnabled, oldStation, oldDays, oldRadio] = JSON.parse(savedDraftRef.current) as
      [boolean, string, Record<Weekday, string> | null, RadioStation[] | null];
    setEnabled((current) => current === oldEnabled ? playbackConfig.enabled : current);
    setSavedDraft(JSON.stringify([playbackConfig.enabled, oldStation, oldDays, oldRadio]));
  }, [playbackConfig]);

  useEffect(() => {
    let active = true;
    api.musicConfig().then((value) => {
      if (!active) return;
      setConfig(value);
      setStation(value.station_key);
      setEnabled(value.enabled);
      setDays(value.day_sources ? { ...value.day_sources } : null);
      setRadioStations(value.radio_stations ? [...value.radio_stations] : null);
      setSavedDraft(JSON.stringify([value.enabled, value.station_key, value.day_sources ?? null,
        value.radio_stations ?? null]));
      if (configured && value.station_key.startsWith("mix:")) {
        setLoadingSaved(true);
        api.musicBrowse({ key: value.station_key }).then((mix) => {
          if (active) setSelected(mix.items);
        }).catch((error) => { if (active) fail(error); }).finally(() => { if (active) setLoadingSaved(false); });
      }
    }).catch((error) => { if (active) fail(error); });
    return () => { active = false; };
  }, [fail]);

  useEffect(() => {
    let active = true;
    if (configured) {
      api.musicStations().then((value) => { if (active) setStations(value.items); })
        .catch((error) => { if (active) fail(error); });
    } else setStations([]);
    return () => { active = false; };
  }, [configured, fail]);

  useEffect(() => {
    if (!configured || !builder) return;
    let active = true;
    api.musicBrowse().then((value) => {
      if (!active) return;
      setLibraries(value.items);
      setLibrary((current) => value.items.some((item) => item.id === current) ? current : value.items[0]?.id ?? "");
    }).catch(fail);
    return () => { active = false; };
  }, [configured, builder, fail]);

  useEffect(() => {
    if (!configured || !builder || !library) return;
    let active = true;
    setLoading(true);
    setResults(null);
    api.musicBrowse({ library, kind: builder, search: query, offset }).then((value) => {
      if (active) setResults(value);
    }).catch((error) => { if (active) fail(error); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [configured, builder, library, query, offset, fail]);

  useEffect(() => {
    if (!config?.enabled) return;
    const timer = window.setInterval(() => {
      api.musicConfig().then(setConfig).catch(fail);
    }, 10000);
    return () => window.clearInterval(timer);
  }, [config?.enabled, fail]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const saved = await api.saveMusicConfig({ enabled, station_key: station,
        ...(days ? { day_sources: days } : {}), ...(radioStations ? { radio_stations: radioStations } : {}) });
      setConfig(saved);
      setStation(saved.station_key);
      setEnabled(saved.enabled);
      setDays(saved.day_sources ? { ...saved.day_sources } : null);
      setRadioStations(saved.radio_stations ? [...saved.radio_stations] : null);
      setSavedDraft(JSON.stringify([saved.enabled, saved.station_key, saved.day_sources ?? null,
        saved.radio_stations ?? null]));
      notify(saved.enabled ? "Background music enabled." : "Background music disabled.", "success");
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  }

  function startMix(kind: "artist" | "album") {
    setSmartBuilder(false);
    setBuilder(kind);
    setOffset(0);
    setSearch("");
    setQuery("");
    if (!station.startsWith(`mix:${kind}:`)) {
      setSelected([]);
      setStation("");
    }
  }

  function selectMix(items: MusicBrowseItem[]) {
    setSelected(items);
    setStation(items.length ? `mix:${builder}:${items.map((item) => item.id).join(",")}` : "");
  }

  async function searchRadio(offset = 0) {
    setRadioSearching(true);
    try {
      const result = await api.radioSearch({ ...radioTerms, country: radioTerms.country.trim(), offset });
      setRadioResults(offset && radioResults
        ? { ...result, items: [...radioResults.items, ...result.items.filter(
          (item) => !radioResults.items.some((current) => current.id === item.id))] }
        : result);
    } catch (error) {
      fail(error);
    } finally {
      setRadioSearching(false);
    }
  }

  function addRadio(item: RadioStation) {
    if (!radioStations || radioStations.some((current) => current.id === item.id)) return;
    const { tags: _tags, ...saved } = item;
    setRadioStations([...radioStations, saved]);
    if (!station) setStation(`radio:${item.id}`);
  }

  function removeRadio(item: RadioStation) {
    const key = `radio:${item.id}`;
    setRadioStations((radioStations ?? []).filter((current) => current.id !== item.id));
    if (station === key) {
      setStation("");
      setEnabled(false);
    }
    if (days) {
      setDays(Object.fromEntries(WEEKDAYS.map((day) => [day, days[day] === key ? "" : days[day]])) as
        Record<Weekday, string>);
    }
  }

  const radioOptions = (radioStations ?? []).map((item) =>
    <option key={item.id} value={`radio:${item.id}`}>Radio: {item.name}</option>);
  const knownSource = (key: string) => stations.some((item) => item.key === key) ||
    (radioStations ?? []).some((item) => `radio:${item.id}` === key);
  // Radio stations play without Plex; Plex sources need a connected server.
  const playable = Boolean(station) && (configured || station.startsWith("radio:"));

  function sourceLabel(key: string) {
    if (key.startsWith("radio:")) {
      const item = (radioStations ?? []).find((current) => `radio:${current.id}` === key);
      return item ? `Radio: ${item.name}` : "Saved radio station (removed)";
    }
    if (key.startsWith("mix:")) {
      return `Custom ${key.split(":")[1]} mix (${key.split(":")[2].split(",").length} selections)`;
    }
    const item = stations.find((current) => current.key === key);
    return item ? `${item.library}: ${item.title}` : "Saved music source (currently unavailable)";
  }

  async function leaveGroup() {
    setBusy(true);
    try {
      setSync(await api.leaveMusicSync());
      setConfig(await api.musicConfig());
      notify("This display left its music group");
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  }

  const syncText = !sync || sync.role === "off" ? "" : sync.role === "leader"
    ? `Music sync: leading (${sync.members.length} ${sync.members.length === 1 ? "follower" : "followers"})`
    : `Music sync: following ${sync.leader?.name ?? "the leader"}`;

  const dayName = (day: Weekday) => day[0].toUpperCase() + day.slice(1);

  return <form className="card wide" onSubmit={save}>
    <h2>Background music</h2>
    <p className="muted">Internet radio, Plex radio, music playlists and custom mixes play across scene changes,
      pause for videos with audio, and resume afterwards. Choose a source and enable music to play it.</p>
    {syncText && <div className="music-sync-status">
      <p role="status">{syncText}</p>
      {sync?.role === "follower" && <p className="muted">The leader's music settings play here while
        following; this display keeps its own volume.</p>}
      {sync?.role === "follower" && (!sync.connected || sync.error) &&
        <p role="alert">{sync.error || "Waiting for the leader display"}</p>}
      <button type="button" disabled={busy} onClick={leaveGroup}>Leave group</button>
    </div>}
    <label>Music source
      <select value={station} disabled={smartBuilder || busy || !config || loadingSaved || (!configured && !radioStations?.length)}
        onChange={(event) => {
        setStation(event.target.value);
        setBuilder("");
        setSmartBuilder(false);
        setSelected([]);
      }}>
        <option value="">Select a station or playlist</option>
        {station.startsWith("mix:") &&
          <option value={station}>Custom {station.split(":")[1]} mix ({station.split(":")[2].split(",").length} selections)</option>}
        {station && !knownSource(station) &&
          !station.startsWith("mix:") && <option value={station}>{sourceLabel(station)}</option>}
        {radioOptions}
        {stations.map((item) => <option key={item.key} value={item.key}>
          {item.library}: {item.title}{item.smart ? " (smart playlist)" : ""}
        </option>)}
      </select>
    </label>
    <div className="actions">
      <button type="button" disabled={smartBuilder || !configured || busy || !config || loadingSaved} onClick={() => startMix("artist")}>Build artist mix</button>
      <button type="button" disabled={smartBuilder || !configured || busy || !config || loadingSaved} onClick={() => startMix("album")}>Build album mix</button>
      <button type="button" disabled={smartBuilder || !configured || busy || !config || loadingSaved}
        onClick={() => { setBuilder(""); setSmartBuilder(true); }}>Create Plex smart playlist</button>
    </div>
    {smartBuilder && configured && <SmartPlaylistBuilder disabled={busy} fail={fail}
      onClose={() => setSmartBuilder(false)} onCreated={(playlist) => {
        setStations((current) => [...current.filter((item) => item.key !== playlist.key), playlist]);
        setSmartBuilder(false);
        notify("Smart playlist created in Plex. Select it as a music source to use it here.", "success");
      }} />}
    {loadingSaved && <p role="status">Loading saved mix...</p>}
    {builder && <fieldset disabled={busy}>
      <legend>Custom {builder} mix</legend>
      <p className="muted">Choose up to 20 {builder === "artist" ? "artists" : "albums"}.
        Plex shuffles their tracks and builds a fresh queue when the mix ends.</p>
      <label>Music library
        <select value={library} onChange={(event) => { setLibrary(event.target.value); setOffset(0); }}>
          {!libraries.length && <option value="">No music libraries available</option>}
          {libraries.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select>
      </label>
      <label>Search {builder === "artist" ? "artists" : "albums"}
        <input value={search} maxLength={100} onChange={(event) => setSearch(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              setQuery(search.trim());
              setOffset(0);
            }
          }} />
      </label>
      <button type="button" onClick={() => { setQuery(search.trim()); setOffset(0); }}>Search music</button>
      {selected.length > 0 && <div role="group" aria-label="Selected mix items">
        {selected.map((item) => <button type="button" key={item.id}
          onClick={() => selectMix(selected.filter((current) => current.id !== item.id))}>
          Remove {item.artist ? `${item.artist} - ` : ""}{item.title}
        </button>)}
      </div>}
      {loading && <p role="status">Loading music...</p>}
      {results && <div role="group" aria-label="Mix choices">
        {results.items.map((item) => {
          const checked = selected.some((current) => current.id === item.id);
          return <label className="check" key={item.id}>
            <input type="checkbox" checked={checked} disabled={!checked && selected.length >= 20}
              onChange={() => selectMix(checked ? selected.filter((current) => current.id !== item.id) : [...selected, item])} />
            {item.artist ? `${item.artist} - ` : ""}{item.title}
          </label>;
        })}
        {!results.items.length && <p>No matching music found.</p>}
        <div className="actions">
          <button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>Previous music page</button>
          <button type="button" disabled={offset + 100 >= results.total} onClick={() => setOffset(offset + 100)}>Next music page</button>
        </div>
      </div>}
      <button type="button" onClick={() => setBuilder("")}>Close mix builder</button>
    </fieldset>}
    <p className="muted">Regular and smart playlists are listed from your Plex account. Saved Plexamp mixes appear
      when Plex exposes them as playlists or stations; app-only mixes must be saved as playlists first.
      Custom mixes shuffle your selected artists/albums, not sonic recommendations.</p>
    {radioStations && <fieldset className="radio-stations" disabled={busy || !config}>
      <legend>Internet radio</legend>
      <p className="muted">Search the free Radio Browser directory for MP3 and AAC stations, then add favourites
        as music sources. Radio does not need Plex. Group displays play the leader's relayed stream in sync;
        live radio cannot skip songs.</p>
      {radioStations.length > 0 && <ul className="radio-list" aria-label="Saved radio stations">
        {radioStations.map((item) => <li key={item.id}>
          <span>{item.name}<small>{[item.country, `${item.codec}${item.bitrate ? ` ${item.bitrate} kbps` : ""}`]
            .filter(Boolean).join(" · ")}</small></span>
          <button type="button" aria-label={`Remove ${item.name}`} onClick={() => removeRadio(item)}>Remove</button>
        </li>)}
      </ul>}
      <div className="radio-search" onKeyDown={(event) => {
        if (event.key === "Enter" && (event.target as HTMLElement).tagName === "INPUT") {
          event.preventDefault();
          void searchRadio();
        }
      }}>
        <label>Station name
          <input value={radioTerms.name} maxLength={100}
            onChange={(event) => setRadioTerms({ ...radioTerms, name: event.target.value })} />
        </label>
        <label>Genre
          <input value={radioTerms.tag} maxLength={100} placeholder="e.g. jazz"
            onChange={(event) => setRadioTerms({ ...radioTerms, tag: event.target.value })} />
        </label>
        <label>Country code
          <input value={radioTerms.country} maxLength={2} placeholder="e.g. GB"
            onChange={(event) => setRadioTerms({ ...radioTerms, country: event.target.value })} />
        </label>
      </div>
      <button type="button" disabled={radioSearching || (!radioTerms.name.trim() && !radioTerms.tag.trim())}
        onClick={() => void searchRadio()}>Search radio</button>
      {radioSearching && <p role="status">Searching radio stations...</p>}
      {radioResults && <ul className="radio-list" aria-label="Radio search results">
        {radioResults.items.map((item) => {
          const saved = radioStations.some((current) => current.id === item.id);
          return <li key={item.id}>
            <span>{item.name}<small>{[item.country, `${item.codec}${item.bitrate ? ` ${item.bitrate} kbps` : ""}`,
              item.tags].filter(Boolean).join(" · ")}</small></span>
            <button type="button" disabled={saved || radioStations.length >= 50}
              aria-label={saved ? `${item.name} added` : `Add ${item.name}`}
              onClick={() => addRadio(item)}>{saved ? "Added" : "Add"}</button>
          </li>;
        })}
        {!radioResults.items.length && <li>No supported stations found.</li>}
      </ul>}
      {radioResults?.more && <button type="button" disabled={radioSearching}
        onClick={() => void searchRadio(radioResults.offset + 30)}>More stations</button>}
      <p className="muted">Save music settings to keep station changes.</p>
    </fieldset>}
    {days && <fieldset className="weekday-sources" disabled={busy || !config}>
      <legend>Weekday sources</legend>
      <p className="muted">Optionally play a different source on specific days; other days use the music source
        above. Days change at midnight on the display, after the current song finishes.</p>
      {WEEKDAYS.map((day) => <label key={day}>
        {dayName(day)}{config?.active_day === day ? " (today)" : ""}
        <select value={days[day]} onChange={(event) => setDays({ ...days, [day]: event.target.value })}>
          <option value="">Use default source</option>
          {days[day] && !knownSource(days[day]) &&
            <option value={days[day]}>{sourceLabel(days[day])}</option>}
          {radioOptions}
          {stations.map((item) => <option key={item.key} value={item.key}>
            {item.library}: {item.title}{item.smart ? " (smart playlist)" : ""}
          </option>)}
        </select>
      </label>)}
      {config?.active_day && config.active_station_key && <p className="muted">
        Today ({dayName(config.active_day)}) uses the saved source: {sourceLabel(config.active_station_key)}</p>}
    </fieldset>}
    <label><input type="checkbox" checked={enabled} disabled={busy || (!enabled && !playable)}
      onChange={(event) => setEnabled(event.target.checked)} />Enable background music</label>
    <p className="hint">Display volume is configured in Display settings.</p>
    {config && <p role="status">Music: {config.status.state}{config.status.title ? ` — ${config.status.title}` : ""}</p>}
    {config?.status.error && <p role="alert">{config.status.error}</p>}
    {!configured && <p className="muted">Connect Plex above to discover Plex music sources.</p>}
    <button className="primary" disabled={busy || !config || (enabled && !playable)}>
      Save music settings
    </button>
  </form>;
}
