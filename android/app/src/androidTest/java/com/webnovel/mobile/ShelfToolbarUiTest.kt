package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class ShelfToolbarUiTest {
    @get:Rule val ui=createAndroidComposeRule<MainActivity>()

    private fun render(width:Int,height:Int,scale:Float,online:Boolean) {
        ui.activityRule.scenario.onActivity { activity ->
            activity.setContent {
                CompositionLocalProvider(LocalDensity provides Density(1f,scale)) {
                    Box(Modifier.wrapContentWidth(Alignment.Start,unbounded=true).width(width.dp).height(height.dp)
                        .consumeWindowInsets(WindowInsets.safeDrawing).testTag("shelf_toolbar_fixture")) {
                        var chosen by remember { mutableStateOf("") }
                        MaterialTheme(colorScheme=wnColorScheme(),typography=wnTypography()) {
                            ReaderRootScaffold(0,{},actions={
                                ShelfToolbarActions(online,{chosen="阅读页"},{chosen="搜索"},
                                    {chosen="阅读状态"},{chosen="书架分组"},{chosen="摘录主题"},{chosen="按时长选章"},{chosen="导入与工具"})
                            }) { padding -> Text("已打开：$chosen",Modifier.padding(padding)) }
                        }
                    }
                }
            }
        }
    }

    private fun titleAndTargets() {
        val layouts=mutableListOf<TextLayoutResult>()
        ui.onNodeWithTag("root_title").assertIsDisplayed().assertTextEquals("书架")
            .performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        assertEquals(1,layouts.single().lineCount)
        // CJK intrinsic widths can exceed their rounded integer box by a fraction of a pixel.
        // Check visible glyphs and ellipsis, rather than that rounding-sensitive overflow flag.
        assertFalse("Title was ellipsized",layouts.single().isLineEllipsized(0))
        assertEquals(2,layouts.single().getLineEnd(0,visibleEnd=true))
        assertTrue("Title lacks room for its glyphs",
            layouts.single().multiParagraph.maxIntrinsicWidth <= layouts.single().size.width + 1f)
        assertFalse("Title was clipped vertically",layouts.single().didOverflowHeight)
        val title=ui.onNodeWithTag("root_title").fetchSemanticsNode().boundsInRoot
        val more=ui.onNodeWithTag("shelf_tools").fetchSemanticsNode().boundsInRoot
        assertTrue(title.right<=more.left)
        assertTrue(more.width>=48f && more.height>=48f)
    }

    private fun screenshot(name:String) {
        val ctx=InstrumentationRegistry.getInstrumentation().targetContext
        val bitmap=ui.onNodeWithTag("shelf_toolbar_fixture").captureToImage().asAndroidBitmap()
        try { File(ctx.getExternalFilesDir(null),"$name.png").outputStream().use {
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG,100,it))
        } } finally { bitmap.recycle() }
    }

    @Test fun narrowLargeTypeAndLandscapeKeepTitleAndAllOnlineActions() {
        for((width,height,scale) in listOf(Triple(320,740,1f),Triple(320,740,2f),Triple(360,740,2f),Triple(740,320,2f))) {
            render(width,height,scale,true)
            screenshot("shelf-toolbar-before-$width-$height-$scale")
            titleAndTargets()
            val search=ui.onNodeWithTag("open_shelf_search").assertIsDisplayed()
            val bounds=search.fetchSemanticsNode().boundsInRoot
            assertTrue(bounds.width>=48f && bounds.height>=48f)
            search.performClick()
            ui.onNodeWithText("已打开：搜索").assertIsDisplayed()
            for((tag,label) in listOf("shelf_import_tools" to "导入与工具","shelf_pages" to "阅读页","open_reading_status" to "阅读状态","open_personal_shelves" to "书架分组")) {
                ui.rootShelfAction(tag).performScrollTo().assertIsDisplayed().performClick()
                ui.onNodeWithText("已打开：$label").assertIsDisplayed()
                ui.onNodeWithTag(tag).assertDoesNotExist()
            }
            screenshot("shelf-toolbar-$width-$height-$scale")
        }
    }

    @Test fun offlineShelfOffersLocalToolsWithoutOnlineSearch() {
        render(320,740,2f,false)
        screenshot("shelf-toolbar-before-offline-320-2")
        titleAndTargets()
        ui.onNodeWithTag("open_shelf_search").assertDoesNotExist()
        ui.onNodeWithTag("shelf_pages").performClick()
        ui.onNodeWithText("已打开：阅读页").assertIsDisplayed()
        ui.onNodeWithTag("shelf_tools").performClick()
        ui.onNodeWithText("摘录主题").performClick()
        ui.onNodeWithText("已打开：摘录主题").assertIsDisplayed()
        ui.rootShelfAction("open_short_chapters").performClick()
        ui.onNodeWithText("已打开：按时长选章").assertIsDisplayed()
        screenshot("shelf-toolbar-offline-320-2")
    }
}
