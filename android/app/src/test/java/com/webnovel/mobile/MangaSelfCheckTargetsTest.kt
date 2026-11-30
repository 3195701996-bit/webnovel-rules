package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Test

class MangaSelfCheckTargetsTest {
    private val visible = listOf("copymanga", "xkcd", "peppercarrot")

    @Test fun followsTheSelectedSourceEvenWithOldErrors() {
        assertEquals(listOf("xkcd"), mangaSelfCheckTargets("xkcd", visible, setOf("copymanga")))
    }

    @Test fun multiSourceFailureOnlyRechecksListedMobileSources() {
        assertEquals(listOf("copymanga", "peppercarrot"), mangaSelfCheckTargets(
            "", visible, setOf("peppercarrot", "copymanga", "copymanga_web")))
        assertEquals(emptyList<String>(), mangaSelfCheckTargets("", visible, setOf("_sources")))
        assertEquals(visible, mangaSelfCheckTargets("", visible, emptySet()))
    }
}
