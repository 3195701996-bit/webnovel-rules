package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Test

class MindMapSelectionTest {
    @Test fun restoresSavedSelectionAndRebuildsRequestInOriginalOrder() {
        val previousState = """{"edition":"版𠀀","chapters":["urn:51","urn:1"],"topics":["闭合差","南岸"]}"""
        val selection = MindMapSelection.restore(previousState)
        assertEquals(MindMapSelection("版𠀀", listOf("urn:51", "urn:1"), listOf("闭合差", "南岸")), selection)
        assertEquals(selection, MindMapSelection.restore(selection.toJson().toString()))
        val empty = selection.copy(topics = emptyList())
        assertEquals(empty, MindMapSelection.restore(empty.toJson().toString()))
    }
}
