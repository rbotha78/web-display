package io.github.rbotha78.webdisplay.manager

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withTimeoutOrNull

data class MusicNotificationEntry(
    val deviceId: String,
    val deviceName: String,
    val music: MusicSettings? = null,
    val error: String? = null,
)

data class MusicNotificationContent(
    val title: String,
    val detail: String,
    val deviceName: String,
    val primaryAction: String? = null,
    val canSkip: Boolean = false,
    val canStop: Boolean = false,
    val likeRatingKey: String? = null,
    val requestPromoted: Boolean = false,
)

object MusicNotificationRules {
    private const val PREFERRED_ID = "music_notification_device"
    private const val CONFIGURED_ID = "music_notification_configured_device"
    private const val ENABLED = "music_notification_enabled"
    const val POLL_ACTIVE_MS = 10_000L
    const val POLL_IDLE_MS = 45_000L
    const val POLL_SCREEN_OFF_ACTIVE_MS = 30_000L
    const val POLL_SCREEN_OFF_IDLE_MS = 120_000L
    const val POLL_ERROR_INITIAL_MS = 30_000L
    const val POLL_ERROR_MAX_MS = 300_000L
    const val POLL_OFF_LAN_MS = 300_000L

    fun preferredId(context: Context): String? =
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .getString(PREFERRED_ID, null)

    fun rememberPreferred(context: Context, id: String) {
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .edit().putString(PREFERRED_ID, id).apply()
    }

    fun configuredId(context: Context): String? =
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .getString(CONFIGURED_ID, null)

    fun setConfiguredId(context: Context, id: String?) {
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE).edit().apply {
            if (id == null) remove(CONFIGURED_ID) else putString(CONFIGURED_ID, id)
        }.apply()
    }

    fun isEnabled(context: Context): Boolean =
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .getBoolean(ENABLED, true)

    fun setEnabled(context: Context, enabled: Boolean) {
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .edit().putBoolean(ENABLED, enabled).apply()
    }

    fun isActive(entry: MusicNotificationEntry): Boolean {
        if (entry.error != null) return false
        val music = entry.music ?: return false
        return music.enabled && (
            music.status.pausedByUser ||
                music.status.title.isNotBlank() ||
                music.status.state.lowercase() in setOf("playing", "paused", "loading")
            )
    }

    fun nextPollDelayMs(
        entries: List<MusicNotificationEntry>,
        consecutiveFailures: Int,
        screenInteractive: Boolean,
        onLocalNetwork: Boolean,
    ): Long {
        if (!onLocalNetwork) return POLL_OFF_LAN_MS
        val hasUsable = entries.any { it.error == null && it.music != null }
        if (!hasUsable && consecutiveFailures > 0) {
            val shift = (consecutiveFailures - 1).coerceAtMost(4)
            return (POLL_ERROR_INITIAL_MS shl shift).coerceAtMost(POLL_ERROR_MAX_MS)
        }
        val active = entries.any(::isActive)
        return when {
            active && screenInteractive -> POLL_ACTIVE_MS
            active -> POLL_SCREEN_OFF_ACTIVE_MS
            screenInteractive -> POLL_IDLE_MS
            else -> POLL_SCREEN_OFF_IDLE_MS
        }
    }

    fun select(
        entries: List<MusicNotificationEntry>,
        preferredId: String?,
        configuredId: String? = null,
    ): MusicNotificationEntry? {
        val sorted = entries.sortedBy { it.deviceName.lowercase() }
        return sorted.firstOrNull { it.deviceId == configuredId && isActive(it) }
            ?: sorted.firstOrNull { it.deviceId == preferredId && isActive(it) }
            ?: sorted.firstOrNull(::isActive)
            ?: sorted.firstOrNull {
                it.deviceId == preferredId && it.error == null && it.music != null
            }
            ?: sorted.firstOrNull { it.error == null && it.music != null }
            ?: sorted.firstOrNull { it.deviceId == preferredId }
            ?: sorted.firstOrNull()
    }

    fun content(
        entry: MusicNotificationEntry?,
        onLocalNetwork: Boolean = true,
        restrictedToSavedNetworks: Boolean = false,
    ): MusicNotificationContent {
        if (!onLocalNetwork) {
            return MusicNotificationContent(
                "Web Display music",
                if (restrictedToSavedNetworks) {
                    "Paused on this network"
                } else {
                    "Paused until connected to Wi-Fi or VPN"
                },
                entry?.deviceName ?: "Web Display",
            )
        }
        if (entry == null) {
            return MusicNotificationContent("Web Display music", "Checking enrolled displays…", "Web Display")
        }
        if (entry.error != null) {
            return MusicNotificationContent(
                entry.music?.status?.title?.takeIf(String::isNotBlank) ?: "Web Display music",
                entry.error.take(160),
                entry.deviceName,
            )
        }
        val music = entry.music
            ?: return MusicNotificationContent(
                "Web Display music",
                "Music status unavailable",
                entry.deviceName,
            )
        val status = music.status
        val title = status.title.ifBlank {
            if (music.enabled) "Background music" else "Music stopped"
        }
        val state = when {
            !music.enabled -> "Stopped"
            status.pausedByUser -> "Paused"
            else -> status.state.ifBlank { "Starting" }.replaceFirstChar { it.uppercase() }
        }
        val detail = listOf(status.artist.takeIf(String::isNotBlank), state)
            .filterNotNull().joinToString(" · ")
        val toggleAvailable = music.stationKey.isNotBlank()
        return MusicNotificationContent(
            title = title,
            detail = detail,
            deviceName = entry.deviceName,
            primaryAction = if (toggleAvailable) SettingsRules.primaryMusicAction(music) else null,
            canSkip = music.enabled && status.source != "radio",
            canStop = music.enabled,
            likeRatingKey = status.ratingKey.takeIf {
                music.enabled &&
                    status.source != "radio" &&
                    it.matches(Regex("[0-9]{1,20}")) &&
                    !status.liked
            },
            requestPromoted = music.enabled && (
                status.title.isNotBlank() ||
                    status.state.lowercase() in setOf("playing", "paused", "loading")
                ),
        )
    }

    const val PREFERENCES = "music_notification"
}

class MusicNotificationService : Service() {
    companion object {
        private const val CHANNEL_ID = "web_display_music"
        private const val NOTIFICATION_ID = 1041
        private const val EXTRA_DEVICE_ID = "device_id"
        private const val ACTION_PLAY_PAUSE = "io.github.rbotha78.webdisplay.manager.MUSIC_PLAY_PAUSE"
        private const val ACTION_SKIP = "io.github.rbotha78.webdisplay.manager.MUSIC_SKIP"
        private const val ACTION_STOP = "io.github.rbotha78.webdisplay.manager.MUSIC_STOP"
        private const val ACTION_LIKE = "io.github.rbotha78.webdisplay.manager.MUSIC_LIKE"
        private const val ACTION_REFRESH_PREFERENCE = "io.github.rbotha78.webdisplay.manager.MUSIC_REFRESH_PREFERENCE"

        fun start(context: Context) {
            if (!MusicNotificationRules.isEnabled(context) || !notificationsEnabled(context)) return
            val intent = Intent(context, MusicNotificationService::class.java)
            ContextCompat.startForegroundService(context, intent)
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, MusicNotificationService::class.java))
        }

        fun refreshNetworks(context: Context) {
            if (!MusicNotificationRules.isEnabled(context) || !notificationsEnabled(context)) return
            start(context)
        }

        fun refreshPreference(context: Context) {
            if (!MusicNotificationRules.isEnabled(context) || !notificationsEnabled(context)) return
            val intent = Intent(context, MusicNotificationService::class.java).setAction(ACTION_REFRESH_PREFERENCE)
            ContextCompat.startForegroundService(context, intent)
        }

        fun notificationsEnabled(context: Context): Boolean {
            val permissionGranted = Build.VERSION.SDK_INT < 33 ||
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
            if (!permissionGranted) return false
            val manager = context.getSystemService(NotificationManager::class.java)
            if (!manager.areNotificationsEnabled()) return false
            val channel = manager.getNotificationChannel(CHANNEL_ID)
            return channel == null || channel.importance != NotificationManager.IMPORTANCE_NONE
        }
    }

    private data class PostedNotification(
        val deviceId: String?,
        val content: MusicNotificationContent,
        val promotedAllowed: Boolean,
    )

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val operationLock = Mutex()
    private val requests = PinnedHttp.RequestScope("Music notification closed", background = true)
    private val wakePoll = Channel<Unit>(Channel.CONFLATED)
    private lateinit var manager: DeviceManager
    private var pollJob: Job? = null
    private var commandJob: Job? = null
    private var entries = emptyList<MusicNotificationEntry>()
    private var selectedId: String? = null
    private var consecutiveFailures = 0
    private var foregroundStarted = false
    private var lastPosted: PostedNotification? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    private var screenReceiverRegistered = false

    private val screenReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action == Intent.ACTION_SCREEN_ON) wakePoll.trySend(Unit)
        }
    }

    override fun onCreate() {
        super.onCreate()
        manager = DeviceManager(SecureDeviceStore(applicationContext))
        selectedId = MusicNotificationRules.preferredId(this)
        createChannel()
        registerListeners()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!MusicNotificationRules.isEnabled(this) || !notificationsEnabled(this)) {
            stopSelf()
            return START_NOT_STICKY
        }
        showNotification(forceForeground = !foregroundStarted)
        if (intent?.action in setOf(ACTION_PLAY_PAUSE, ACTION_SKIP, ACTION_STOP, ACTION_LIKE)) {
            command(intent)
        } else {
            if (intent?.action == ACTION_REFRESH_PREFERENCE) refreshSelected()
            wakePoll.trySend(Unit)
        }
        if (pollJob?.isActive != true) {
            pollJob = scope.launch {
                while (isActive) {
                    if (!MusicNotificationRules.isEnabled(this@MusicNotificationService) ||
                        !notificationsEnabled(this@MusicNotificationService)
                    ) {
                        stopSelf()
                        break
                    }
                    val (onLan, restricted) = evaluateNetwork()
                    if (onLan) {
                        refresh()
                    } else {
                        consecutiveFailures = 0
                        showNotification(onLocalNetwork = false, restrictedToSavedNetworks = restricted)
                    }
                    if (!MusicNotificationRules.isEnabled(this@MusicNotificationService) ||
                        !notificationsEnabled(this@MusicNotificationService)
                    ) {
                        stopSelf()
                        break
                    }
                    val delayMs = MusicNotificationRules.nextPollDelayMs(
                        entries = entries,
                        consecutiveFailures = consecutiveFailures,
                        screenInteractive = isScreenInteractive(),
                        onLocalNetwork = onLan,
                    )
                    withTimeoutOrNull(delayMs) { wakePoll.receive() }
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        unregisterListeners()
        pollJob?.cancel()
        commandJob?.cancel()
        requests.cancel()
        wakePoll.close()
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun registerListeners() {
        val filter = IntentFilter(Intent.ACTION_SCREEN_ON)
        ContextCompat.registerReceiver(this, screenReceiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
        screenReceiverRegistered = true
        val cm = getSystemService(ConnectivityManager::class.java)
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                wakePoll.trySend(Unit)
            }

            override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) {
                if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                    capabilities.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) ||
                    capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
                ) {
                    wakePoll.trySend(Unit)
                }
            }

            override fun onLinkPropertiesChanged(network: Network, linkProperties: android.net.LinkProperties) {
                wakePoll.trySend(Unit)
            }

            override fun onLost(network: Network) {
                wakePoll.trySend(Unit)
            }
        }
        runCatching {
            cm.registerDefaultNetworkCallback(callback)
            networkCallback = callback
        }
    }

    private fun unregisterListeners() {
        if (screenReceiverRegistered) {
            runCatching { unregisterReceiver(screenReceiver) }
            screenReceiverRegistered = false
        }
        networkCallback?.let { callback ->
            runCatching { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(callback) }
            networkCallback = null
        }
    }

    private fun evaluateNetwork(): Pair<Boolean, Boolean> {
        val allowed = NetworkMatcher.loadAllowed(this)
        val current = NetworkMatcher.current(this)
        return NetworkMatcher.matches(current, allowed) to allowed.isNotEmpty()
    }

    private fun isScreenInteractive(): Boolean {
        val pm = getSystemService(PowerManager::class.java) ?: return true
        return pm.isInteractive
    }

    private fun command(intent: Intent?) {
        val id = intent?.getStringExtra(EXTRA_DEVICE_ID) ?: selectedId ?: return
        val entry = entries.firstOrNull { it.deviceId == id } ?: return
        if (entry.error != null) return
        val current = entry.music ?: return
        val command = when (intent?.action) {
            ACTION_PLAY_PAUSE -> PlayerCommand.Music(SettingsRules.primaryMusicAction(current))
            ACTION_SKIP -> if (current.enabled && current.status.source != "radio") {
                PlayerCommand.Music("skip")
            } else return
            ACTION_STOP -> if (current.enabled) PlayerCommand.Music("stop") else return
            ACTION_LIKE -> {
                val track = current.status
                if (!current.enabled || track.source == "radio" || track.liked ||
                    !track.ratingKey.matches(Regex("[0-9]{1,20}"))
                ) return
                PlayerCommand.Like(track.ratingKey)
            }
            else -> return
        }
        if (commandJob?.isActive == true) return
        commandJob = scope.launch {
            operationLock.withLock {
                try {
                    manager.playerControl(id, command, requests)
                    val refreshed = manager.musicStatus(id, requests)
                    entries = entries.map {
                        if (it.deviceId == id) it.copy(music = refreshed, error = null) else it
                    }
                    consecutiveFailures = 0
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    val message = error.message ?: "Music command failed"
                    entries = entries.map {
                        if (it.deviceId == id) it.copy(error = message) else it
                    }
                }
                refreshSelected()
            }
        }
    }

    private suspend fun refresh() {
        operationLock.withLock {
            val devices = try {
                manager.devices().sortedBy { it.name.lowercase() }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                return
            }
            if (devices.isEmpty()) {
                stopSelf()
                return
            }
            val previous = entries.associateBy { it.deviceId }
            val gate = Semaphore(4)
            entries = coroutineScope {
                devices.map { device -> async {
                    musicEntry(gate, device, previous[device.id])
                } }.awaitAll()
            }
            consecutiveFailures = if (entries.any { it.error == null && it.music != null }) {
                0
            } else {
                consecutiveFailures + 1
            }
            refreshSelected()
        }
    }

    private suspend fun musicEntry(
        gate: Semaphore,
        device: Device,
        previous: MusicNotificationEntry?,
    ): MusicNotificationEntry = gate.withPermit {
        try {
            val music = manager.musicStatus(device.id, requests)
            MusicNotificationEntry(device.id, device.name, music)
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            val trustRequired = error is CertificateChangedException ||
                (error as? DeviceRequestException)?.status == 401
            MusicNotificationEntry(
                device.id,
                device.name,
                previous?.takeUnless { trustRequired }?.music,
                error.message ?: "Music status unavailable",
            )
        }
    }

    private fun refreshSelected() {
        if (entries.isEmpty()) return
        val configured = MusicNotificationRules.configuredId(this)
        val selected = MusicNotificationRules.select(entries, selectedId, configured) ?: return
        selectedId = selected.deviceId
        if (configured == null) MusicNotificationRules.rememberPreferred(this, selected.deviceId)
        showNotification()
    }

    private fun showNotification(
        onLocalNetwork: Boolean? = null,
        restrictedToSavedNetworks: Boolean? = null,
        forceForeground: Boolean = false,
    ) {
        val (effectiveOnLan, effectiveRestricted) = if (onLocalNetwork != null && restrictedToSavedNetworks != null) {
            onLocalNetwork to restrictedToSavedNetworks
        } else {
            evaluateNetwork()
        }
        val selected = MusicNotificationRules.select(entries, selectedId)
        val content = MusicNotificationRules.content(
            selected,
            onLocalNetwork = effectiveOnLan,
            restrictedToSavedNetworks = effectiveRestricted,
        )
        val promotedAllowed = Build.VERSION.SDK_INT >= 36 &&
            getSystemService(NotificationManager::class.java).canPostPromotedNotifications()
        val state = PostedNotification(selected?.deviceId, content, promotedAllowed)
        if (!forceForeground && foregroundStarted && state == lastPosted) return
        val notification = notification(selected?.deviceId, content, promotedAllowed)
        if (!foregroundStarted || forceForeground) {
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
            foregroundStarted = true
        } else {
            getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification)
        }
        lastPosted = state
    }

    private fun notification(
        deviceId: String?,
        content: MusicNotificationContent,
        promotedAllowed: Boolean,
    ): Notification {
        val openIntent = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val builder = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_media_play)
            .setContentTitle(content.title)
            .setContentText(content.detail)
            .setSubText(content.deviceName)
            .setContentIntent(openIntent)
            .setCategory(Notification.CATEGORY_TRANSPORT)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
        if (Build.VERSION.SDK_INT >= 36) {
            val promoted = content.requestPromoted && promotedAllowed
            if (promoted) builder.setShortCriticalText(content.primaryAction?.let {
                if (it == "pause") "Playing" else "Paused"
            } ?: "Music")
        }
        val actions = mutableListOf<Notification.Action>()
        if (deviceId != null && content.primaryAction != null) {
            val paused = content.primaryAction == "play" || content.primaryAction == "resume"
            actions += action(
                if (paused) android.R.drawable.ic_media_play else android.R.drawable.ic_media_pause,
                if (paused) "Play" else "Pause",
                ACTION_PLAY_PAUSE,
                deviceId,
            )
        }
        if (deviceId != null && content.canSkip) {
            actions += action(android.R.drawable.ic_media_next, "Skip", ACTION_SKIP, deviceId)
        }
        if (deviceId != null && content.likeRatingKey != null) {
            actions += action(android.R.drawable.btn_star_big_off, "Like", ACTION_LIKE, deviceId)
        }
        if (deviceId != null && content.canStop) {
            actions += action(android.R.drawable.ic_media_ff, "Stop", ACTION_STOP, deviceId)
        }
        actions.forEach(builder::addAction)
        if (actions.isNotEmpty() && Build.VERSION.SDK_INT < 36) {
            builder.setStyle(Notification.MediaStyle().setShowActionsInCompactView(
                *(actions.indices.take(3).toIntArray()),
            ))
        }
        val base = builder.build()
        return if (Build.VERSION.SDK_INT >= 36) {
            NotificationCompat.Builder(this, base)
                .setRequestPromotedOngoing(content.requestPromoted)
                .build()
        } else base
    }

    private fun action(icon: Int, title: String, action: String, deviceId: String): Notification.Action =
        Notification.Action.Builder(
            Icon.createWithResource(this, icon),
            title,
            PendingIntent.getService(
                this,
                (action.hashCode() * 31) + deviceId.hashCode(),
                Intent(this, MusicNotificationService::class.java)
                    .setAction(action)
                    .putExtra(EXTRA_DEVICE_ID, deviceId),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            ),
        ).build()

    private fun createChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            "Background music controls",
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = "Ongoing controls for music playing on enrolled Web Displays"
            setShowBadge(false)
        }
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }
}
