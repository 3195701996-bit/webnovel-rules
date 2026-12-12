package com.webnovel.mobile

import androidx.compose.foundation.layout.size
import androidx.compose.ui.unit.dp
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.MenuBook
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag

/** Keep the title and two touch targets usable on narrow windows and large type. */
@Composable
internal fun ShelfToolbarActions(
    online: Boolean,
    pages: () -> Unit,
    search: () -> Unit,
    status: () -> Unit,
    shelves: () -> Unit,
    topics: () -> Unit,
    shortChapters: () -> Unit,
    imports: () -> Unit,
) {
    var expanded by rememberSaveable { mutableStateOf(false) }
    if (online) {
        IconButton(onClick = search, modifier = Modifier.size(48.dp).testTag("open_shelf_search")) {
            Icon(Icons.Filled.Search, contentDescription = "跨书目搜索")
        }
    } else {
        IconButton(onClick = pages, modifier = Modifier.size(48.dp).testTag("shelf_pages")) {
            Icon(Icons.AutoMirrored.Filled.MenuBook, contentDescription = "阅读页")
        }
    }
    androidx.compose.foundation.layout.Box {
        IconButton(onClick = { expanded = true }, modifier = Modifier.size(48.dp).testTag("shelf_tools")) {
            Icon(Icons.Filled.MoreVert, contentDescription = "书架工具")
        }
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            fun choose(action: () -> Unit) { expanded = false; action() }
            if (online) {
                DropdownMenuItem(text = { Text("导入与工具") }, onClick = { choose(imports) },
                    modifier = Modifier.testTag("shelf_import_tools"))
                DropdownMenuItem(text = { Text("阅读页") }, onClick = { choose(pages) },
                    modifier = Modifier.testTag("shelf_pages"))
                DropdownMenuItem(text = { Text("阅读状态") }, onClick = { choose(status) },
                    modifier = Modifier.testTag("open_reading_status"))
                DropdownMenuItem(text = { Text("书架分组") }, onClick = { choose(shelves) },
                    modifier = Modifier.testTag("open_personal_shelves"))
            } else {
                DropdownMenuItem(text = { Text("摘录主题") }, onClick = { choose(topics) })
                DropdownMenuItem(text = { Text("按时长选章") }, onClick = { choose(shortChapters) },
                    modifier = Modifier.testTag("open_short_chapters"))
            }
        }
    }
}
