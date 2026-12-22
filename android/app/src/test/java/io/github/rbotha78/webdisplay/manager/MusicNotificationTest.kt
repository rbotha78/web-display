package io.github.rbotha78.webdisplay.manager

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class MusicNotificationTest {
    private fun music(
        enabled: Boolean = true,
        state: String = "playing",
        paused: Boolean = false,
        title: String = "Song",
        artist: String = "Band",
        source: String = "plex",
    ) = MusicSettings(
        enabled = enabled,
        stationKey = "/playlists/1/items",
        volume = 50,
        status = MusicStatus(state, title, "", paused, "12", false, artist, source),
    )

    @Test
    fun selectionPrefersTheCurrentActivePlayerThenAnyActivePlayer() {
        val entries = listOf(
            MusicNotificationEntry("one", "One", music(enabled = false, state = "stopped", title = "")),
            MusicNotificationEntry("two", "Two", music()),
            MusicNotificationEntry("three", "Three", music(paused = true)),
        )
        assertEquals("three", MusicNotificationRules.select(entries, "one")!!.deviceId)
        assertEquals("three", MusicNotificationRules.select(entries, "missing")!!.deviceId)
        assertEquals("three", MusicNotificationRules.select(entries, "three")!!.deviceId)
    }

    @Test
    fun configuredDeviceOverridesOnlyWhenActive() {
        val entries = listOf(
            MusicNotificationEntry("a", "Alpha", music()),
            MusicNotificationEntry("b", "Beta", music()),
            MusicNotificationEntry("c", "Charlie", music(enabled = false, state = "stopped", title = "")),
        )
        assertEquals("b", MusicNotificationRules.select(entries, "b", "c")!!.deviceId)
        assertEquals("a", MusicNotificationRules.select(entries, "b", "a")!!.deviceId)
        assertEquals("b", MusicNotificationRules.select(entries, "b", "missing")!!.deviceId)
        assertEquals("b", MusicNotificationRules.select(entries, "b", null)!!.deviceId)
        val offline = entries.map { if (it.deviceId == "a") it.copy(error = "Offline") else it }
        assertEquals("b", MusicNotificationRules.select(offline, "b", "a")!!.deviceId)
    }

    @Test
    fun unavailablePlayersRemainSelectableWithoutOfferingControls() {
        val entries = listOf(
            MusicNotificationEntry("one", "One", music = music(enabled = false), error = "Offline"),
            MusicNotificationEntry("two", "Two", error = "Trust changed"),
        )
        val selected = MusicNotificationRules.select(entries, "two")
        assertEquals("two", selected!!.deviceId)
        val content = MusicNotificationRules.content(selected)
        assertEquals("Trust changed", content.detail)
        assertNull(content.primaryAction)
        assertFalse(content.canSkip)
        assertFalse(content.canStop)
        assertNull(content.likeRatingKey)
    }

    @Test
    fun usablePlayerReplacesAnUnavailablePreferredPlayer() {
        val entries = listOf(
            MusicNotificationEntry("one", "One", music = music(), error = "Offline"),
            MusicNotificationEntry("two", "Two", music = music(enabled = false)),
        )
        assertEquals("two", MusicNotificationRules.select(entries, "one")!!.deviceId)
    }

    @Test
    fun contentMapsPrimaryActionAndRadioRestrictions() {
        val playing = MusicNotificationRules.content(
            MusicNotificationEntry("one", "Kitchen", music(source = "radio")),
        )
        assertEquals("Song", playing.title)
        assertEquals("Band · Playing", playing.detail)
        assertEquals("pause", playing.primaryAction)
        assertFalse(playing.canSkip)
        assertTrue(playing.canStop)
        assertNull(playing.likeRatingKey)
        assertTrue(playing.requestPromoted)

        val stopped = MusicNotificationRules.content(
            MusicNotificationEntry(
                "one",
                "Kitchen",
                music(enabled = false, state = "stopped", title = "", artist = ""),
            ),
        )
        assertEquals("play", stopped.primaryAction)
        assertEquals("Music stopped", stopped.title)
        assertFalse(stopped.canStop)
        assertNull(stopped.likeRatingKey)
        assertFalse(stopped.requestPromoted)
    }

    @Test
    fun likeActionIsAvailableOnlyForUnlikedPlexTracks() {
        val available = MusicNotificationRules.content(
            MusicNotificationEntry("one", "Kitchen", music()),
        )
        assertEquals("12", available.likeRatingKey)
        assertTrue(available.requestPromoted)

        val liked = MusicSettings(
            enabled = true,
            stationKey = "/playlists/1/items",
            volume = 50,
            status = MusicStatus("playing", "Song", "", false, "12", true, "Band", "plex"),
        )
        assertNull(
            MusicNotificationRules.content(
                MusicNotificationEntry("one", "Kitchen", liked),
            ).likeRatingKey,
        )
    }

    @Test
    fun adaptivePollingBacksOffWhenIdleScreenOffUnreachableOrOffLan() {
        val active = listOf(MusicNotificationEntry("one", "Kitchen", music()))
        val idle = listOf(MusicNotificationEntry("one", "Kitchen", music(enabled = false, state = "stopped", title = "")))
        val offline = listOf(MusicNotificationEntry("one", "Kitchen", error = "Timeout"))

        assertEquals(
            MusicNotificationRules.POLL_ACTIVE_MS,
            MusicNotificationRules.nextPollDelayMs(active, 0, screenInteractive = true, onLocalNetwork = true),
        )
        assertEquals(
            MusicNotificationRules.POLL_SCREEN_OFF_ACTIVE_MS,
            MusicNotificationRules.nextPollDelayMs(active, 0, screenInteractive = false, onLocalNetwork = true),
        )
        assertEquals(
            MusicNotificationRules.POLL_IDLE_MS,
            MusicNotificationRules.nextPollDelayMs(idle, 0, screenInteractive = true, onLocalNetwork = true),
        )
        assertEquals(
            MusicNotificationRules.POLL_SCREEN_OFF_IDLE_MS,
            MusicNotificationRules.nextPollDelayMs(idle, 0, screenInteractive = false, onLocalNetwork = true),
        )
        assertEquals(
            MusicNotificationRules.POLL_ERROR_INITIAL_MS,
            MusicNotificationRules.nextPollDelayMs(offline, 1, screenInteractive = true, onLocalNetwork = true),
        )
        assertEquals(
            MusicNotificationRules.POLL_ERROR_INITIAL_MS * 2,
            MusicNotificationRules.nextPollDelayMs(offline, 2, screenInteractive = true, onLocalNetwork = true),
        )
        assertEquals(
            MusicNotificationRules.POLL_ERROR_MAX_MS,
            MusicNotificationRules.nextPollDelayMs(offline, 10, screenInteractive = true, onLocalNetwork = true),
        )
        assertEquals(
            MusicNotificationRules.POLL_OFF_LAN_MS,
            MusicNotificationRules.nextPollDelayMs(active, 0, screenInteractive = true, onLocalNetwork = false),
        )
    }

    @Test
    fun offLanContentPausesControlsAndReportsWifiWait() {
        val unrestricted = MusicNotificationRules.content(
            MusicNotificationEntry("one", "Kitchen", music()),
            onLocalNetwork = false,
            restrictedToSavedNetworks = false,
        )
        assertEquals("Paused until connected to Wi-Fi or VPN", unrestricted.detail)
        assertNull(unrestricted.primaryAction)
        assertFalse(unrestricted.canSkip)
        assertFalse(unrestricted.canStop)
        assertFalse(unrestricted.requestPromoted)

        val restricted = MusicNotificationRules.content(
            MusicNotificationEntry("one", "Kitchen", music()),
            onLocalNetwork = false,
            restrictedToSavedNetworks = true,
        )
        assertEquals("Paused on this network", restricted.detail)
        assertNull(restricted.primaryAction)
    }

    @Test
    fun networkMatcherSupportsMultipleSavedWifiAndVpnSignatures() {
        assertEquals(
            "192.168.50.0/24",
            NetworkMatcher.ipv4Cidr(byteArrayOf(192.toByte(), 168.toByte(), 50, 42), 24),
        )
        assertEquals("vpn", NetworkMatcher.transportOf(hasVpn = true, hasWifi = true, hasEthernet = false))
        assertEquals("wifi", NetworkMatcher.transportOf(hasVpn = false, hasWifi = true, hasEthernet = false))
        assertNull(NetworkMatcher.transportOf(hasVpn = false, hasWifi = false, hasEthernet = false))

        val homeWifi = NetworkMatcher.buildSignature(
            transport = "wifi",
            ipv4Subnets = listOf("192.168.50.0/24"),
            gateways = listOf("192.168.50.1"),
            dnsServers = listOf("192.168.50.1"),
        )!!
        val homeVpn = NetworkMatcher.buildSignature(
            transport = "vpn",
            ipv4Subnets = listOf("10.8.0.0/24"),
            gateways = emptyList(),
            dnsServers = listOf("192.168.50.1"),
        )!!
        val coffeeWifi = NetworkMatcher.buildSignature(
            transport = "wifi",
            ipv4Subnets = listOf("172.16.0.0/16"),
            gateways = listOf("172.16.0.1"),
            dnsServers = listOf("8.8.8.8"),
        )!!

        // Empty allowlist matches any eligible Wi-Fi/Ethernet/VPN network, never null.
        assertTrue(NetworkMatcher.matches(homeWifi, emptyList()))
        assertTrue(NetworkMatcher.matches(homeVpn, emptyList()))
        assertFalse(NetworkMatcher.matches(null, emptyList()))

        val saved = NetworkMatcher.addAllowed(NetworkMatcher.addAllowed(emptyList(), homeWifi), homeVpn)
        assertEquals(2, saved.size)
        assertTrue(NetworkMatcher.matches(homeWifi, saved))
        assertTrue(NetworkMatcher.matches(homeVpn, saved))
        assertFalse(NetworkMatcher.matches(coffeeWifi, saved))

        val decoded = NetworkMatcher.decode(NetworkMatcher.encode(saved))
        assertEquals(saved, decoded)
        assertEquals(listOf(homeVpn), NetworkMatcher.removeAllowed(decoded, homeWifi.id))
    }

    @Test
    fun backgroundRequestScopeBypassesForegroundNetworkPause() {
        PinnedHttp.pauseNetwork()
        try {
            val foreground = PinnedHttp.RequestScope("Foreground closed")
            val fgError = assertThrows(DeviceRequestException::class.java) {
                PinnedHttp.request("127.0.0.1", 1, "AA".repeat(32), "GET", "/health", requestScope = foreground)
            }
            assertEquals("Network requests are paused", fgError.message)

            val background = PinnedHttp.RequestScope("Music notification closed", background = true)
            val bgError = assertThrows(DeviceRequestException::class.java) {
                PinnedHttp.request("127.0.0.1", 1, "AA".repeat(32), "GET", "/health", requestScope = background)
            }
            assertNotEquals("Network requests are paused", bgError.message)
        } finally {
            PinnedHttp.resumeNetwork()
        }
    }
}
