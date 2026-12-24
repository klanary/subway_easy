package io.github.klanary.jigeumchulbal.ui.linemap

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 여정을 고르고 고치는 조각. 노선도를 못 보는 사람도 검색으로 다 할 수 있어야 한다. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class TripSheetTest {
    @get:Rule val rule = createComposeRule()
    private val mapo = StationRef("마포", "마포")
    private val gangnam = StationRef("강남", "강남")
    private val picked = mutableListOf<TripRole>()

    private fun choosing(trip: TripDraft, actions: TripActions = TripActions(pick = { picked += it }), onSearch: () -> Unit = {}, onLocate: () -> Unit = {}) =
        rule.setContent { AppTheme { ChoosingSheet(trip, null, actions, onSearch, onLocate) } }

    @Test fun chosenOriginSitsInItsSlotAndTheOthersAreOpen() {
        var searched = 0
        choosing(TripDraft(from = mapo), onSearch = { searched++ })
        rule.onNodeWithText("마포").assertExists()
        rule.onNodeWithText(Copy.FROM_HERE).assertDoesNotExist()
        rule.onNodeWithContentDescription(Copy.REMOVE_VIA).assertDoesNotExist()
        for (slot in listOf(Copy.ORIGIN, Copy.VIA, Copy.DEST)) rule.onNodeWithText(slot).performClick()
        assertEquals(listOf(TripRole.FROM, TripRole.VIA, TripRole.TO), picked)
        rule.onNodeWithText(Copy.SEARCH_STATION).performClick()
        assertEquals(1, searched)
    }

    @Test fun chosenViaCanBeRemoved() {
        var removed = 0
        choosing(TripDraft(from = mapo, via = gangnam), TripActions(removeVia = { removed++ }))
        rule.onNodeWithText("강남").assertExists()
        rule.onNodeWithContentDescription(Copy.REMOVE_VIA).performClick()
        assertEquals(1, removed)
    }

    @Test fun missingOriginCanBeTheCurrentLocation() {
        var used = 0
        choosing(TripDraft(to = gangnam), onLocate = { used++ })
        rule.onNodeWithText(Copy.FROM_HERE).performClick()
        assertEquals(1, used)
    }
}
