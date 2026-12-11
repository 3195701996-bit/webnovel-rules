package com.webnovel.mobile

import android.view.ViewGroup
import androidx.compose.ui.test.junit4.AndroidComposeTestRule
import androidx.test.ext.junit.rules.ActivityScenarioRule

/** Use the activity already shipped in the signed APK, without adding a test
 * activity to production or trying to launch across application processes. */
internal fun AndroidComposeTestRule<ActivityScenarioRule<MainActivity>, MainActivity>.prepareEmptyReleaseHost() {
    activityRule.scenario.onActivity { activity ->
        activity.findViewById<ViewGroup>(android.R.id.content).removeAllViews()
    }
}
