@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.MenuBook
import androidx.compose.material.icons.filled.Download
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

private enum class RootTab(val label: String, val icon: ImageVector, val tag: String) {
    Shelf("书架", Icons.AutoMirrored.Filled.MenuBook, "nav_shelf"),
    Browse("浏览", Icons.Filled.Search, "nav_browse"),
    Downloads("下载", Icons.Filled.Download, "nav_download"),
    Settings("设置", Icons.Filled.Settings, "nav_settings"),
}

@Composable
internal fun ReaderRootScaffold(
    selectedTab: Int,
    onSelectTab: (Int) -> Unit,
    actions: @Composable RowScope.() -> Unit,
    content: @Composable (PaddingValues) -> Unit,
) {
    BoxWithConstraints(Modifier.fillMaxSize().windowInsetsPadding(
        WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal)
    )) {
        val sideNavigation = maxWidth >= 600.dp
        val expanded = maxWidth >= 1200.dp
        val requesters = remember { RootTab.entries.associateWith { FocusRequester() } }
        var focusedTab by remember { mutableStateOf<RootTab?>(null) }
        // Capture keyboard focus before the old navigation leaves composition.
        val restoreTab = remember(sideNavigation, expanded) { focusedTab }
        LaunchedEffect(sideNavigation, expanded) {
            restoreTab?.let { requesters.getValue(it).requestFocus() }
        }
        val itemModifier: (RootTab) -> Modifier = { tab ->
            Modifier.testTag(tab.tag).focusRequester(requesters.getValue(tab)).onFocusChanged {
                if (it.isFocused) focusedTab = tab else if (focusedTab == tab) focusedTab = null
            }
        }
        Row(Modifier.fillMaxSize()) {
            if (sideNavigation) {
                RootSideNavigation(selectedTab, onSelectTab, expanded, itemModifier)
            }
            // Keep the content in the same composition slot as the window crosses a breakpoint.
            Scaffold(
                modifier = Modifier.weight(1f),
                topBar = {
                    TopAppBar(
                        title = { Text(RootTab.entries[selectedTab].label, Modifier.testTag("root_title"),
                            maxLines = 1, overflow = TextOverflow.Ellipsis) },
                        actions = actions,
                        colors = TopAppBarDefaults.topAppBarColors(
                            containerColor = WnColors.bg,
                            titleContentColor = WnColors.ink,
                            navigationIconContentColor = WnColors.ink,
                            actionIconContentColor = WnColors.accent,
                        ),
                    )
                },
                bottomBar = {
                    if (!sideNavigation) {
                        NavigationBar(modifier = Modifier.testTag("root_bottom_bar"),
                            containerColor = WnColors.surface, tonalElevation = 0.dp) {
                            for (tab in RootTab.entries) {
                                NavigationBarItem(
                                    modifier = itemModifier(tab),
                                    selected = tab.ordinal == selectedTab,
                                    onClick = { onSelectTab(tab.ordinal) },
                                    icon = { Icon(tab.icon, contentDescription = tab.label) },
                                    label = { Text(tab.label) },
                                    colors = NavigationBarItemDefaults.colors(
                                        indicatorColor = WnColors.accent.copy(alpha = 0.18f),
                                        selectedIconColor = WnColors.accent,
                                        selectedTextColor = WnColors.accent,
                                        unselectedIconColor = WnColors.inkDim,
                                        unselectedTextColor = WnColors.inkDim,
                                    ),
                                )
                            }
                        }
                    }
                },
                content = content,
            )
        }
    }
}

@Composable
private fun RootSideNavigation(
    selectedTab: Int,
    onSelectTab: (Int) -> Unit,
    expanded: Boolean,
    itemModifier: (RootTab) -> Modifier,
) {
    Surface(
        modifier = Modifier.fillMaxHeight().width(if (expanded) 224.dp else 80.dp)
            .testTag(if (expanded) "root_expanded_sidebar" else "root_navigation_rail"),
        color = WnColors.surface,
    ) {
        Column(
            Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Vertical))
                .verticalScroll(rememberScrollState()).selectableGroup()
                .padding(horizontal = if (expanded) 12.dp else 0.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            for (tab in RootTab.entries) {
                val selected = tab.ordinal == selectedTab
                val icon: @Composable () -> Unit = { Icon(tab.icon, contentDescription = tab.label) }
                val label: @Composable () -> Unit = { Text(tab.label) }
                if (expanded) {
                    NavigationDrawerItem(
                        modifier = itemModifier(tab),
                        selected = selected, onClick = { onSelectTab(tab.ordinal) }, icon = icon, label = label,
                        colors = NavigationDrawerItemDefaults.colors(
                            selectedContainerColor = WnColors.accent.copy(alpha = 0.18f),
                            unselectedContainerColor = Color.Transparent,
                            selectedIconColor = WnColors.accent, selectedTextColor = WnColors.accent,
                            unselectedIconColor = WnColors.inkDim, unselectedTextColor = WnColors.inkDim,
                        ),
                    )
                } else {
                    NavigationRailItem(
                        modifier = itemModifier(tab),
                        selected = selected, onClick = { onSelectTab(tab.ordinal) }, icon = icon, label = label,
                        colors = NavigationRailItemDefaults.colors(
                            indicatorColor = WnColors.accent.copy(alpha = 0.18f),
                            selectedIconColor = WnColors.accent, selectedTextColor = WnColors.accent,
                            unselectedIconColor = WnColors.inkDim, unselectedTextColor = WnColors.inkDim,
                        ),
                    )
                }
            }
        }
    }
}
