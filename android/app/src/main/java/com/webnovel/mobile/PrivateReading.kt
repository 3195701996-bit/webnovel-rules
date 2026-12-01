package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

/** The navigation entry owns the mode, including when Android recreates the Activity. */
internal data class PrivateReading(val reader: Dest) : Dest {
    init {
        require(reader is Dest.Novel || reader is Dest.Manga || reader is Dest.OfflineNovel || reader is Dest.OfflineManga)
    }
}

internal val LocalPrivateReading = staticCompositionLocalOf { false }

@Composable
internal fun rememberPrivateReaderClient(ep: EngineEndpoint): EngineGateway {
    val ctx = LocalContext.current
    val client = remember(ctx, ep) { EngineGateway.requestClient(ctx, ep, privateReading = true) }
    DisposableEffect(client) { onDispose { client.close() } }
    return client
}

@Composable
internal fun PrivateReadingEntry(enabled: Boolean, open: () -> Unit) {
    TextButton(onClick = open, enabled = enabled, modifier = Modifier.testTag("private_reading_entry")) {
        Text("无痕阅读")
    }
}

@Composable
internal fun PrivateReaderFrame(close: () -> Unit, content: @Composable () -> Unit) {
    CompositionLocalProvider(LocalPrivateReading provides true) {
        Column(Modifier.fillMaxSize().statusBarsPadding()) {
            Surface(color = MaterialTheme.colorScheme.secondaryContainer) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("无痕阅读 · 本次进度和历史不保存", Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                    TextButton(onClick = close) { Text("退出无痕") }
                }
            }
            Box(Modifier.fillMaxWidth().weight(1f)) { content() }
        }
    }
}
