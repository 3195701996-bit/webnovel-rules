package com.webnovel.mobile

import android.net.Uri
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** The system picker owns the destination. Only a small edition reference survives recreation. */
@Composable
internal fun rememberPrivateBackupSave(gateway: EngineGateway, ep: EngineEndpoint): (Uri) -> Unit {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var selected by rememberSaveable { mutableStateOf("") }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        val work = selected
        selected = ""
        if (uri != null && uri.scheme == "content" && work.isNotEmpty()) scope.launch {
            val message = try {
                val reply = gateway.httpPost(ep.port, "/api/reading-sync/export", JSONObject().put("work", JSONObject(work)).toString())
                val data = JSONObject(reply.body)
                check(reply.ok) { data.optString("error", "导出失败") }
                val archive = data.getString("archive")
                withContext(Dispatchers.IO) {
                    checkNotNull(context.contentResolver.openOutputStream(uri, "wt")).use { it.write(archive.toByteArray(Charsets.US_ASCII)) }
                }
                "已保存私人阅读备份"
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { if (e is IllegalStateException && e.message != null) e.message else "保存未完成，请重新导出" }
            Toast.makeText(context, message, Toast.LENGTH_LONG).show()
        }
    }
    return { uri ->
        selected = JSONObject().put("kind", uri.getQueryParameter("kind")).put("key", uri.getQueryParameter("key"))
            .put("source", uri.getQueryParameter("source").orEmpty()).toString()
        save.launch("私人阅读记录.wrreading")
    }
}
