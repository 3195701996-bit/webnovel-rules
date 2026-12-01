@file:OptIn(ExperimentalLayoutApi::class)

package com.webnovel.mobile

import android.app.Application
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class EpubUpdateActivity : ComponentActivity() {
    private val session by viewModels<EpubUpdateSession>()
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val key = intent.getStringExtra("key")
        if (key.isNullOrBlank()) { finish(); return }
        val clean = intent.getBooleanExtra("clean", true)
        val omit = intent.getBooleanExtra("omit", false)
        val vertical = intent.getBooleanExtra("vertical", false)
        val options = "clean=${if (clean) 1 else 0}&omit_promotions=${if (omit) 1 else 0}&vertical=${if (vertical) 1 else 0}"
        session.initialize(key, options)
        setContent {
            MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                UpdateEpubScreen(session, listOf(if (clean) "净化正文" else "原正文",
                    if (omit) "略过推广章" else "保留推广章", if (vertical) "竖排" else "横排").joinToString(" · "), ::finish)
            }
        }
    }
}

internal class EpubUpdateSession(app: Application) : AndroidViewModel(app) {
    private val gateway = EngineGateway(app)
    private val managed = ManagedEpubs(app)
    val canReplace get() = source?.let(managed::owns) == true
    private lateinit var files: EpubUpdateFiles
    var source by mutableStateOf<Uri?>(null)
        private set
    var interrupted by mutableStateOf(emptyMap<String, String>())
        private set
    var name by mutableStateOf("")
        private set
    var changes by mutableStateOf<EpubChanges?>(null)
        private set
    var prepared by mutableStateOf<StagedEpub?>(null)
        private set
    var saved by mutableStateOf<Uri?>(null)
        private set
    var message by mutableStateOf("")
    var busy by mutableStateOf(false)
        private set

    fun initialize(key: String, options: String) {
        if (::files.isInitialized) return
        files = EpubUpdateFiles(getApplication(), key, options)
        interrupted = files.interrupted()
    }

    fun acknowledge() {
        files.acknowledge(interrupted.keys)
        interrupted = emptyMap()
    }

    private fun operation(label: String, work: suspend () -> Unit) {
        if (busy) return
        busy = true
        message = label
        viewModelScope.launch {
            try { work() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                if (e is EpubConflict) resetPreview()
                message = e.message ?: "操作失败，请重试。"
            } finally { busy = false }
        }
    }

    private suspend fun endpoint() = (gateway.connect() as? EngineState.Ready)?.endpoint
        ?: error("本机引擎未就绪，请重试。")

    private fun resetPreview() {
        changes = null
        prepared?.file?.delete()
        prepared = null
    }

    fun preview(uri: Uri) = operation("正在读取原件并计算变化…") {
        resetPreview()
        saved = null
        source = uri
        name = withContext(Dispatchers.IO) { files.displayName(uri) }
        val ep = endpoint()
        changes = withContext(Dispatchers.IO) { files.preview(uri, ep) }
        message = when {
            changes?.changed != true -> "当前 EPUB 已是此版本。"
            canReplace -> "请核对变化，再确认更新原 EPUB。"
            else -> "请核对变化，再确认生成更新副本。"
        }
    }

    fun confirm(replace: Boolean = false) {
        val original = source ?: return
        val report = changes?.takeIf { it.changed } ?: return
        operation("正在复核原件并生成完整 EPUB…") {
            val ep = endpoint()
            val ready = withContext(Dispatchers.IO) { files.prepare(original, report, ep) }
            if (replace) {
                try {
                    withContext(Dispatchers.IO) { managed.replace(original, report.sha, ready) }
                    saved = original
                    message = "已更新原文档。「本应用 EPUB」中保留了更新前版本，成品目录中可查看修订记录。"
                } finally { ready.file.delete() }
            } else {
                prepared = ready
                message = "成品已就绪。选择保存目录后将新建副本，修订记录可在成品目录中查看。"
            }
        }
    }

    fun save(tree: Uri) {
        val original = source ?: return
        val report = changes ?: return
        val ready = prepared ?: return
        operation("正在校验并写入新副本…") {
            val result = withContext(Dispatchers.IO) { files.saveCopy(tree, original, report.sha, name, ready) }
            val label = withContext(Dispatchers.IO) { files.displayName(result) }
            saved = result
            ready.file.delete()
            prepared = null
            message = "已保存并校验：$label"
        }
    }

    override fun onCleared() { gateway.close(); prepared?.file?.delete() }
}

@Composable
private fun UpdateEpubScreen(session: EpubUpdateSession, options: String, close: () -> Unit) {
    val ctx = LocalContext.current
    val select = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) session.preview(uri) else session.message = "已取消选择。"
    }
    val folder = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { tree ->
        if (tree != null) session.save(tree) else session.message = "已取消保存，可重新选择目录。"
    }
    val pick = { select.launch(arrayOf(EPUB_MIME, "application/zip", "application/octet-stream")) }
    val report = session.changes
    val saved = session.saved
    val list = rememberLazyListState()
    LaunchedEffect(session.message) { if (session.message.isNotEmpty()) list.scrollToItem(0) }
    BackHandler(enabled = session.busy) { }
    Scaffold(bottomBar = {
        Surface(tonalElevation = 2.dp) {
            Box(Modifier.fillMaxWidth().navigationBarsPadding(), contentAlignment = Alignment.Center) {
                FlowRow(Modifier.widthIn(max = 800.dp).fillMaxWidth().padding(horizontal = 12.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    when {
                        saved != null -> Button(onClick = {
                            try {
                                ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_VIEW).setDataAndType(saved, EPUB_MIME)
                                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "打开更新后的 EPUB"))
                            } catch (_: ActivityNotFoundException) { session.message = "本机没有可打开 EPUB 的阅读器。" }
                        }) { Text("打开更新后的 EPUB") }
                        session.prepared != null -> Button(enabled = !session.busy, onClick = { folder.launch(null) },
                            modifier = Modifier.testTag("epub_update_copy")) { Text("选择目录另存") }
                        report?.changed == true -> {
                            Button(enabled = !session.busy, onClick = { session.confirm(session.canReplace) },
                                modifier = Modifier.testTag("epub_update_confirm")) {
                                Text(if (session.canReplace) "确认更新原 EPUB" else "确认生成更新副本")
                            }
                            if (session.canReplace) TextButton(enabled = !session.busy, onClick = { session.confirm() }) { Text("改为另存") }
                        }
                        session.source != null -> Button(enabled = !session.busy, onClick = { session.source?.let(session::preview) }) {
                            Text("重新预览")
                        }
                        else -> Button(enabled = !session.busy, onClick = pick, modifier = Modifier.testTag("epub_update_pick")) {
                            Text("选择已有 EPUB")
                        }
                    }
                    if (session.source != null && saved == null) TextButton(enabled = !session.busy, onClick = pick) { Text("另选原件") }
                    TextButton(enabled = !session.busy, onClick = close) { Text(if (saved == null) "返回" else "完成") }
                }
            }
        }
    }) { padding ->
        Box(Modifier.fillMaxSize().padding(padding), contentAlignment = Alignment.TopCenter) {
            LazyColumn(Modifier.widthIn(max = 800.dp).fillMaxSize().testTag("epub_update_report"),
                state = list, contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                item {
                    Text("更新已有 EPUB", Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)
                    if (session.name.isNotBlank()) Text(session.name, style = MaterialTheme.typography.titleMedium)
                    Text(options)
                    Text(when {
                        session.source == null -> "在系统文件中选择原件。保存于「本应用 EPUB」的文件可直接更新，其他位置可另存副本。"
                        session.canReplace -> "确认后更新同一文档，文件库保留更新前版本。此目录随应用卸载清除，可用系统文件另行备份。"
                        else -> "此提供方无法保证按修订原子替换。更新版将另存，原件保留。"
                    })
                }
                if (session.interrupted.isNotEmpty()) item {
                    Text("上次另存中断。原件仍在，请核对下列副本后再使用：")
                    session.interrupted.values.forEach { Text(it) }
                    TextButton(onClick = session::acknowledge) { Text("已核对") }
                }
                item { Text(session.message, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
                if (report != null) {
                    item {
                        Text("新增 ${report.added.size} · 修订 ${report.revised.size} · 移除 ${report.removed.size}")
                        Text(if (report.reordered) "目录顺序有变化" else "目录顺序相同")
                        Text(if (report.metadata) "书籍资料有变化" else "书籍资料相同")
                        Text("原件中的修订记录：${report.history} 条")
                    }
                    for ((label, rows) in listOf("新增" to report.added, "修订" to report.revised, "移除" to report.removed)) {
                        if (rows.isNotEmpty()) item { Text(label, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium) }
                        items(rows) { row -> Text("${row.index} · ${row.name}") }
                    }
                }
            }
        }
    }
}
