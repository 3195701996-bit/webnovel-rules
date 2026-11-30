package com.webnovel.mobile

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.FilterChip
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.roundToInt

internal val ReaderPrefs.paragraphGap get() = (fontSizeSp * paragraphGapQuarters / 4f).dp

@Composable
internal fun ReaderPrefs.novelTextStyle() = LocalTextStyle.current.copy(
    fontSize = fontSizeSp.sp,
    lineHeight = (fontSizeSp * lineHeightMul).sp,
    fontWeight = FontWeight(bodyWeight),
    textAlign = if (justified) TextAlign.Justify else TextAlign.Start,
)

@Composable
internal fun NovelTypographyControls(prefs: ReaderPrefs, onChange: (ReaderPrefs) -> Unit) {
    var expanded by rememberSaveable { mutableStateOf(false) }
    TextButton(onClick = { expanded = !expanded }) { Text(if (expanded) "收起详细排版" else "详细排版") }
    if (!expanded) return
    Text("段距 ${prefs.paragraphGapQuarters / 4f} 倍字号")
    Slider(value = prefs.paragraphGapQuarters.toFloat(), valueRange = 0f..8f, steps = 7,
        onValueChange = { onChange(prefs.copy(paragraphGapQuarters = it.roundToInt())) },
        modifier = Modifier.testTag("novel_type_gap").semantics { contentDescription = "段距" })
    Text("页边距 ${prefs.marginDp} dp")
    Slider(value = prefs.marginDp.toFloat(), valueRange = 8f..40f, steps = 7,
        onValueChange = { onChange(prefs.copy(marginDp = it.roundToInt())) },
        modifier = Modifier.testTag("novel_type_margin").semantics { contentDescription = "页边距" })
    Text("字重 ${prefs.bodyWeight}")
    Slider(value = prefs.bodyWeight.toFloat(), valueRange = 400f..700f, steps = 2,
        onValueChange = { onChange(prefs.copy(bodyWeight = it.roundToInt())) },
        modifier = Modifier.testTag("novel_type_weight").semantics { contentDescription = "字重" })
    Text("对齐")
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FilterChip(selected = !prefs.justified, onClick = { onChange(prefs.copy(justified = false)) },
            label = { Text("起始对齐") })
        FilterChip(selected = prefs.justified, onClick = { onChange(prefs.copy(justified = true)) },
            label = { Text("两端对齐") })
    }
}
