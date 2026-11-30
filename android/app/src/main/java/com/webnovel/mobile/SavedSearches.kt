package com.webnovel.mobile

import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun SaveSearchButton(gateway: MangaSearchGateway, ep: EngineEndpoint, label: String,
                              enabled: Boolean = true, query: () -> JSONObject) {
    val scope = rememberCoroutineScope { Dispatchers.Main.immediate }
    val context = LocalContext.current
    var busy by remember { mutableStateOf(false) }
    TextButton(enabled = enabled && !busy, onClick = {
        val conditions = query()
        val snapshot = JSONObject().put("name", conditions.remove("name")).put("source_name", conditions.remove("source_name"))
            .put("query", conditions).toString()
        busy = true
        scope.launch {
            try {
                val result = gateway.httpPost(ep.port, "/api/saved-searches", snapshot)
                val message = if (result.ok) "已保存，可从书架重新打开"
                    else runCatching { JSONObject(result.body).getString("error") }.getOrDefault("保存失败，请重试")
                Toast.makeText(context, message, Toast.LENGTH_SHORT).show()
            } finally { busy = false }
        }
    }) { Text(label) }
}

@Composable
internal fun QueryFilter(label: String, value: String, options: List<Pair<String, String>>,
                         enabled: Boolean, select: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        TextButton(enabled = enabled, onClick = { expanded = true }) {
            Text(options.find { it.first == value }?.second ?: label)
        }
        DropdownMenu(expanded, { expanded = false }) {
            options.forEach { (key, title) ->
                DropdownMenuItem(text = { Text(if (value == key) "✓ $title" else title) },
                    onClick = { expanded = false; select(key) })
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun SavedSearchList(gateway: EngineGateway, ep: EngineEndpoint, onOpen: (Dest) -> Unit, back: () -> Unit) {
    var rows by remember { mutableStateOf(emptyList<JSONObject>()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope { Dispatchers.Main.immediate }
    LaunchedEffect(ep, attempt) {
        loading = true; error = ""
        val result = gateway.httpText(ep.port, "/api/saved-searches")
        val list = runCatching { JSONObject(result.body).getJSONArray("items") }.getOrNull()
        if (result.ok && list != null) rows = List(list.length()) { list.getJSONObject(it) }
        else error = "读取已保存的搜索失败（HTTP ${result.code}）"
        loading = false
    }
    Scaffold(topBar = { TopAppBar(title = { Text("已保存的搜索") },
        navigationIcon = { TextButton(onClick = back) { Text("返回") } }) }) { pad ->
        LazyColumn(Modifier.padding(pad).fillMaxSize(), contentPadding = PaddingValues(16.dp)) {
            if (error.isNotEmpty()) item {
                Text(error); TextButton(onClick = { attempt++ }) { Text("重试") }
            }
            if (loading) item { CircularProgressIndicator() }
            else if (rows.isEmpty() && error.isEmpty()) item { Text("还没有保存的搜索。可在搜索或分类页保存条件。") }
            items(rows, key = { it.getString("id") }) { row ->
                val id = row.getString("id")
                var removing by remember { mutableStateOf(false) }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(modifier = Modifier.weight(1f), onClick = {
                        onOpen(Dest.ReplaySearch(row.getJSONObject("query").toString()))
                    }) {
                        Column(Modifier.fillMaxWidth()) {
                            Text(row.getString("name"))
                            Text(row.getString("description"), style = MaterialTheme.typography.bodySmall)
                        }
                    }
                    TextButton(enabled = !removing, onClick = {
                        removing = true
                        scope.launch {
                            val result = gateway.httpDelete(ep.port, "/api/saved-searches/$id")
                            if (result.ok) rows = rows.filterNot { it.getString("id") == id }
                            else error = "移除失败，请重试"
                            removing = false
                        }
                    }) { Text("移除") }
                }
            }
        }
    }
}
