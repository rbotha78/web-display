import { useCallback, useEffect, useState } from "react";
import { ApiError, type MusicConfig, type NetworkStatus, type Status } from "../api";
import { useDeviceApi } from "../DeviceApiContext";
import { DebugKeysCard } from "./DebugKeysCard";
import { BluetoothCard } from "./BluetoothCard";
import { CollapsibleCard } from "./CollapsibleCard";
import { DisplayCard } from "./DisplayCard";
import { PlaylistCard } from "./PlaylistCard";
import { PlexCard } from "./PlexCard";
import { RailDataCard } from "./RailDataCard";
import { WeatherCard } from "./WeatherCard";
import { HostnameCard } from "./HostnameCard";
import { StatusCard } from "./StatusCard";
import type { Notice } from "./Toast";
import { ManagerKeysCard } from "./ManagerKeysCard";
import { MusicCard } from "./MusicCard";
import { UpdatesCard } from "./UpdatesCard";
import { WifiCard } from "./WifiCard";
import { SleepCard } from "./SleepCard";
import { MusicControls } from "./MusicControls";
import { useSettingsNavigation } from "./SettingsDrafts";

interface Props {
  notify: (text: string, kind?: Notice["kind"]) => void;
  onExpired: () => void;
  canManageKeys: boolean;
}

export function Dashboard({ notify, onExpired, canManageKeys }: Props) {
  const [page, setPage] = useState<Category>("overview");
  const [playbackConfig, setPlaybackConfig] = useState<MusicConfig | undefined>();
  const navigation = useSettingsNavigation();

  const fail = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 401) {
        notify("Your session expired. Please log in again.", "error");
        onExpired();
      } else {
        notify(error instanceof Error ? error.message : "Request failed", "error");
      }
    },
    [notify, onExpired],
  );

  return (
    <div className="settings-layout">
      <nav className="admin-menu" aria-label="Administration">
        {categories.map(([id, label]) => <button key={id} type="button"
          className={page === id ? "" : "ghost"} aria-current={page === id ? "page" : undefined}
          aria-controls={`${id}-settings`}
          onClick={() => {
            if (page === id) return;
            if (navigation) navigation.navigate(() => setPage(id));
            else setPage(id);
          }}>{label}</button>)}
      </nav>
      <SettingsSections key={navigation?.revision} notify={notify} fail={fail}
        canManageKeys={canManageKeys} page={page} playbackConfig={playbackConfig} />
      <MusicControls fail={fail} onEnabledChange={setPlaybackConfig} />
    </div>
  );
}

const categories = [
  ["overview", "Overview"], ["display", "Display & carousel"], ["audio", "Audio & music"],
  ["integrations", "Integrations"], ["network", "Network"], ["maintenance", "Maintenance"],
] as const;
type Category = (typeof categories)[number][0];

function SettingsSections({ notify, fail, canManageKeys, page, playbackConfig }: {
  notify: Props["notify"];
  fail: (error: unknown) => void;
  canManageKeys: boolean;
  page: Category;
  playbackConfig?: MusicConfig;
}) {
  const api = useDeviceApi();
  const [status, setStatus] = useState<Status | null>(null);
  const [network, setNetwork] = useState<NetworkStatus | null>(null);
  const [networkFailed, setNetworkFailed] = useState(false);
  const [plexConfigured, setPlexConfigured] = useState(false);
  const refreshNetwork = useCallback(async () => {
    try {
      setNetwork(await api.network());
      setNetworkFailed(false);
    } catch (error) {
      setNetwork(null);
      setNetworkFailed(true);
      fail(error);
    }
  }, [fail]);

  useEffect(() => {
    api.status().then(setStatus).catch(fail);
    void refreshNetwork();
    const timer = window.setInterval(() => void refreshNetwork(), 15000);
    return () => window.clearInterval(timer);
  }, [fail, refreshNetwork]);

  return (
    <div className="settings-content">
      <section id="overview-settings" aria-label="Overview" hidden={page !== "overview"} className="grid">
      <StatusCard status={status} network={network} networkFailed={networkFailed} />
      </section>
      <section id="display-settings" aria-label="Display and carousel" hidden={page !== "display"} className="grid">
      <CollapsibleCard title="Display">
        <DisplayCard notify={notify} fail={fail} />
      </CollapsibleCard>
      <CollapsibleCard title="Carousel">
        <PlaylistCard notify={notify} fail={fail} active={page === "display"} />
      </CollapsibleCard>
      <CollapsibleCard title="Sleep schedule">
        <SleepCard notify={notify} fail={fail} />
      </CollapsibleCard>
      </section>
      <section id="audio-settings" aria-label="Audio and music" hidden={page !== "audio"} className="grid">
      <CollapsibleCard title="Bluetooth speaker">
        <BluetoothCard notify={notify} fail={fail} active={page === "audio"} />
      </CollapsibleCard>
      <CollapsibleCard title="Background music">
        <MusicCard configured={plexConfigured} notify={notify} fail={fail}
          playbackConfig={playbackConfig} />
      </CollapsibleCard>
      </section>
      <section id="integrations-settings" aria-label="Integrations" hidden={page !== "integrations"} className="grid">
      <CollapsibleCard title="Plex">
        <PlexCard notify={notify} fail={fail} onConfiguredChange={setPlexConfigured} />
      </CollapsibleCard>
      <CollapsibleCard title="National Rail">
        <RailDataCard notify={notify} fail={fail} />
      </CollapsibleCard>
      <CollapsibleCard title="Weather">
        <WeatherCard notify={notify} fail={fail} />
      </CollapsibleCard>
      </section>
      <section id="network-settings" aria-label="Network" hidden={page !== "network"} className="grid">
      <CollapsibleCard title="Hostname">
        <HostnameCard current={status?.hostname ?? null} notify={notify} fail={fail} />
      </CollapsibleCard>
      <CollapsibleCard title="Wi-Fi">
        <WifiCard network={network} notify={notify} fail={fail} refresh={refreshNetwork} />
      </CollapsibleCard>
      </section>
      <section id="maintenance-settings" aria-label="Maintenance" hidden={page !== "maintenance"} className="grid">
      <CollapsibleCard title="Updates">
        <UpdatesCard notify={notify} fail={fail} />
      </CollapsibleCard>
      {canManageKeys ? (
        <CollapsibleCard title="Manager access">
          <ManagerKeysCard notify={notify} fail={fail} />
        </CollapsibleCard>
      ) : (
        <CollapsibleCard title="Manager access">
          <section className="card">
            <h2>Manager access</h2>
            <p className="muted">Signed in through the display manager. Manager access cannot create, list or revoke API keys.
              Those operations require an administrator-password session on the device.</p>
          </section>
        </CollapsibleCard>
      )}
      <CollapsibleCard title="SSH keys">
        <DebugKeysCard notify={notify} fail={fail} />
      </CollapsibleCard>
      </section>
    </div>
  );
}
