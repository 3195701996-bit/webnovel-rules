package com.webnovel.mobile

import android.view.KeyEvent
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun <T> TurnChoices(values: List<T>, selected: T, label: (T) -> String, choose: (T) -> Unit) {
    FlowRow(Modifier.fillMaxWidth().selectableGroup()) {
        values.forEach { option ->
            Row(Modifier.heightIn(min = 48.dp)
                .selectable(option == selected, role = Role.RadioButton) { choose(option) }
                .padding(end = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                RadioButton(selected = option == selected, onClick = null)
                Text(label(option), Modifier.padding(start = 4.dp))
            }
        }
    }
}

@Composable
internal fun MangaTurnDialog(prefs: MangaTurnPreferences, close: () -> Unit) {
    val settings = prefs.settings
    var recording by rememberSaveable { mutableStateOf<MangaShortcut?>(null) }
    var notice by rememberSaveable { mutableStateOf("") }
    Dialog(onDismissRequest = close) {
        Surface(shape = MaterialTheme.shapes.large) {
            Column(Modifier.fillMaxWidth().padding(16.dp)) {
                Text("翻页与快捷键", style = MaterialTheme.typography.titleLarge)
                Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())
                    .testTag("manga_turn_options")) {
                    Text("点按翻页", Modifier.padding(top = 12.dp), style = MaterialTheme.typography.titleMedium)
                    TurnChoices(MangaTapMode.entries, settings.mode, { it.label }) { prefs.mode(it); notice = "" }
                    Text(when (settings.mode) {
                        MangaTapMode.Default -> "横向分页可点两侧翻页，连续阅读使用滑动。"
                        MangaTapMode.Custom -> "按画面宽度划分左右边缘。跟随页序时，右开分页会对调方向。"
                        MangaTapMode.Swipe -> "点两侧会停在原页，滑动和快捷键仍可用。"
                    })
                    Text("小中央区域保留给阅读工具。", style = MaterialTheme.typography.bodySmall)
                    if (settings.mode == MangaTapMode.Custom) {
                        Text("每侧热区宽度", Modifier.padding(top = 8.dp))
                        TurnChoices(listOf(10, 20, 30, 40), settings.widthPercent, { "$it%" }, prefs::width)
                        for (left in listOf(true, false)) {
                            Text(if (left) "左侧点按" else "右侧点按", Modifier.padding(top = 8.dp))
                            TurnChoices(MangaEdge.entries, if (left) settings.left else settings.right, { it.label }) {
                                prefs.edge(left, it)
                            }
                        }
                    }
                    HorizontalDivider(Modifier.padding(vertical = 8.dp))
                    Text("键盘与手柄", style = MaterialTheme.typography.titleMedium)
                    Text("方向键与摇杆跟随阅读方式。手柄 A 唤栏、B 返回，肩键切换章节。")
                    MangaShortcut.entries.forEach { slot ->
                        val label = mangaKeyLabel(settings.key(slot))
                        TextButton(onClick = { recording = slot; notice = "" },
                            modifier = Modifier.fillMaxWidth().testTag("bind_${slot.name}")) {
                            Text("${slot.label} · $label")
                        }
                    }
                    TextButton(onClick = { prefs.reset(); notice = "已恢复默认热区与快捷键" }) { Text("恢复默认") }
                    if (notice.isNotEmpty()) Text(notice, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                }
                TextButton(onClick = close, modifier = Modifier.align(Alignment.End)) { Text("完成") }
            }
        }
    }
    recording?.let { slot ->
        var feedback by rememberSaveable(slot) { mutableStateOf("") }
        var pending by remember(slot) { mutableIntStateOf(0) }
        fun save(code: Int) {
            val error = prefs.bind(slot, code)
            if (error != null) feedback = error else {
                recording = null
                notice = "${slot.label} · ${mangaKeyLabel(code)}"
            }
        }
        AlertDialog(onDismissRequest = { recording = null },
            modifier = Modifier.onPreviewKeyEvent {
                val k = it.nativeKeyEvent
                if (k.isSystem || k.keyCode in listOf(KeyEvent.KEYCODE_ESCAPE, KeyEvent.KEYCODE_TAB,
                        KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_BUTTON_A,
                        KeyEvent.KEYCODE_BUTTON_B) || k.keyCode in KeyEvent.KEYCODE_DPAD_UP..KeyEvent.KEYCODE_DPAD_RIGHT)
                    return@onPreviewKeyEvent false
                if (k.action == KeyEvent.ACTION_DOWN && k.repeatCount == 0) {
                    pending = 0
                    if (k.hasNoModifiers() && mangaBindableKey(k.keyCode)) pending = k.keyCode
                    else feedback = "请使用单个字母、数字、功能键、翻页键或手柄 X、Y、L2、R2。"
                }
                if (k.action == KeyEvent.ACTION_UP && pending != 0 && k.keyCode == pending && !k.isCanceled) save(pending)
                true
            },
            title = { Text("为「${slot.label}」绑定按键") },
            text = {
                Column(Modifier.readerInitialFocus().focusable().verticalScroll(rememberScrollState())) {
                    Text("按下并松开要使用的单键。可用字母、数字、F1–F12、Page Up/Down、Home/End 或手柄 X、Y、L2、R2。")
                    if (feedback.isNotEmpty()) Text(feedback, Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                        color = MaterialTheme.colorScheme.error)
                }
            },
            confirmButton = { TextButton(onClick = { recording = null }) { Text("取消") } },
            dismissButton = { TextButton(onClick = { save(0) }) { Text("解绑") } })
    }
}
