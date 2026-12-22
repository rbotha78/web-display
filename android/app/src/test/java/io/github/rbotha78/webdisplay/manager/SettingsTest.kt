package io.github.rbotha78.webdisplay.manager

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class SettingsTest {
    private fun scene(kind: String, id: String = kind, change: (Scene) -> Scene = { it }) =
        change(SettingsRules.newScene(kind, id))

    @Test
    fun networkOverviewDistinguishesLoadingErrorsAndConnectivity() {
        val network = NetworkInfo(true, "eth0", "GB", false, false, "", emptyList())
        assertEquals("Checking", networkOverview(Section()))
        assertEquals("Unavailable", networkOverview(Section(error = "Failed")))
        assertEquals("Online", networkOverview(Section(server = network)))
        assertEquals("Offline", networkOverview(Section(server = network.copy(internetOnline = false))))
    }

    @Test
    fun playlistValidationMirrorsDeviceRules() {
        val web = scene("web") { it.copy(url = "https://example.com") }
        assertNull(SettingsRules.playlistProblem(Playlist(true, listOf(web))))
        assertTrue(SettingsRules.playlistProblem(Playlist(true, listOf(web, web.copy(title = "Copy"))))!!.contains("unique"))
        assertTrue(SettingsRules.playlistProblem(Playlist(true, listOf(web.copy(enabled = false))))!!.contains("Enable at least one"))
        assertNull(SettingsRules.playlistProblem(Playlist(false, listOf(web.copy(enabled = false)))))
        assertNotNull(SettingsRules.sceneProblem(web.copy(duration = "")))
        assertNotNull(SettingsRules.sceneProblem(web.copy(duration = "4")))
        assertNotNull(SettingsRules.sceneProblem(web.copy(url = "https://user:pw@example.com")))
        assertNotNull(SettingsRules.sceneProblem(web.copy(url = "ftp://example.com")))
        assertNull(SettingsRules.sceneProblem(scene("video") { it.copy(url = "https://example.com/a.mp4", duration = "") }))
        assertNotNull(SettingsRules.sceneProblem(scene("video") { SettingsRules.withSource(it, "plex") }))
        assertNull(SettingsRules.sceneProblem(scene("video") { SettingsRules.withSource(it, "plex").copy(plexRatingKey = "123") }))
        assertNotNull(SettingsRules.sceneProblem(scene("video") {
            SettingsRules.withSource(it, "plex").copy(plexRatingKey = "123", plexBitrate = "100")
        }))
        assertNotNull(SettingsRules.sceneProblem(scene("train")))
        assertNull(SettingsRules.sceneProblem(scene("train") { it.copy(stationCrs = "pad") }))
        assertNotNull(SettingsRules.sceneProblem(scene("train") { it.copy(stationCrs = "PAD", destinationCrs = "R") }))
        val tooMany = Playlist(false, (1..31).map { scene("weather", "w$it") })
        assertNotNull(SettingsRules.playlistProblem(tooMany))
    }

    @Test
    fun playlistPayloadNormalisesKindsAndPreservesUnknownFields() {
        val source = JSONObject().put("enabled", true).put("scenes", JSONArray()
            .put(JSONObject().put("id", "v").put("kind", "video").put("duration", JSONObject.NULL).put("source", "plex")
                .put("plex_rating_key", "42").put("plex_bitrate_kbps", 4000).put("future_field", "kept"))
            .put(JSONObject().put("id", "t").put("kind", "train").put("duration", 120).put("station_crs", "PAD")))
        val playlist = SettingsRules.parsePlaylist(source)
        val edited = playlist.copy(scenes = playlist.scenes.map {
            if (it.kind == "train") it.copy(stationCrs = "rdg", showWeather = true) else it
        })
        val payload = SettingsRules.playlistPayload(edited).getJSONArray("scenes")
        val video = payload.getJSONObject(0)
        assertTrue(video.isNull("duration"))
        assertEquals("kept", video.getString("future_field"))
        assertEquals("", video.getString("url"))
        assertEquals(4000, video.getInt("plex_bitrate_kbps"))
        val train = payload.getJSONObject(1)
        assertEquals("RDG", train.getString("station_crs"))
        assertTrue(train.getBoolean("show_previous_departure"))
        assertFalse(train.getBoolean("show_weather"))
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.playlistPayload(edited.copy(scenes = edited.scenes.map { it.copy(id = "same") }))
        }
    }

    @Test
    fun invalidResponsesFailInsteadOfBecomingEmptyDrafts() {
        assertThrows(DeviceRequestException::class.java) { SettingsRules.parsePlaylist(JSONObject().put("enabled", true)) }
        assertThrows(DeviceRequestException::class.java) { SettingsRules.parseSleep(JSONObject().put("days", JSONObject())) }
    }

    @Test
    fun secretsAreWriteOnlyAndClearsAreExplicit() {
        val plex = PlexSettings("http://plex:32400", configured = true, defaultBitrate = 4000)
        val keep = SettingsRules.plexPayload(PlexDraft("http://plex:32400/", "4000"), plex)
        assertFalse(keep.has("token"))
        assertEquals("http://plex:32400", keep.getString("server_url"))
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.plexPayload(PlexDraft("http://plex:32400", "4000"), plex.copy(configured = false))
        }
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.plexPayload(PlexDraft("http://plex:32400/web", "4000", "t"), plex)
        }
        val rail = SettingsRules.railPayload(RailDraft("", "details", "60"))
        assertFalse(rail.has("api_key"))
        assertEquals("details", rail.getString("service_details_api_key"))
        assertFalse(rail.has("clear_key"))
        assertFalse(SettingsRules.weatherPayload(WeatherDraft("London", "gb")).has("api_key"))
        assertFalse(PlexDraft("u", "1", "secret-token").toString().contains("secret-token"))
        assertFalse(WifiDraft("GB", "Home", "password1").toString().contains("password1"))
    }

    @Test
    fun bluetoothStatusAndScanParsingValidateDeviceResponses() {
        val status = SettingsRules.parseBluetooth(JSONObject()
            .put("supported", true).put("adapter", JSONObject.NULL).put("address", "AA:BB:CC:DD:EE:01")
            .put("name", "Living room speaker").put("enabled", true).put("delay_ms", -250)
            .put("connected", true).put("active", true))
        assertEquals("Living room speaker", status.name)
        assertNull(status.adapter)
        assertEquals(-250, status.delayMs)
        assertTrue(status.active)

        val devices = SettingsRules.parseBluetoothScan(JSONObject().put("items", JSONArray()
            .put(JSONObject().put("address", "AA:BB:CC:DD:EE:01").put("name", "Speaker")
                .put("paired", true).put("connected", false).put("audio", true))
            .put(JSONObject().put("address", "AA:BB:CC:DD:EE:02").put("name", "Keyboard")
                .put("paired", false).put("connected", false).put("audio", false))))
        assertEquals(2, devices.size)
        assertTrue(devices.first().audio)
        assertTrue(devices.first().paired)
        assertFalse(devices.last().audio)

        assertThrows(DeviceRequestException::class.java) {
            SettingsRules.parseBluetooth(JSONObject().put("supported", true).put("adapter", false)
                .put("address", "").put("name", "").put("enabled", false).put("delay_ms", 1001)
                .put("connected", false).put("active", false))
        }
        assertThrows(DeviceRequestException::class.java) {
            SettingsRules.parseBluetoothScan(JSONObject().put("items", JSONArray().put(JSONObject().put("address", "AA"))))
        }
    }

    @Test
    fun bluetoothRequestsContainOnlyRequestedValuesAndValidateDelay() {
        assertEquals(setOf("enabled"), SettingsRules.bluetoothEnabledPayload(true).keys().asSequence().toSet())
        assertTrue(SettingsRules.bluetoothEnabledPayload(true).getBoolean("enabled"))
        assertEquals(-1000, SettingsRules.bluetoothDelayPayload(" -1000 ").getInt("delay_ms"))
        assertEquals(1000, SettingsRules.bluetoothDelayPayload("1000").getInt("delay_ms"))
        assertEquals(setOf("address", "name"), SettingsRules.bluetoothPairPayload("AA:BB", "Speaker")
            .keys().asSequence().toSet())
        assertThrows(IllegalArgumentException::class.java) { SettingsRules.bluetoothDelayPayload("1001") }
        assertThrows(IllegalArgumentException::class.java) { SettingsRules.bluetoothDelayPayload("-1001") }
        assertThrows(IllegalArgumentException::class.java) { SettingsRules.bluetoothDelayPayload("1.5") }
        assertThrows(IllegalArgumentException::class.java) { SettingsRules.bluetoothPairPayload("", "Speaker") }
    }

    @Test
    fun displayPayloadSendsOnlyChangedFields() {
        val server = DisplayConfig("https://a.example", false, 2, "hdmi")
        val body = SettingsRules.displayPayload(SettingsRules.displayDraft(server).copy(safeArea = "5"), server)
        assertEquals(setOf("safe_area_percent"), body.keys().asSequence().toSet())
        val check = SettingsRules.displayPayload(SettingsRules.displayDraft(server).copy(apCheck = "internet"), server)
        assertEquals("internet", check.getString("ap_check"))
        val audio = SettingsRules.displayPayload(
            SettingsRules.displayDraft(server).copy(audioVolume = 65, audioNormalize = false), server,
        )
        assertEquals(setOf("audio_volume", "audio_normalize"), audio.keys().asSequence().toSet())
        assertEquals(65, audio.getInt("audio_volume"))
        assertFalse(audio.getBoolean("audio_normalize"))
        assertThrows(IllegalArgumentException::class.java) { SettingsRules.displayPayload(SettingsRules.displayDraft(server), server) }
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.displayPayload(SettingsRules.displayDraft(server).copy(safeArea = "11"), server)
        }
    }

    @Test
    fun musicMixAndLikePayloadsFollowDeviceFormats() {
        val items = listOf(MusicBrowseItem("1", "A", "artist", ""), MusicBrowseItem("2", "B", "artist", ""))
        val key = SettingsRules.mixKey("artist", items)
        assertEquals("mix:artist:1,2", key)
        assertEquals("artist", SettingsRules.mixKind(key))
        assertTrue(SettingsRules.validMusicSource(key))
        assertThrows(IllegalArgumentException::class.java) { SettingsRules.musicPayload(MusicDraft(true, "")) }
        val status = MusicStatus("playing", "Song", "", false, "99", false)
        assertEquals("99", SettingsRules.likePayload(status).getString("rating_key"))
        assertThrows(IllegalArgumentException::class.java) { SettingsRules.likePayload(status.copy(ratingKey = "")) }
    }

    @Test
    fun smartPlaylistPayloadSupportsUnratedAndMinimumRatings() {
        val unrated = SettingsRules.smartPlaylistPayload("3", "", "", "", "unrated")
        assertEquals("unrated", unrated.getString("rating"))
        val rated = SettingsRules.smartPlaylistPayload("3", "", "", "", "4", title = "Favourites")
        assertEquals("4", rated.getString("rating"))
        assertEquals("Favourites", rated.getString("title"))
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.smartPlaylistPayload("3", "", "", "", "")
        }
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.smartPlaylistPayload("3", "", "", "", "6")
        }
        val unheard = SettingsRules.smartPlaylistPayload(
            "3", "", "", "", "", "lte", "0", "Never heard"
        )
        assertEquals("lte", unheard.getString("play_comparison"))
        assertEquals("0", unheard.getString("play_count"))
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.smartPlaylistPayload("3", "", "", "", "", "gt", "")
        }
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.smartPlaylistPayload("3", "", "", "", "", "lte", "-1")
        }
    }

    @Test
    fun parsesNowPlayingArtistAndSavedWifiSsid() {
        val music = musicJson().put("status", JSONObject().put("state", "playing").put("title", "Song").put("artist", "Singer"))
        assertEquals("Singer", SettingsRules.parseMusic(music).status.artist)
        val network = SettingsRules.parseNetwork(JSONObject().put("wifi",
            JSONObject().put("saved_network", true).put("saved_ssid", "Home:5G")))
        assertEquals("Home:5G", network.savedSsid)
    }

    private fun musicJson(schedule: Map<String, String>? = null): JSONObject =
        JSONObject().put("enabled", true).put("station_key", "/playlists/1/items").put("volume", 50)
            .put("status", JSONObject().put("state", "playing"))
            .apply {
                if (schedule != null) {
                    put("day_sources", JSONObject(schedule))
                    put("active_day", "saturday")
                    put("active_station_key", schedule.getValue("saturday").ifEmpty { "/playlists/1/items" })
                }
            }

    @Test
    fun musicScheduleParsingHandlesNewAndOldFirmware() {
        val days = SettingsRules.DAYS.associateWith { if (it == "saturday") "mix:artist:1,2" else "" }
        val current = SettingsRules.parseMusic(musicJson(days))
        assertTrue(current.supportsDaySources)
        assertEquals(days, current.daySources)
        assertEquals("saturday", current.activeDay)
        assertEquals("mix:artist:1,2", current.activeStationKey)
        val old = SettingsRules.parseMusic(musicJson())
        assertFalse(old.supportsDaySources)
        assertEquals(SettingsRules.DAYS.associateWith { "" }, old.daySources)
        assertThrows(DeviceRequestException::class.java) {
            SettingsRules.parseMusic(musicJson(days).put("day_sources", JSONObject().put("monday", "")))
        }
    }

    @Test
    fun musicSchedulePayloadValidatesDaysAndSourceKeys() {
        val days = SettingsRules.DAYS.associateWith { if (it == "monday") "/playlists/2/items" else "" }
        val draft = SettingsRules.musicDraft(SettingsRules.parseMusic(musicJson(days)))
        val payload = SettingsRules.musicPayload(draft)
        assertFalse(payload.has("volume"))
        val serialized = payload.getJSONObject("day_sources")
        assertEquals(days, serialized.keys().asSequence().associateWith { serialized.getString(it) })
        assertFalse(SettingsRules.musicPayload(SettingsRules.musicDraft(SettingsRules.parseMusic(musicJson()))).has("day_sources"))
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.musicPayload(draft.copy(daySources = days + ("holiday" to "")))
        }
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.musicPayload(draft.copy(daySources = days - "monday"))
        }
        assertThrows(IllegalArgumentException::class.java) {
            SettingsRules.musicPayload(draft.copy(daySources = days + ("monday" to "invalid")))
        }
    }

    @Test
    fun radioParsesAndSerializesWithoutSearchTagsAndSupportsOldFirmware() {
        val id = "12345678-1234-1234-1234-123456789abc"
        val json = JSONObject().put("id", id).put("name", "Jazz").put("url", "https://example.com/stream")
            .put("favicon", "").put("country", "GB").put("codec", "MP3").put("bitrate", 128).put("tags", "jazz")
        val page = SettingsRules.parseRadioSearch(JSONObject().put("items", JSONArray().put(json)).put("offset", 0).put("more", true))
        val config = musicJson().put("radio_stations", JSONArray().put(json)).put("status", JSONObject().put("source", "radio"))
        val parsed = SettingsRules.parseMusic(config)
        assertEquals("radio", parsed.status.source)
        val draft = SettingsRules.musicDraft(parsed).copy(stationKey = "radio:$id")
        val saved = SettingsRules.musicPayload(draft).getJSONArray("radio_stations").getJSONObject(0)
        assertFalse(saved.has("tags"))
        assertEquals(page.items.first().station, SettingsRules.parseMusic(config.put("radio_stations", JSONArray().put(saved))).radioStations!!.first())
        assertNull(SettingsRules.parseMusic(musicJson()).radioStations)
        assertFalse(SettingsRules.musicPayload(SettingsRules.musicDraft(SettingsRules.parseMusic(musicJson()))).has("radio_stations"))
        assertEquals("/api/radio/search?name=New+Jazz&country=GB&offset=30", SettingsRules.radioSearchPath(" New Jazz ", " ", " GB ", 30))
        assertEquals(1, SettingsRules.mergeRadioResults(page, page.copy(offset = 30)).items.size)
    }

    @Test
    fun radioDraftAddRemoveAndLimit() {
        val station = RadioStation("12345678-1234-1234-1234-123456789abc", "Jazz", "https://example.com", "", "GB", "AAC", 128)
        val blank = MusicDraft(false, "", radioStations = emptyList())
        val added = SettingsRules.addRadioStation(blank, station)
        val key = "radio:${station.id}"
        assertEquals(key, added.stationKey)
        assertEquals(added, SettingsRules.addRadioStation(added, station))
        val scheduled = added.copy(enabled = true, daySources = added.daySources + ("monday" to key) + ("tuesday" to "/playlists/2/items"))
        val removed = SettingsRules.removeRadioStation(scheduled, station.id)
        assertFalse(removed.enabled)
        assertEquals("", removed.stationKey)
        assertEquals("", removed.daySources["monday"])
        assertEquals("/playlists/2/items", removed.daySources["tuesday"])
        val other = scheduled.copy(stationKey = "/playlists/1/items")
        assertTrue(SettingsRules.removeRadioStation(other, station.id).enabled)
        val full = blank.copy(radioStations = (1..50).map { station.copy(id = it.toString()) })
        assertEquals(full, SettingsRules.addRadioStation(full, station))
    }

    // ---------- Session behaviour ----------

    private class FakeBackend : SettingsBackend {
        val responses = mutableMapOf<String, JSONObject>()
        val sent = mutableListOf<Pair<String, JSONObject?>>()
        var gate: CompletableDeferred<Unit>? = null
        var sendGate: CompletableDeferred<Unit>? = null
        override suspend fun identity(id: String) = "AA:BB" to "display"
        override suspend fun fetch(id: String, paths: List<String>, requests: PinnedHttp.RequestScope): Map<String, Result<JSONObject>> {
            gate?.await()
            return paths.associateWith { path ->
                responses[path]?.let { Result.success(JSONObject(it.toString())) }
                    ?: Result.failure(DeviceRequestException("not found", 404))
            }
        }
        override suspend fun send(id: String, method: String, path: String, body: JSONObject?, timeoutMs: Int): JSONObject {
            sent += path to body
            sendGate?.await()
            if (path == "/api/playlist") responses[path] = JSONObject(body.toString())
            return JSONObject(responses.getValue(path).toString())
        }
        override suspend fun installUpdate(id: String) = "1.0"
    }

    private fun playlistJson(enabled: Boolean, url: String) = JSONObject().put("enabled", enabled).put("scenes", JSONArray()
        .put(JSONObject().put("id", "a").put("kind", "web").put("duration", 60).put("url", url)))

    private fun TestScope.openSession(backend: FakeBackend, notices: MutableList<String> = mutableListOf()): SettingsSession {
        val session = SettingsSession(this, backend) { notices += it }
        session.open(DeviceIdentity("d1", "Lobby", "10.0.0.2", 8443, null, "1.0"))
        advanceUntilIdle()
        return session
    }

    @Test
    fun missingEndpointsAreUnsupportedNotEmptySuccess() = runTest {
        val backend = FakeBackend().apply { responses["/api/playlist"] = playlistJson(true, "https://a.example") }
        val session = openSession(backend)
        val state = session.state.value!!
        assertEquals("AA:BB", state.identity.fingerprint)
        assertTrue(state.weather.unsupported)
        assertNull(state.weather.server)
        assertTrue(state.bluetooth.unsupported)
        assertTrue(state.bluetooth.error!!.contains("Update the device"))
        assertNull(state.weather.draft)
        assertEquals(1, state.playlist.draft!!.scenes.size)
        session.close()
    }

    @Test
    fun draftsSurviveRefreshAndConflictsBlockSilentOverwrite() = runTest {
        val backend = FakeBackend().apply { responses["/api/playlist"] = playlistJson(true, "https://a.example") }
        val notices = mutableListOf<String>()
        val session = openSession(backend, notices)
        session.setTab(SettingsTab.DISPLAY)
        session.editScene("a") { it.copy(title = "Mine") }
        backend.responses["/api/playlist"] = playlistJson(true, "https://changed.example")
        session.resume()
        session.setTab(SettingsTab.NETWORK)
        advanceUntilIdle()
        assertEquals("Mine", session.state.value!!.playlist.draft!!.scenes[0].title)

        session.savePlaylist()
        advanceUntilIdle()
        assertTrue(session.state.value!!.playlist.conflict)
        assertTrue(backend.sent.isEmpty())

        session.savePlaylist(force = true)
        advanceUntilIdle()
        val saved = session.state.value!!.playlist
        assertEquals(listOf("/api/playlist"), backend.sent.map { it.first })
        assertFalse(saved.conflict)
        assertEquals("Mine", saved.server!!.scenes[0].title)
        assertFalse(session.state.value!!.dirty(SettingsPart.PLAYLIST))
        session.close()
    }

    @Test
    fun editsMadeDuringSaveRemainUnsaved() = runTest {
        val backend = FakeBackend().apply { responses["/api/playlist"] = playlistJson(true, "https://a.example") }
        val session = openSession(backend)
        session.editScene("a") { it.copy(title = "First") }
        backend.sendGate = CompletableDeferred()
        session.savePlaylist(force = true)
        runCurrent()
        session.editScene("a") { it.copy(title = "Second") }
        backend.sendGate!!.complete(Unit)
        advanceUntilIdle()
        assertEquals("First", session.state.value!!.playlist.server!!.scenes[0].title)
        assertEquals("Second", session.state.value!!.playlist.draft!!.scenes[0].title)
        assertTrue(session.state.value!!.dirty(SettingsPart.PLAYLIST))
        session.close()
    }

    @Test
    fun smartPlaylistDraftSurvivesNavigationAndCanBeDiscarded() = runTest {
        val session = openSession(FakeBackend())
        session.startSmartPlaylist()
        session.editSmartPlaylist { it.copy(library = "1", initialLibrary = "1", title = "My playlist") }
        session.setTab(SettingsTab.NETWORK)
        assertEquals("My playlist", session.state.value!!.smartPlaylist!!.title)
        assertTrue(session.state.value!!.smartPlaylist!!.dirty())
        session.discardSmartPlaylist()
        assertNull(session.state.value!!.smartPlaylist)
        session.close()
    }

    @Test
    fun invalidDraftIsNotSentAndClosingIgnoresLateResults() = runTest {
        val backend = FakeBackend().apply { responses["/api/playlist"] = playlistJson(true, "https://a.example") }
        val session = openSession(backend)
        session.editScene("a") { it.copy(url = "") }
        session.savePlaylist(force = true)
        advanceUntilIdle()
        assertTrue(backend.sent.isEmpty())
        assertNotNull(session.state.value!!.playlist.error)

        backend.gate = CompletableDeferred()
        session.reload()
        session.close()
        backend.gate!!.complete(Unit)
        advanceUntilIdle()
        assertNull(session.state.value)
    }

    @Test
    fun musicScheduleDraftSurvivesRefreshAndDetectsRemoteChanges() = runTest {
        val days = SettingsRules.DAYS.associateWith { "" }
        val backend = FakeBackend().apply { responses["/api/plex/music"] = musicJson(days) }
        val session = openSession(backend)
        session.editMusic { it.copy(daySources = it.daySources + ("monday" to "/playlists/2/items")) }
        assertTrue(session.state.value!!.dirty(SettingsPart.MUSIC))
        backend.responses["/api/plex/music"] = musicJson(days + ("tuesday" to "/playlists/3/items"))
        session.refreshMusic()
        advanceUntilIdle()
        assertEquals("/playlists/2/items", session.state.value!!.music.draft!!.daySources["monday"])
        backend.responses["/api/plex/music/control"] = backend.responses.getValue("/api/plex/music")
        session.musicControl("skip")
        advanceUntilIdle()
        session.saveMusic()
        advanceUntilIdle()
        assertTrue(session.state.value!!.music.conflict)
        assertEquals(listOf("/api/plex/music/control"), backend.sent.map { it.first })
        session.close()
    }

    @Test
    fun wifiPasswordIsClearedFromStateWhenConnecting() = runTest {
        val backend = FakeBackend().apply {
            responses["/api/network"] = JSONObject().put("wifi", JSONObject().put("country", "GB").put("saved_network", false)
                .put("devices", JSONArray())).put("internet", JSONObject().put("online", true))
            responses["/api/wifi/connect"] = JSONObject().put("status", "connected")
        }
        val session = openSession(backend)
        session.editWifi { it.copy(ssid = "Home", password = "password1") }
        session.connectWifi()
        advanceUntilIdle()
        assertEquals("", session.state.value!!.network.draft!!.password)
        assertEquals("password1", backend.sent.single { it.first == "/api/wifi/connect" }.second!!.getString("password"))
        session.close()
    }

    @Test
    fun wifiDraftSurvivesFailedConnectionAndCanBeDiscarded() = runTest {
        val backend = FakeBackend().apply {
            responses["/api/network"] = JSONObject().put("wifi", JSONObject().put("country", "GB")
                .put("saved_network", false).put("devices", JSONArray()))
                .put("internet", JSONObject().put("online", true))
        }
        val session = openSession(backend)
        session.editWifi { it.copy(ssid = "Home", password = "password1") }
        assertTrue(session.state.value!!.dirty(SettingsPart.NETWORK))
        session.connectWifi()
        advanceUntilIdle()
        assertEquals("password1", session.state.value!!.network.draft!!.password)
        assertTrue(session.state.value!!.dirty(SettingsPart.NETWORK))
        session.discard(SettingsPart.NETWORK)
        assertEquals("", session.state.value!!.network.draft!!.password)
        assertFalse(session.state.value!!.dirty(SettingsPart.NETWORK))
        session.close()
    }

    @Test
    fun bluetoothDelayDraftSurvivesRefreshAndOtherActions() = runTest {
        val backend = FakeBackend().apply {
            responses["/api/bluetooth"] = JSONObject().put("supported", true).put("adapter", true)
                .put("address", "AA:BB").put("name", "Speaker").put("enabled", true)
                .put("delay_ms", 0).put("connected", true).put("active", true)
        }
        val session = openSession(backend)
        session.editBluetoothDelay("120")
        session.refreshBluetooth()
        advanceUntilIdle()
        session.setBluetoothEnabled(false)
        advanceUntilIdle()
        assertEquals("120", session.state.value!!.bluetooth.draft)
        assertTrue(session.state.value!!.dirty(SettingsPart.BLUETOOTH))
        session.discard(SettingsPart.BLUETOOTH)
        assertEquals("0", session.state.value!!.bluetooth.draft)
        assertFalse(session.state.value!!.dirty(SettingsPart.BLUETOOTH))
        session.close()
    }
}
