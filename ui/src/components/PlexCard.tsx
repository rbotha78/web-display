import { useEffect, useState, type FormEvent } from "react";
import type { PlexConfig } from "../api";
import { useDeviceApi } from "../DeviceApiContext";
import type { Notice } from "./Toast";
import { useSettingsDraft } from "./SettingsDrafts";

interface Props {
  notify: (text: string, kind?: Notice["kind"]) => void;
  fail: (error: unknown) => void;
  onConfiguredChange?: (configured: boolean) => void;
}

export function PlexCard({ notify, fail, onConfiguredChange }: Props) {
  const api = useDeviceApi();
  const [config, setConfig] = useState<PlexConfig | null>(null);
  const [serverUrl, setServerUrl] = useState("");
  const [token, setToken] = useState("");
  const [defaultBitrate, setDefaultBitrate] = useState("4000");
  const [busy, setBusy] = useState(false);
  useSettingsDraft("Plex", !!config && (serverUrl !== config.server_url ||
    defaultBitrate !== String(config.default_bitrate_kbps) || !!token), busy);

  useEffect(() => {
    api.plexConfig().then((value) => {
      setConfig(value);
      setServerUrl(value.server_url);
      setDefaultBitrate(String(value.default_bitrate_kbps));
      onConfiguredChange?.(value.configured);
    }).catch(fail);
  }, [fail, onConfiguredChange]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const saved = await api.savePlexConfig({
        server_url: serverUrl,
        default_bitrate_kbps: Number(defaultBitrate),
        ...(token ? { token } : {}),
      });
      setConfig(saved);
      setServerUrl(saved.server_url);
      setDefaultBitrate(String(saved.default_bitrate_kbps));
      setToken("");
      onConfiguredChange?.(saved.configured);
      notify(`Verified ${saved.server_name || "Plex Media Server"} and saved Plex settings.`, "success");
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  }

  async function clear() {
    if (!window.confirm("Remove the saved Plex server and token?")) return;
    setBusy(true);
    try {
      const saved = await api.savePlexConfig({ server_url: "", clear_token: true });
      setConfig(saved);
      setServerUrl("");
      setToken("");
      setDefaultBitrate(String(saved.default_bitrate_kbps));
      onConfiguredChange?.(saved.configured);
      notify("Plex settings removed.", "success");
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card wide" onSubmit={save}>
      <h2>Plex Media Server</h2>
      <p className="muted">
        Configure a server address and Plex token to browse video libraries.
        The token is stored privately on this device and is never returned to the browser.
      </p>
      {config?.configured && <p role="status">Configured server: {config.server_url}</p>}
      <label>
        Server address
        <input type="url" required value={serverUrl} disabled={busy}
          placeholder="http://plex-server:32400"
          onChange={(event) => setServerUrl(event.target.value)} />
      </label>
      <label>
        Plex token
        <input type="password" autoComplete="new-password" maxLength={512} disabled={busy}
          required={!config?.configured} value={token}
          placeholder={config?.configured ? "Leave blank to keep saved token" : "Enter token"}
          onChange={(event) => setToken(event.target.value)} />
      </label>
      <label>
        Default Plex bitrate (kbps)
        <input type="number" min={500} max={20000} step={250} required disabled={busy}
          value={defaultBitrate} onChange={(event) => setDefaultBitrate(event.target.value)} />
      </label>
      <p className="muted">Used by Plex video scenes unless a scene has its own bitrate override. Range: 500-20000 kbps.</p>
      <div className="actions">
        <button className="primary" disabled={busy || !serverUrl}>
          {busy ? "Connecting…" : config?.configured ? "Save and test connection" : "Connect"}
        </button>
        {config?.configured && (
          <button type="button" className="danger" disabled={busy} onClick={() => void clear()}>
            Remove Plex settings
          </button>
        )}
      </div>
    </form>
  );
}
