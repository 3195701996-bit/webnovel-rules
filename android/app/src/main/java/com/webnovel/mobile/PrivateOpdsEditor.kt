package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Edits the owner's remote server connection, without creating reader accounts. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun PrivateOpdsEditor(gateway: EngineGateway, ep: EngineEndpoint, previous: JSONObject?,
                                close: () -> Unit, busyChanged: (Boolean) -> Unit = {}, saved: (JSONObject) -> Unit) {
    var name by rememberSaveable { mutableStateOf(previous?.optString("name").orEmpty()) }
    var url by rememberSaveable { mutableStateOf(previous?.optString("url").orEmpty()) }
    var username by rememberSaveable { mutableStateOf(previous?.optString("username").orEmpty()) }
    var auth by rememberSaveable { mutableStateOf(previous?.optString("auth") ?: "basic") }
    // Never place a server password/token in the Activity's saved instance state.
    var secret by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    BackHandler(enabled = !busy, onBack = close)
    Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)) {
        TextButton(enabled = !busy, onClick = close) { Text("返回在线书目") }
        Text(if (previous == null) "添加私人书目" else "修改私人连接", style = MaterialTheme.typography.headlineSmall)
        OutlinedTextField(name, { name = it }, enabled = !busy, singleLine = true, label = { Text("连接名称") },
            modifier = Modifier.fillMaxWidth().testTag("opds_private_name"))
        OutlinedTextField(url, { url = it }, enabled = !busy, singleLine = true, label = { Text("私人 OPDS 地址") },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            modifier = Modifier.fillMaxWidth().testTag("opds_private_url"))
        Text("服务器认证", style = MaterialTheme.typography.titleSmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            for ((key, label) in listOf("basic" to "账号密码", "bearer" to "访问令牌", "api_key" to "API 密钥", "none" to "不需要认证")) {
                FilterChip(selected = auth == key, enabled = !busy, onClick = { auth = key; secret = "" }, label = { Text(label) })
            }
        }
        if (auth == "basic") OutlinedTextField(username, { username = it }, enabled = !busy, singleLine = true,
            label = { Text("服务器用户名") }, modifier = Modifier.fillMaxWidth().testTag("opds_private_username"))
        if (auth != "none") {
            OutlinedTextField(secret, { secret = it }, enabled = !busy, singleLine = true,
                label = { Text(when (auth) { "bearer" -> "服务器访问令牌"; "api_key" -> "服务器 API 密钥"; else -> "服务器密码" }) },
                visualTransformation = PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                modifier = Modifier.fillMaxWidth().testTag("opds_private_secret"))
            if (previous != null) Text("留空沿用原凭据；更换服务器或用户名时需重新填写。", style = MaterialTheme.typography.bodySmall)
        }
        Text("仅连接你有权访问的书目。推荐 HTTPS；局域网也可填写 HTTP 加内网 IP。", style = MaterialTheme.typography.bodySmall)
        if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        Button(enabled = !busy && name.isNotBlank() && url.isNotBlank() &&
            (auth == "none" || previous != null || secret.isNotEmpty()) && (auth != "basic" || username.isNotBlank()),
            modifier = Modifier.fillMaxWidth().testTag("opds_private_save"), onClick = {
                busy = true; busyChanged(true); error = ""
                val payload = JSONObject().put("name", name.trim()).put("url", url.trim()).put("auth", auth)
                    .put("username", username).put("secret", secret)
                previous?.let {
                    payload.put("id", it.getString("id")).put("revision", it.getInt("revision"))
                }
                scope.launch {
                    try {
                        val item = gateway.httpPost(ep.port, "/api/opds/connections", payload.toString()).catalogData().getJSONObject("item")
                        secret = ""; saved(item)
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (failure: Exception) { error = failure.message ?: "无法保存私人连接" }
                    finally { busy = false; busyChanged(false) }
                }
            }) { Text(if (busy) "正在验证书目…" else "保存并打开") }
    }
}
