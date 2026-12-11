package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.RadioButton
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
import androidx.compose.ui.unit.dp
import kotlin.math.roundToInt

internal class MangaImageControls(
    private val context: Context,
    private val bookKey: String?,
    private val privateReading: Boolean,
    val refresh: MangaEinkRefresh,
) {
    val hasBook get() = bookKey != null
    var pigment by mutableStateOf(if (bookKey == null || privateReading) MangaPigment.Original else {
        val saved = context.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE).getString(bookKey, null)
        MangaPigment.entries.firstOrNull { it.key == saved } ?: MangaPigment.Original
    })
        private set

    fun select(value: MangaPigment) {
        pigment = value
        if (bookKey == null || privateReading) return
        val edit = context.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE).edit()
        if (value == MangaPigment.Original) edit.remove(bookKey) else edit.putString(bookKey, value.key)
        edit.apply()
    }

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
        if (!privateReading) ReaderPrefs.setMangaImageSettings(context, next)
    }
}

@Composable
internal fun rememberMangaImageControls(source: String? = null, comicId: String? = null): MangaImageControls {
    val context = LocalContext.current
    val privateReading = LocalPrivateReading.current
    val panel = LocalEinkPanel.current
    return remember(context, source, comicId, privateReading, panel) {
        val key = if (source != null && comicId != null) {
            val provider = Uri.encode(OfflineStore.canonicalMangaSource(source))
            val edition = Uri.encode(OfflineStore.canonicalMangaId(source, comicId))
            "manga_pigment:$provider:$edition"
        } else null
        MangaImageControls(context, key, privateReading, MangaEinkRefresh(context, panel))
    }
}

@Composable
internal fun MangaImageSettingsButton(controls: MangaImageControls, onScan: (() -> Unit)? = null,
                                      showDialog: Boolean = true, onOpen: () -> Unit = {}) {
    TextButton(onClick = { onOpen(); controls.open = true }, modifier = Modifier.testTag("manga_image_settings")) {
        Text("图像设置")
    }
    if (showDialog) MangaImageSettingsDialog(controls, onScan)
}

@Composable
internal fun MangaImageSettingsDialog(controls: MangaImageControls, onScan: (() -> Unit)? = null) {
    if (!controls.open) return
    val settings = controls.settings
    val defaults = MangaImageSettings.Default
    AlertDialog(
        onDismissRequest = { controls.open = false },
        title = { Text("漫画图像设置") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                EinkRefreshSettings(controls.refresh)
                if (controls.hasBook) {
                    Text("本书色阶")
                    Column(Modifier.selectableGroup()) {
                        for (pair in MangaPigment.entries.chunked(2)) Row(Modifier.fillMaxWidth()) {
                            for (value in pair) {
                                val selected = controls.pigment == value
                                Row(Modifier.weight(1f).heightIn(min = 48.dp)
                                    .selectable(selected, role = Role.RadioButton) { controls.select(value) },
                                    verticalAlignment = Alignment.CenterVertically) {
                                    RadioButton(selected = selected, onClick = null)
                                    Text(value.label, modifier = Modifier.padding(start = 8.dp))
                                }
                            }
                        }
                    }
                }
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
        dismissButton = { TextButton(onClick = { controls.update(defaults); controls.select(MangaPigment.Original) }) { Text("一键恢复") } },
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
