package io.github.rbotha78.webdisplay.manager

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private val viewModel: ManagerViewModel by viewModels()
    private lateinit var discovery: NsdDiscovery
    private var notificationPrompted = false
    private val notificationPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        if (granted) MusicNotificationService.start(this)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        discovery = NsdDiscovery(this, viewModel::onDiscovered) { message ->
            viewModel.reportNotice(message)
        }
        setContent { ManagerScreen(viewModel) }
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                viewModel.hasDevices.collect { hasDevices ->
                    if (hasDevices && viewModel.musicNotificationEnabled.value) requestMusicNotification()
                }
            }
        }
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                viewModel.musicNotificationEnabled.collect { enabled ->
                    if (enabled && viewModel.hasDevices.value) requestMusicNotification()
                }
            }
        }
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                while (isActive) {
                    viewModel.refresh()
                    delay(20_000)
                }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        PinnedHttp.resumeNetwork()
        viewModel.resumeRemoteView()
        viewModel.resumeSettings()
        viewModel.resumePlayers()
        discovery.start()
        viewModel.refresh()
    }

    override fun onStop() {
        discovery.stop()
        viewModel.cancelNetwork()
        super.onStop()
    }

    private fun requestMusicNotification() {
        if (Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
        ) {
            MusicNotificationService.start(this)
        } else if (!notificationPrompted) {
            notificationPrompted = true
            notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
}
