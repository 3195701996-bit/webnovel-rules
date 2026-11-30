package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.job
import kotlinx.coroutines.launch

internal class RssIssueBuilder(private val state: SavedStateHandle) : ViewModel() {
    var draft by mutableStateOf(state.get<RssIssueDraft>("draft") ?: RssIssueDraft())
        private set
    var preview by mutableStateOf<RssIssuePreview?>(null)
        private set
    var error by mutableStateOf("")
        private set
    var notice by mutableStateOf("")
        private set
    var missingFeed = false
        private set
    private var previewJob by mutableStateOf<Job?>(null)
    val previewing get() = previewJob != null

    // The picker can return to a recreated Activity (or process). Persist the specific
    // preview revision at launch, and consume it once along with the frozen draft.
    private var pickerRevision by mutableStateOf(state.get<String>("pickerRevision"))
    var writing by mutableStateOf(false)
        private set
    val locked get() = pickerRevision != null || writing
    val canSave get() = !locked && (preview?.total ?: 0) > 0

    fun edit(next: RssIssueDraft) {
        if (locked || next == draft) return
        previewJob?.cancel()
        previewJob = null
        preview = null
        error = ""
        notice = ""
        draft = next
        state["draft"] = next
    }

    suspend fun loadPreview(fetch: suspend (RssIssueDraft) -> RssIssuePreview) {
        if (locked || previewing || draft.validationError() != null) return
        val job = currentCoroutineContext().job
        previewJob = job
        preview = null
        error = ""
        notice = ""
        try {
            val result = fetch(draft)
            if (previewJob === job) preview = result
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            if (previewJob === job) report(failure, "无法读取本机期刊预览，请重试")
        } finally {
            if (previewJob === job) previewJob = null
        }
    }

    fun beginPicker(): String? {
        if (!canSave) return null
        val issue = preview ?: return null
        state["draft"] = draft
        pickerRevision = issue.revision
        state["pickerRevision"] = issue.revision
        error = ""
        notice = ""
        return Export.safeFileName(issue.title, "阅读周刊") + ".epub"
    }

    private fun finishPicker(): String? {
        val revision = pickerRevision
        pickerRevision = null
        state.remove<String>("pickerRevision")
        return revision
    }

    fun pickerUnavailable() {
        finishPicker()
        error = "无法打开系统文件选择器，请重试"
    }

    fun save(context: Context, ep: EngineEndpoint, uri: Uri?) {
        if (uri == null) {
            finishPicker() ?: return
            notice = "已取消保存"
            return
        }
        viewModelScope.launch {
            exportPickedIssue { path -> Export.streamToUri(context, ep.port, ep.token, path, uri) }
        }
    }

    suspend fun exportPickedIssue(write: suspend (String) -> ExportResult) {
        val revision = finishPicker() ?: return
        writing = true
        try {
            val result = write(draft.exportPath(revision))
            check(result.bytes > 0)
            notice = "期刊已保存（" + Export.human(result.bytes) + "）"
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            report(failure, "保存失败，请检查文件位置和可用空间后重试")
        } finally {
            writing = false
        }
    }

    private fun report(failure: Exception, fallback: String) {
        val code = (failure as? ExportHttpException)?.code
        if (code in listOf(400, 404, 409, 422)) preview = null
        if (code == 404) missingFeed = true
        error = code?.let(::rssIssueHttpMessage) ?: fallback
    }

    fun leave() {
        if (writing) return
        previewJob?.cancel()
        previewJob = null
        finishPicker()
        preview = null
        error = ""
        notice = ""
        missingFeed = false
        draft = RssIssueDraft()
        state.remove<RssIssueDraft>("draft")
    }
}
