package io.github.rbotha78.webdisplay.manager

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.os.Build
import android.os.IBinder
import androidx.core.content.ContextCompat
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.cancel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit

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

    fun preferredId(context: Context): String? =
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .getString(PREFERRED_ID, null)

    fun rememberPreferred(context: Context, id: String) {
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
            .edit().putString(PREFERRED_ID, id).apply()
    }

    fun select(entries: List<MusicNotificationEntry>, preferredId: String?): MusicNotificationEntry? {
        val sorted = entries.sortedBy { it.deviceName.lowercase() }
        fun active(entry: MusicNotificationEntry): Boolean {
            if (entry.error != null) return false
            val music = entry.music ?: return false
            return music.enabled && (
                music.status.pausedByUser ||
                    music.status.title.isNotBlank() ||
                    music.status.state.lowercase() in setOf("playing", "paused", "loading")
                )
        }
        return sorted.firstOrNull { it.deviceId == preferredId && active(it) }
            ?: sorted.firstOrNull(::active)
            ?: sorted.firstOrNull {
                it.deviceId == preferredId && it.error == null && it.music != null
            }
            ?: sorted.firstOrNull { it.error == null && it.music != null }
            ?: sorted.firstOrNull { it.deviceId == preferredId }
            ?: sorted.firstOrNull()
    }

    fun content(entry: MusicNotificationEntry?): MusicNotificationContent {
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
        private const val POLL_MS = 5_000L

        fun start(context: Context) {
            if (!notificationsEnabled(context)) return
            val intent = Intent(context, MusicNotificationService::class.java)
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

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val operationLock = Mutex()
    private val requests = PinnedHttp.RequestScope("Music notification closed")
    private lateinit var manager: DeviceManager
    private var pollJob: Job? = null
    private var commandJob: Job? = null
    private var entries = emptyList<MusicNotificationEntry>()
    private var selectedId: String? = null

    override fun onCreate() {
        super.onCreate()
        manager = DeviceManager(SecureDeviceStore(applicationContext))
        selectedId = MusicNotificationRules.preferredId(this)
        createChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (!notificationsEnabled(this)) {
            stopSelf()
            return START_NOT_STICKY
        }
        PinnedHttp.resumeNetwork()
        showNotification()
        if (intent?.action in setOf(ACTION_PLAY_PAUSE, ACTION_SKIP, ACTION_STOP, ACTION_LIKE)) {
            command(intent)
        }
        if (pollJob?.isActive != true) {
            pollJob = scope.launch {
                while (isActive) {
                    refresh()
                    if (!notificationsEnabled(this@MusicNotificationService)) {
                        stopSelf()
                        break
                    }
                    delay(POLL_MS)
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        pollJob?.cancel()
        commandJob?.cancel()
        requests.cancel()
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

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
                PinnedHttp.resumeNetwork()
                try {
                    manager.playerControl(id, command, requests)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    val message = error.message ?: "Music command failed"
                    entries = entries.map {
                        if (it.deviceId == id) it.copy(error = message) else it
                    }
                    showNotification()
                }
                refreshSelected()
            }
        }
    }

    private suspend fun refresh() {
        operationLock.withLock {
            val devices = try {
                PinnedHttp.resumeNetwork()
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
        val selected = MusicNotificationRules.select(entries, selectedId) ?: return
        selectedId = selected.deviceId
        MusicNotificationRules.rememberPreferred(this, selected.deviceId)
        showNotification()
    }

    private fun showNotification() {
        val selected = MusicNotificationRules.select(entries, selectedId)
        val content = MusicNotificationRules.content(selected)
        val notification = notification(selected?.deviceId, content)
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
        getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification)
    }

    private fun notification(deviceId: String?, content: MusicNotificationContent): Notification {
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
            val promoted = content.requestPromoted &&
                getSystemService(NotificationManager::class.java).canPostPromotedNotifications()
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
