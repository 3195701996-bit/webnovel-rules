package com.webnovel.mobile

import android.content.Context
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import kotlin.math.roundToInt

internal class MangaImageControls(private val context: Context) {
    var settings by mutableStateOf(ReaderPrefs.mangaImageSettings(context))
        private set
    var open by mutableStateOf(false)
    val filter by derivedStateOf {
        settings.colorMatrix()?.let { ColorFilter.colorMatrix(ColorMatrix(it)) }
    }

    fun update(value: MangaImageSettings) {
        val next = value.bounded()
        if (next == settings) return
        settings = next
        ReaderPrefs.setMangaImageSettings(context, next)
    }
}

@Composable
internal fun rememberMangaImageControls(): MangaImageControls {
    val context = LocalContext.current
    return remember(context) { MangaImageControls(context) }
}

@Composable
internal fun MangaImageSettingsButton(controls: MangaImageControls, onScan: (() -> Unit)? = null, onOpen: () -> Unit = {}) {
    TextButton(onClick = { onOpen(); controls.open = true }, modifier = Modifier.testTag("manga_image_settings")) {
        Text("图像设置")
    }
    if (!controls.open) return
    val settings = controls.settings
    val defaults = MangaImageSettings.Default
    AlertDialog(
        onDismissRequest = { controls.open = false },
        title = { Text("漫画图像设置") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                if (onScan != null) TextButton(
                    onClick = { controls.open = false; onScan() }, modifier = Modifier.testTag("manga_scan_open")
                ) { Text("扫描页增强与对比") }
                ImagePercentSlider("对比度", "manga_image_contrast", settings.contrast, MangaImageSettings.contrastRange,
                    onChange = { controls.update(controls.settings.copy(contrast = it)) },
                    onReset = { controls.update(controls.settings.copy(contrast = defaults.contrast)) })
                ImagePercentSlider("饱和度", "manga_image_saturation", settings.saturation, MangaImageSettings.saturationRange,
                    onChange = { controls.update(controls.settings.copy(saturation = it)) },
                    onReset = { controls.update(controls.settings.copy(saturation = defaults.saturation)) })
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Row(Modifier.weight(1f).testTag("manga_image_invert")
                        .toggleable(settings.inverted, role = Role.Switch) {
                            controls.update(controls.settings.copy(inverted = it))
                        }, verticalAlignment = Alignment.CenterVertically) {
                        Text("负片反相", Modifier.weight(1f))
                        Switch(checked = settings.inverted, onCheckedChange = null)
                    }
                    TextButton(onClick = { controls.update(controls.settings.copy(inverted = defaults.inverted)) }) {
                        Text("恢复反相")
                    }
                }
            }
        },
        dismissButton = { TextButton(onClick = { controls.update(defaults) }) { Text("一键恢复") } },
        confirmButton = { TextButton(onClick = { controls.open = false }) { Text("完成") } },
    )
}

@Composable
private fun ImagePercentSlider(
    label: String, tag: String, value: Int, range: IntRange, onChange: (Int) -> Unit, onReset: () -> Unit,
) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text("$label · ${value}%", Modifier.weight(1f))
        TextButton(onClick = onReset) { Text("恢复$label") }
    }
    Slider(value = value.toFloat(), onValueChange = { onChange(it.roundToInt()) },
        valueRange = range.first.toFloat()..range.last.toFloat(), steps = range.last - range.first - 1,
        modifier = Modifier.fillMaxWidth().testTag(tag).semantics {
            contentDescription = label
            stateDescription = "$value%"
        })
}
