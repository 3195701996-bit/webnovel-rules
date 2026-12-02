package com.webnovel.mobile

import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import coil.compose.SubcomposeAsyncImage
import coil.compose.SubcomposeAsyncImageContent
import org.json.JSONObject
import java.io.File

data class NovelIllustration(val file: String, val alt: String, val width: Int, val height: Int, val decorative: Boolean)

private val assetName = Regex("[0-9a-f]{64}\\.(png|jpg|webp|gif)")

internal fun novelIllustrations(images: JSONObject?): Map<String, NovelIllustration> = buildMap {
    if (images == null) return@buildMap
    for (marker in images.keys()) {
        val picture = images.optJSONObject(marker) ?: continue
        val file = picture.optString("file")
        if (assetName.matches(file)) put(marker, NovelIllustration(file, picture.optString("alt"),
            picture.optInt("width"), picture.optInt("height"), picture.optBoolean("decorative")))
    }
}

@Composable
internal fun NovelIllustrationView(bookKey: String, picture: NovelIllustration, han: NovelHanSettings, rules: List<NovelAlias>,
                                 onShown: @Composable () -> Unit = {}) {
    val context = LocalContext.current
    val file = remember(context, bookKey, picture.file) {
        val root = File(OfflineStore.runtimeDir(context), "books").canonicalFile
        val path = File(root, "$bookKey/assets/${picture.file}")
        if (bookKey.isNotBlank() && bookKey !in listOf(".", "..") && '/' !in bookKey && '\\' !in bookKey &&
            assetName.matches(picture.file) && runCatching { path.canonicalFile == path }.getOrDefault(false)) path else null
    }
    val description = han.label(picture.alt.ifBlank { "插图" }, rules)
    val bounds = Modifier.fillMaxWidth().let {
        if (picture.width > 0 && picture.height > 0) it.aspectRatio(picture.width.toFloat() / picture.height) else it
    }
    SubcomposeAsyncImage(
        model = file,
        contentDescription = description.takeUnless { picture.decorative },
        contentScale = ContentScale.Fit,
        modifier = bounds.testTag("novel_illustration"),
        success = { onShown(); SubcomposeAsyncImageContent() },
        error = { Text("插图读取失败 · $description") },
    )
}
