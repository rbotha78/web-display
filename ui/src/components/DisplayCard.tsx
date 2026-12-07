import { useEffect, useState, type FormEvent } from "react";
import { useDeviceApi } from "../DeviceApiContext";
import type { Notice } from "./Toast";
import { useSettingsDraft } from "./SettingsDrafts";

interface Props {
  notify: (text: string, kind?: Notice["kind"]) => void;
  fail: (error: unknown) => void;
}

export function DisplayCard({ notify, fail }: Props) {
  const api = useDeviceApi();
  const [url, setUrl] = useState("");
  const [autoAp, setAutoAp] = useState(false);
  const [apCheck, setApCheck] = useState<"gateway" | "internet">("gateway");
  const [safeArea, setSafeArea] = useState(5);
  const [audioOutput, setAudioOutput] = useState("alsa/hdmi:CARD=vc4hdmi,DEV=0");
  const [audioVolume, setAudioVolume] = useState(30);
  const [audioNormalize, setAudioNormalize] = useState(true);
  const [outputs, setOutputs] = useState<{ id: string; label: string }[]>([]);
  const [outputsLoaded, setOutputsLoaded] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState("");
  const draft = JSON.stringify([url, autoAp, apCheck, safeArea, audioOutput, audioVolume, audioNormalize]);
  useSettingsDraft("Display", loaded && draft !== saved, busy);

  useEffect(() => {
    api
      .config()
      .then((config) => {
        setUrl(config.url);
        setAutoAp(config.auto_ap);
        setApCheck(config.ap_check ?? "gateway");
        setSafeArea(config.safe_area_percent ?? 5);
        setAudioOutput(config.audio_output ?? "alsa/hdmi:CARD=vc4hdmi,DEV=0");
        setAudioVolume(config.audio_volume ?? 30);
        setAudioNormalize(config.audio_normalize ?? true);
        setSaved(JSON.stringify([config.url, config.auto_ap, config.ap_check ?? "gateway",
          config.safe_area_percent ?? 5, config.audio_output ?? "alsa/hdmi:CARD=vc4hdmi,DEV=0",
          config.audio_volume ?? 30, config.audio_normalize ?? true]));
        setLoaded(true);
      })
      .catch(fail);
    api.audioOutputs().then(({ items }) => {
      setOutputs(items);
      setOutputsLoaded(true);
    }).catch(fail);
  }, [fail]);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      const config = await api.saveConfig({ url, auto_ap: autoAp, ap_check: apCheck, safe_area_percent: safeArea,
        audio_output: audioOutput, audio_volume: audioVolume, audio_normalize: audioNormalize });
      setUrl(config.url);
      setAutoAp(config.auto_ap);
      setApCheck(config.ap_check ?? "gateway");
      setSafeArea(config.safe_area_percent ?? 5);
      setAudioOutput(config.audio_output ?? "alsa/hdmi:CARD=vc4hdmi,DEV=0");
      setAudioVolume(config.audio_volume ?? 30);
      setAudioNormalize(config.audio_normalize ?? true);
      setSaved(JSON.stringify([config.url, config.auto_ap, config.ap_check ?? "gateway",
        config.safe_area_percent ?? 5, config.audio_output ?? "alsa/hdmi:CARD=vc4hdmi,DEV=0",
        config.audio_volume ?? 30, config.audio_normalize ?? true]));
      notify("Settings saved. The display will update shortly.", "success");
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  };

  const reboot = async () => {
    if (!window.confirm("Reboot this display?")) return;
    setBusy(true);
    try {
      await api.reboot();
      notify("Reboot requested.", "success");
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card" onSubmit={save}>
      <h2>Display</h2>
      <label>
        Audio output
        <select value={audioOutput} onChange={(event) => setAudioOutput(event.target.value)}
          disabled={busy || !loaded || !outputsLoaded}>
          {!outputs.some((output) => output.id === audioOutput) &&
            <option value={audioOutput}>{audioOutput} (unavailable)</option>}
          {outputs.map((output) => <option key={output.id} value={output.id}>{output.label}</option>)}
        </select>
      </label>
      <p className="hint">Applies to video audio and background music. HDMI is the default. A connected
        Bluetooth speaker takes priority; this output is used whenever the speaker is unavailable.
        Changing output restarts playback. Unavailable outputs are not replaced automatically.
        Reload this page after connecting a USB audio device.</p>
      <label>
        Display volume
        <input aria-label="Display volume" type="range" min="0" max="100" step="5"
          value={audioVolume} onChange={(event) => setAudioVolume(event.target.valueAsNumber)}
          disabled={busy || !loaded} />
        <span>{audioVolume}%</span>
      </label>
      <p className="hint">Applies to carousel video and background music. This also controls the
        volume sliders in the player controls.</p>
      <label className="check">
        <input type="checkbox" checked={audioNormalize}
          onChange={(event) => setAudioNormalize(event.target.checked)} disabled={busy || !loaded} />
        <span>Normalize background music loudness</span>
      </label>
      <p className="hint">Smooths differences between quiet and loud music without applying
        processing to carousel video audio.</p>
      <label>
        Web page URL
        <input
          type="url"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          placeholder="https://example.com"
          disabled={busy || !loaded}
        />
      </label>
      <label>
        Overscan safe area (% each edge)
        <input type="number" min="0" max="10" step="1" required
          value={safeArea} onChange={(event) => setSafeArea(event.target.valueAsNumber)}
          disabled={busy || !loaded} />
      </label>
      <p className="hint">Default 5%. Applies to local train, weather, dashboard and recovery screens
        and the countdown, not web pages or video.</p>
      <label className="check">
        <input
          type="checkbox"
          checked={autoAp}
          onChange={(event) => setAutoAp(event.target.checked)}
          disabled={busy || !loaded}
        />
        <span>
          Start the setup access point automatically after about two minutes offline
        </span>
      </label>
      <label>
        Offline means
        <select value={apCheck} disabled={busy || !loaded}
          onChange={(event) => setApCheck(event.target.value as "gateway" | "internet")}>
          <option value="gateway">Default gateway unreachable (local network)</option>
          <option value="internet">Internet unreachable</option>
        </select>
      </label>
      <div className="actions">
        <button className="primary" disabled={!loaded || busy}>
          Save settings
        </button>
        <button type="button" className="danger" disabled={busy} onClick={reboot}>
          Reboot device
        </button>
      </div>
    </form>
  );
}
