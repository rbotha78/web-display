import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { StrictMode } from "react";
import { sleepDays } from "./api";

type Handler = (init: RequestInit) => { status?: number; body: unknown };

function mockFetch(routes: Record<string, Handler>) {
  routes = {
    "GET /api/sleep": () => ({ body: {
      days: Object.fromEntries(sleepDays.map((day) => [day, { enabled: false, start: "22:00", end: "07:00" }])),
      sleeping: false, scheduled_sleep: false, wake_until: null,
      device_time: "2026-11-07T22:00:00+00:00", timezone: "GMT",
    } }),
    "GET /api/audio/outputs": () => ({ body: { items: [
      { id: "alsa/hdmi:CARD=vc4hdmi,DEV=0", label: "HDMI" },
      { id: "alsa/plughw:CARD=Headphones,DEV=0", label: "3.5 mm headphones" },
    ] } }),
    "GET /api/weather/config": () => ({
      body: { city: "St Albans", country: "GB", configured: false },
    }),
    "GET /api/playlist": () => ({ body: { enabled: false, scenes: [] } }),
    "GET /api/plex/config": () => ({
      body: { server_url: "", configured: false, default_bitrate_kbps: 4000 },
    }),
    "GET /api/plex/music": () => ({
      body: { enabled: false, station_key: "", volume: 30,
        status: { state: "disabled", title: "", error: "" } },
    }),
    "GET /api/plex/stations": () => ({ body: { items: [] } }),
    "GET /api/raildata/config": () => ({
      body: { board_configured: false, details_configured: false, refresh_seconds: 60 },
    }),
    ...routes,
  };
  const calls: { path: string; init: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit = {}) => {
      calls.push({ path, init });
      const handler = routes[`${init.method ?? "GET"} ${path}`];
      const result = handler ? handler(init) : { status: 404, body: { error: "not found" } };
      return {
        ok: (result.status ?? 200) < 400,
        status: result.status ?? 200,
        json: async () => result.body,
      } as Response;
    }),
  );
  return calls;
}

const unauthorised = { status: 401, body: { error: "login required" } };

async function openSettings(category: "Display & carousel" | "Network" | "Maintenance") {
  const button = await screen.findByRole("button", { name: category });
  await act(async () => { fireEvent.click(button); });
}

beforeEach(() => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

test("exchanges a manager link once, clears the fragment and limits key management", async () => {
  window.location.hash = "#admin-login=one-time-secret";
  const calls = mockFetch(dashboardRoutes({
    "POST /api/admin-login": () => ({ body: { csrf: "delegated", can_manage_keys: false } }),
    "PUT /api/config": () => ({ body: { url: "", auto_ap: false } }),
  }));
  render(<StrictMode><App /></StrictMode>);
  await openSettings("Display & carousel");
  await waitFor(() => expect((screen.getByLabelText("Web page URL") as HTMLInputElement).value).toBe("https://example.com"));
  fireEvent.click(await screen.findByText("Save settings"));
  await screen.findByText(/Settings saved/);
  expect(window.location.hash).toBe("");
  const logins = calls.filter((call) => call.path === "/api/admin-login");
  expect(logins).toHaveLength(1);
  expect(JSON.parse(logins[0].init.body as string)).toEqual({ token: "one-time-secret" });
  expect(calls.some((call) => call.path === "/api/keys")).toBe(false);
  const save = calls.find((call) => call.init.method === "PUT")!;
  expect((save.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("delegated");
  await openSettings("Maintenance");
  expect(screen.getByText(/Signed in through the display manager/)).toBeTruthy();
});

test("reports an expired manager link and allows password login", async () => {
  window.location.hash = "#admin-login=expired";
  mockFetch({
    "POST /api/admin-login": () => ({ status: 401, body: { error: "Login link expired" } }),
    "GET /health": () => ({ body: { paired: true } }),
  });
  render(<App />);
  expect(await screen.findByText("Login link expired")).toBeTruthy();
  expect(await screen.findByLabelText("Administrator password")).toBeTruthy();
  expect(window.location.hash).toBe("");
});

test("shows pairing when the device is unpaired", async () => {
  mockFetch({
    "GET /api/session": () => unauthorised,
    "GET /health": () => ({ body: { status: "ok", paired: false } }),
  });
  render(<App />);
  expect(await screen.findByText("First-use pairing")).toBeTruthy();
});

test("shows login when paired, and sends credentials", async () => {
  const calls = mockFetch({
    "GET /api/session": () => unauthorised,
    "GET /health": () => ({ body: { status: "ok", paired: true } }),
    "POST /api/login": () => ({ status: 401, body: { error: "Invalid password" } }),
  });
  render(<App />);
  const password = await screen.findByLabelText("Administrator password");
  fireEvent.change(password, { target: { value: "wrong password!" } });
  fireEvent.click(screen.getByText("Log in"));
  expect(await screen.findByText("Invalid password")).toBeTruthy();
  const login = calls.find((call) => call.path === "/api/login")!;
  expect(JSON.parse(login.init.body as string)).toEqual({ password: "wrong password!" });
});

test("dashboard loads settings and saves them with the CSRF token", async () => {
  const calls = mockFetch({
    "GET /api/session": () => ({ body: { csrf: "token-1" } }),
    "GET /api/status": () => ({
      body: { hostname: "web-display", addresses: ["192.168.0.250"], paired: true },
    }),
    "GET /api/network": () => ({
      body: {
        internet: { online: true, reachable_endpoints: 3, total_endpoints: 3 },
        website: { host: "example.com", reachable: true },
        default_route: "eth0",
        wifi: { country: "GB", saved_network: false, devices: [] },
      },
    }),
    "GET /api/config": () => ({ body: { url: "https://example.com", auto_ap: false } }),
    "PUT /api/config": () => ({ body: { url: "https://example.com", auto_ap: true, safe_area_percent: 8,
      audio_output: "alsa/plughw:CARD=Headphones,DEV=0", audio_volume: 65, audio_normalize: false } }),
  });
  render(<App />);
  await openSettings("Display & carousel");
  const url = (await screen.findByLabelText("Web page URL")) as HTMLInputElement;
  await waitFor(() => expect(url.value).toBe("https://example.com"));
  expect(await screen.findByText("Online (3/3)")).toBeTruthy();

  const checkbox = screen.getByLabelText(/Start the setup access point automatically/) as HTMLInputElement;
  expect(checkbox.checked).toBe(false);
  const safeArea = screen.getByLabelText("Overscan safe area (% each edge)") as HTMLInputElement;
  expect(safeArea.value).toBe("5");
  fireEvent.change(safeArea, { target: { value: "8" } });
  const audio = screen.getByLabelText("Audio output") as HTMLSelectElement;
  await waitFor(() => expect(audio.disabled).toBe(false));
  fireEvent.change(audio, { target: { value: "alsa/plughw:CARD=Headphones,DEV=0" } });
  fireEvent.change(screen.getByLabelText("Display volume"), { target: { value: "65" } });
  fireEvent.click(screen.getByLabelText("Normalize background music loudness"));
  const check = screen.getByLabelText("Offline means") as HTMLSelectElement;
  expect(check.value).toBe("gateway");
  fireEvent.change(check, { target: { value: "internet" } });
  fireEvent.click(checkbox);
  fireEvent.click(screen.getByText("Save settings"));
  expect(await screen.findByText(/Settings saved/)).toBeTruthy();
  expect(safeArea.value).toBe("8");
  expect(audio.value).toBe("alsa/plughw:CARD=Headphones,DEV=0");

  const save = calls.find((call) => call.init.method === "PUT")!;
  expect(JSON.parse(save.init.body as string)).toEqual({
    url: "https://example.com",
    auto_ap: true,
    ap_check: "internet",
    safe_area_percent: 8,
    audio_output: "alsa/plughw:CARD=Headphones,DEV=0",
    audio_volume: 65,
    audio_normalize: false,
  });
  expect((save.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("token-1");
});

test("renaming the device posts the validated hostname", async () => {
  const calls = mockFetch({
    "GET /api/session": () => ({ body: { csrf: "token-1" } }),
    "GET /api/status": () => ({
      body: { hostname: "web-display", addresses: [], paired: true },
    }),
    "GET /api/network": () => ({
      body: {
        internet: { online: true, reachable_endpoints: 3, total_endpoints: 3 },
        website: { reachable: true },
        default_route: "eth0",
        wifi: {},
      },
    }),
    "GET /api/config": () => ({ body: { url: "https://example.com", auto_ap: false } }),
    "POST /api/hostname": () => ({ status: 202, body: { hostname: "lobby", changed: true } }),
  });
  render(<App />);
  await openSettings("Network");
  const input = (await screen.findByLabelText("Device hostname")) as HTMLInputElement;
  await waitFor(() => expect(input.value).toBe("web-display"));
  fireEvent.change(input, { target: { value: "Lobby" } });
  fireEvent.click(screen.getByText("Save hostname"));
  expect(await screen.findByText(/lobby\.local:8443/)).toBeTruthy();
  const post = calls.find((call) => call.path === "/api/hostname")!;
  expect(JSON.parse(post.init.body as string)).toEqual({ hostname: "lobby" });
});

const updateStatus = {
  base_version: "0.5.0",
  running_version: "0.5.0",
  installed_version: "0.5.0",
  previous_version: null,
  pending: null,
  failed: [],
  repository: "rbotha78/web-display",
};

function dashboardRoutes(extra: Record<string, Handler>): Record<string, Handler> {
  return {
    "GET /api/session": () => ({ body: { csrf: "token-1" } }),
    "GET /api/status": () => ({ body: { hostname: "web-display", addresses: [], paired: true } }),
    "GET /api/network": () => ({
      body: {
        internet: { online: true, reachable_endpoints: 3, total_endpoints: 3 },
        website: { reachable: true },
        default_route: "eth0",
        wifi: {},
      },
    }),
    "GET /api/config": () => ({ body: { url: "https://example.com", auto_ap: false } }),
    "GET /api/update/status": () => ({ body: updateStatus }),
    ...extra,
  };
}

test("shows unavailable rather than checking when network status fails", async () => {
  mockFetch(dashboardRoutes({
    "GET /api/network": () => ({ status: 503, body: { error: "Network status unavailable" } }),
  }));
  render(<App />);
  expect(await screen.findAllByText("Unavailable")).toHaveLength(2);
  expect(screen.getByText("Network status unavailable")).toBeTruthy();
});

test("category navigation preserves drafts until the user explicitly discards them", async () => {
  const calls = mockFetch(dashboardRoutes({}));
  render(<App />);
  await screen.findByRole("region", { name: "Overview" });
  fireEvent.click(screen.getByRole("button", { name: "Display & carousel" }));
  const url = await screen.findByLabelText("Web page URL") as HTMLInputElement;
  await waitFor(() => expect(url.value).toBe("https://example.com"));
  fireEvent.change(url, { target: { value: "https://draft.example" } });
  fireEvent.click(screen.getByRole("button", { name: "Network" }));
  const dialog = screen.getByRole("dialog", { name: "Unsaved changes" });
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Stay and review" }));
  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(url.value).toBe("https://draft.example");
  fireEvent.click(screen.getByRole("button", { name: "Network" }));
  fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  expect(screen.getByRole("region", { name: "Network" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Display & carousel" }));
  await waitFor(() => expect((screen.getByLabelText("Web page URL") as HTMLInputElement).value).toBe("https://example.com"));
  expect(calls.some((call) => call.init.method === "PUT")).toBe(false);
});

test("a failed save keeps the draft and continues to guard navigation", async () => {
  mockFetch(dashboardRoutes({
    "PUT /api/config": () => ({ status: 500, body: { error: "Save failed" } }),
  }));
  render(<App />);
  await openSettings("Display & carousel");
  const url = await screen.findByLabelText("Web page URL") as HTMLInputElement;
  await waitFor(() => expect(url.value).toBe("https://example.com"));
  fireEvent.change(url, { target: { value: "https://draft.example" } });
  fireEvent.click(screen.getByText("Save settings"));
  expect(await screen.findByText("Save failed")).toBeTruthy();
  expect(url.value).toBe("https://draft.example");
  fireEvent.click(screen.getByRole("button", { name: "Network" }));
  expect(screen.getByRole("dialog", { name: "Unsaved changes" })).toBeTruthy();
});

test("in-flight saves cannot be discarded and their inputs cannot be changed", async () => {
  mockFetch(dashboardRoutes({}));
  const originalFetch = globalThis.fetch;
  let finish!: (response: Response) => void;
  vi.stubGlobal("fetch", vi.fn((path: string, init?: RequestInit) => {
    if (path === "/api/config" && init?.method === "PUT") {
      return new Promise<Response>((resolve) => { finish = resolve; });
    }
    return originalFetch(path, init);
  }));
  render(<App />);
  await openSettings("Display & carousel");
  const url = await screen.findByLabelText("Web page URL") as HTMLInputElement;
  await waitFor(() => expect(url.value).toBe("https://example.com"));
  fireEvent.change(url, { target: { value: "https://draft.example" } });
  fireEvent.click(screen.getByText("Save settings"));
  expect(url.disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Network" }));
  expect((screen.getByRole("button", { name: "Discard changes" }) as HTMLButtonElement).disabled).toBe(true);
  await act(async () => finish({
    ok: true, status: 200, json: async () => ({ url: "https://draft.example", auto_ap: false }),
  } as Response));
  expect((screen.getByRole("button", { name: "Continue" }) as HTMLButtonElement).disabled).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(screen.getByRole("region", { name: "Network" })).toBeTruthy();
});

test("checking for updates offers and installs a newer release", async () => {
  let installedVersion = "0.5.0";
  const calls = mockFetch(
    dashboardRoutes({
      "GET /api/update/status": () => ({
        body: { ...updateStatus, installed_version: installedVersion },
      }),
      "POST /api/update/check": () => ({
        body: { available: true, latest: { version: "0.5.1", size: 2 * 1024 * 1024 } },
      }),
      "POST /api/update/install": () => {
        installedVersion = "0.5.1";
        return { body: { ok: true, version: "0.5.1", restart_required: true } };
      },
    }),
  );
  render(<App />);
  await openSettings("Maintenance");
  fireEvent.click(await screen.findByText("Check for updates"));
  expect(await screen.findByText(/Version 0\.5\.1 is available \(2\.0 MB\)/)).toBeTruthy();
  fireEvent.click(screen.getByText("Install update"));
  expect(await screen.findByText(/Update 0\.5\.1 installed/)).toBeTruthy();
  expect(await screen.findByText("Restart now")).toBeTruthy();
  const install = calls.find((call) => call.path === "/api/update/install")!;
  expect((install.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("token-1");
});

test("shows when no newer update exists", async () => {
  mockFetch(
    dashboardRoutes({
      "POST /api/update/check": () => ({ body: { available: false, latest: null } }),
    }),
  );
  render(<App />);
  await openSettings("Maintenance");
  fireEvent.click(await screen.findByText("Check for updates"));
  expect(await screen.findByText("No newer update is available.")).toBeTruthy();
  expect(screen.queryByText("Install update")).toBeNull();
});

test("uploading an update file sends the raw bytes with the CSRF token", async () => {
  const calls = mockFetch(
    dashboardRoutes({
      "POST /api/update/upload": () => ({
        body: { ok: true, version: "0.5.2", restart_required: true },
      }),
    }),
  );
  render(<App />);
  await openSettings("Maintenance");
  const input = (await screen.findByLabelText("Signed update file")) as HTMLInputElement;
  const file = new File(["bundle"], "web-display-update-0.5.2.wdupdate");
  fireEvent.change(input, { target: { files: [file] } });
  fireEvent.click(screen.getByText("Upload and install"));
  expect(await screen.findByText(/Update 0\.5\.2 installed/)).toBeTruthy();
  const upload = calls.find((call) => call.path === "/api/update/upload")!;
  expect(upload.init.body).toBe(file);
  expect((upload.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("token-1");
});

test("a rejected update shows the device's reason", async () => {
  mockFetch(
    dashboardRoutes({
      "POST /api/update/upload": () => ({
        status: 400,
        body: { error: "Signature verification failed" },
      }),
    }),
  );
  render(<App />);
  await openSettings("Maintenance");
  const input = (await screen.findByLabelText("Signed update file")) as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File(["x"], "bad.wdupdate")] } });
  fireEvent.click(screen.getByText("Upload and install"));
  expect(await screen.findByText("Signature verification failed")).toBeTruthy();
});

test("an installed but not yet running update asks for a restart", async () => {
  mockFetch(
    dashboardRoutes({
      "GET /api/update/status": () => ({
        body: {
          ...updateStatus,
          installed_version: "0.5.1",
          pending: { version: "0.5.1", previous: null, attempts: 0 },
        },
      }),
    }),
  );
  render(<App />);
  await openSettings("Maintenance");
  expect(await screen.findByText(/Version 0\.5\.1 is installed and starts after a restart/)).toBeTruthy();
  expect(screen.getByText("Restart now")).toBeTruthy();
});

test("lists and revokes manager keys", async () => {
  let keys = [
    { id: "k1", name: "Web Display Manager", created: 1791731873 },
    { id: "k2", name: "Web Display Manager", created: 1791731900 },
  ];
  const calls = mockFetch({
    "GET /api/session": () => ({ body: { csrf: "t" } }),
    "GET /health": () => ({ body: { paired: true } }),
    "GET /api/keys": () => ({ body: { keys } }),
    "DELETE /api/keys/k1": () => {
      keys = keys.filter((k) => k.id !== "k1");
      return { body: { ok: true } };
    },
  });
  render(<App />);
  await openSettings("Maintenance");
  const revokes = await screen.findAllByText("Revoke");
  expect(revokes).toHaveLength(2);
  fireEvent.click(revokes[0]);
  await waitFor(() => expect(screen.getAllByText("Revoke")).toHaveLength(1));
  expect(calls.some((c) => c.path === "/api/keys/k1" && c.init.method === "DELETE")).toBe(true);
});

const sshKey = {
  id: "aaaaaaaaaaaa",
  type: "ssh-ed25519",
  comment: "laptop",
  fingerprint: "SHA256:abc",
};

test("development devices list, add and remove SSH keys", async () => {
  let keys = [sshKey];
  const calls = mockFetch(
    dashboardRoutes({
      "GET /api/debug-keys": () => ({ body: { enabled: true, keys } }),
      "POST /api/debug-keys": () => {
        keys = [...keys, { ...sshKey, id: "bbbbbbbbbbbb", comment: "desk" }];
        return { status: 201, body: { enabled: true, keys } };
      },
      "DELETE /api/debug-keys/aaaaaaaaaaaa": () => {
        keys = keys.filter((k) => k.id !== "aaaaaaaaaaaa");
        return { body: { enabled: true, keys } };
      },
    }),
  );
  render(<App />);
  await openSettings("Maintenance");
  expect(await screen.findByText("laptop")).toBeTruthy();

  fireEvent.change(screen.getByLabelText("Public key"), {
    target: { value: "ssh-ed25519 AAAAC3 desk" },
  });
  fireEvent.click(screen.getByText("Add key"));
  expect(await screen.findByText("desk")).toBeTruthy();
  const add = calls.find((call) => call.path === "/api/debug-keys" && call.init.method === "POST")!;
  expect(JSON.parse(add.init.body as string)).toEqual({ key: "ssh-ed25519 AAAAC3 desk" });
  expect((add.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("token-1");

  fireEvent.click(screen.getAllByText("Remove")[0]);
  await waitFor(() => expect(screen.queryByText("laptop")).toBeNull());
});

test("hides the SSH key card on release firmware", async () => {
  mockFetch(
    dashboardRoutes({
      "GET /api/debug-keys": () => ({ body: { enabled: false, keys: [] } }),
    }),
  );
  render(<App />);
  await openSettings("Maintenance");
  await screen.findByText("Check for updates");
  expect(screen.queryByText("Development SSH keys")).toBeNull();
});
