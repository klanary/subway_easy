package io.github.klanary.jigeumchulbal.ui.routine

import android.Manifest
import android.app.Application
import android.provider.Settings
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.activity.ComponentActivity
import androidx.test.core.app.ApplicationProvider
import io.github.klanary.jigeumchulbal.ui.common.Copy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.shadows.ShadowAlarmManager

/** 루틴을 저장하거나 켤 때: 정확한 알람이 막혀 있으면 루틴이 저절로 시작하지 못한다(2026-12-23 조사). */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class RoutinePermissionTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()
    private val results = mutableListOf<Boolean>()

    @Before fun allowNotifications() =
        shadowOf(ApplicationProvider.getApplicationContext<Application>()).grantPermissions(Manifest.permission.POST_NOTIFICATIONS)

    @After fun reset() = ShadowAlarmManager.setCanScheduleExactAlarms(true)

    private fun save(exactAllowed: Boolean) {
        ShadowAlarmManager.setCanScheduleExactAlarms(exactAllowed)
        rule.setContent {
            val ask = rememberRoutinePermission { results += it }
            TextButton(onClick = ask) { Text("저장") }
        }
        rule.onNodeWithText("저장").performClick()
    }

    @Test fun savesAtOnceWhenExactAlarmsAreAllowed() {
        save(exactAllowed = true)
        assertEquals(listOf(true), results)
        rule.onNodeWithText(Copy.ROUTINE_EXACT_ASK).assertDoesNotExist()
    }

    @Test fun explainsBeforeSavingWhenExactAlarmsAreBlocked() {
        save(exactAllowed = false)
        rule.onNodeWithText(Copy.ROUTINE_EXACT_ASK).assertIsDisplayed()
        assertEquals(emptyList<Boolean>(), results)
        rule.onNodeWithText(Copy.LATER).performClick()
        assertEquals(listOf(true), results) // 나중에 해도 루틴은 저장한다
        rule.onNodeWithText(Copy.ROUTINE_EXACT_ASK).assertDoesNotExist()
    }

    @Test fun opensTheAlarmSettings() {
        save(exactAllowed = false)
        rule.onNodeWithText(Copy.OPEN_SETTINGS).performClick()
        assertEquals(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, shadowOf(rule.activity).nextStartedActivity.action)
    }
}
