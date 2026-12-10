package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

private fun languageName(tag: String): String = when (tag) {
    "" -> "全部语言"
    "zh" -> "简体中文"
    "zh-hk" -> "繁体中文（香港）"
    else -> Locale.forLanguageTag(tag).getDisplayName(Locale.SIMPLIFIED_CHINESE).ifBlank { tag }
}

private data class TranslationGroup(val id: String, val name: String)
private fun JSONArray.groups() = List(length()) { i ->
    val g = getJSONObject(i)
    TranslationGroup(g.getString("id"), g.optString("name").ifBlank { "未知译组" })
}

internal fun JSONObject.mangaReleaseLabel(): String {
    val groups = optJSONArray("groups")
    val names = (0 until (groups?.length() ?: 0)).mapNotNull { i ->
        val group = groups?.optJSONObject(i) ?: return@mapNotNull null
        group.optString("name").takeUnless { group.isNull("name") || it.isBlank() }
    }.distinct()
    return listOfNotNull(optString("language").takeUnless { isNull("language") || it.isBlank() }?.let(::languageName),
        names.joinToString("、").ifBlank { "未知译组" }).joinToString(" · ")
}

private data class TranslationPreference(val language: String, val group: String, val fallback: Boolean) {
    fun json(): String = JSONObject().put("language", language).put("group_id", group)
        .put("allow_fallback", group.isNotEmpty() && fallback).toString()
}

private data class ReleaseOptions(val saved: TranslationPreference, val languages: Map<String, List<TranslationGroup>>)

private fun HttpText.releaseOptions(): ReleaseOptions {
    val data = parsed()
    val p = data.getJSONObject("preference")
    val options = data.getJSONArray("languages")
    val languages = buildMap {
        for (i in 0 until options.length()) {
            val language = options.getJSONObject(i)
            put(language.getString("id"), language.getJSONArray("groups").groups())
        }
    }
    return ReleaseOptions(TranslationPreference(p.getString("language"), p.getString("group_id"), p.getBoolean("allow_fallback")), languages)
}

/** Use the engine's selector for an existing catalog. The cached policy GET performs no upstream I/O. */
internal suspend fun MangaDetail.unreadReleaseIds(gateway: MangaSearchGateway, port: Int): Set<String>? {
    if (source != "mangadex" || localOnly) return null
    val response = gateway.httpText(port, mangaPath(source, comicId, "/release-preference"))
    if (response.code == 404) return null
    val preference = response.releaseOptions().saved
    if (preference.language.isEmpty()) return null
    return withContext(Dispatchers.Default) {
        val rows = JSONArray()
        for (c in readingChapters) {
            val row = JSONObject().put("id", c.id)
            c.releaseJson?.let { row.put("release", JSONObject(it)) }
            rows.put(row)
        }
        val result = Python.getInstance().getModule("android_manga_releases")
            .callAttr("tracked_ids", rows.toString(), preference.json())
        val ids = JSONArray(result.toString())
        (0 until ids.length()).map(ids::getString).toSet()
    }
}

@Composable
private fun ReleaseSelector(label: String, selected: String, choices: Map<String, String>, enabled: Boolean,
                            tag: String, choose: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        OutlinedButton(onClick = { open = true }, enabled = enabled, modifier = Modifier.fillMaxWidth().testTag(tag)) {
            Text("$label · ${choices.getValue(selected)}")
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            choices.forEach { (id, name) ->
                DropdownMenuItem(text = { Text(name) }, modifier = Modifier.testTag("${tag}_$id"),
                    onClick = { choose(id); open = false })
            }
        }
    }
}

@Composable
internal fun MangaReleasePreferenceDialog(gateway: MangaSearchGateway, port: Int, book: String,
                                         close: (reloadCatalog: Boolean) -> Unit) {
    val path = "/api/manga/mangadex/${Uri.encode(book)}/release-preference"
    val scope = rememberCoroutineScope()
    var options by remember(path) { mutableStateOf<ReleaseOptions?>(null) }
    var editedLanguage by rememberSaveable(path) { mutableStateOf<String?>(null) }
    var editedGroup by rememberSaveable(path) { mutableStateOf<String?>(null) }
    var editedFallback by rememberSaveable(path) { mutableStateOf<Boolean?>(null) }
    var refreshed by rememberSaveable(path) { mutableStateOf(false) }
    var busy by remember(path) { mutableStateOf(true) }
    var error by remember(path) { mutableStateOf("") }

    suspend fun load(refresh: Boolean) {
        busy = true
        error = ""
        try {
            options = gateway.httpText(port, path + if (refresh) "?refresh=1" else "").releaseOptions()
            if (refresh) refreshed = true
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "读取译本目录失败" }
        finally { busy = false }
    }

    val data = options
    val lang = editedLanguage ?: data?.saved?.language.orEmpty()
    val group = editedGroup ?: data?.saved?.group.orEmpty()
    val fallback = group.isNotEmpty() && (editedFallback ?: data?.saved?.fallback ?: false)
    val draft = TranslationPreference(lang, group, fallback)
    val knownGroups = data?.languages?.get(lang).orEmpty()
    val valid = data != null && (lang.isEmpty() || lang in data.languages || lang == data.saved.language) &&
        (group.isEmpty() || knownGroups.any { it.id == group } || lang == data.saved.language && group == data.saved.group)

    AlertDialog(onDismissRequest = { if (!busy) close(refreshed) }, title = { Text("单书译本偏好") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            LaunchedEffect(path) { load(false) }
            Text("追更、未读和自动下载使用此偏好。完整目录可手动打开任一译本。")
            if (data != null) {
                val langs = (listOf("") + data.languages.keys + lang).associateWith(::languageName)
                ReleaseSelector("语言", lang, langs, !busy, "release_language") { choice ->
                    if (choice != lang) { editedLanguage = choice; editedGroup = ""; editedFallback = false }
                }
                val groups = linkedMapOf("" to "全部译组")
                val counts = knownGroups.groupingBy { it.name }.eachCount()
                for (g in knownGroups) groups[g.id] = if (counts[g.name] == 1) g.name else "${g.name}（${g.id}）"
                if (group !in groups) groups[group] = "未知译组（$group）"
                ReleaseSelector("首选译组", group, groups, !busy && lang.isNotEmpty(), "release_group") { choice ->
                    if (choice != group) { editedGroup = choice; editedFallback = false }
                }
                if (group.isNotEmpty()) {
                    Row(Modifier.fillMaxWidth().testTag("release_fallback").toggleable(fallback, !busy, Role.Switch) {
                        editedFallback = it
                    }, verticalAlignment = Alignment.CenterVertically) {
                        Text("缺少首选译组时允许同语言替代", Modifier.weight(1f))
                        Switch(fallback, onCheckedChange = null)
                    }
                    if (!fallback) Text("等待首选译组发布。")
                }
                if (data.languages.isEmpty()) Text("本机目录还没有译本资料。")
            }
            if (busy) Text("正在读取或保存…")
            if (error.isNotBlank()) Text(error)
            if (!valid && data != null) Text("当前目录已变化，请重新选择语言或译组。")
            TextButton(onClick = { busy = true; scope.launch { load(true) } }, enabled = !busy) { Text("刷新译本目录") }
        }
    }, confirmButton = {
        TextButton(enabled = !busy && valid, onClick = {
            busy = true
            error = ""
            scope.launch {
                try {
                    val body = JSONObject().put("language", draft.language)
                        .put("group_id", draft.group).put("allow_fallback", draft.fallback)
                    val response = gateway.httpPut(port, path, body.toString()).releaseOptions()
                    check(response.saved == draft) { "保存结果与所选译本不一致" }
                    close(true)
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { error = e.message ?: "保存译本偏好失败" }
                finally { busy = false }
            }
        }) { Text("保存偏好") }
    }, dismissButton = { TextButton(onClick = { close(refreshed) }, enabled = !busy) { Text("取消") } })
}
