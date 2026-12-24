package io.github.klanary.jigeumchulbal.ui.common

import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import io.github.klanary.jigeumchulbal.ui.theme.Spacing

/** 이보다 낮은 화면(가로로 든 폰)에서는 아래에 붙인 버튼이 답을 가린다. */
private const val SHORT_SCREEN_DP = 440

/** 홈 시트 한 단계의 틀: 내용은 스크롤하고, 다음에 할 일([footer])은 늘 아래에 보인다. 낮은 화면에서는 내용 끝에 붙는다. */
@Composable
fun SheetLayout(footer: (@Composable () -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    val short = LocalConfiguration.current.screenHeightDp < SHORT_SCREEN_DP
    val scroll = Modifier.verticalScroll(rememberScrollState())
    Column(Modifier.fillMaxWidth().navigationBarsPadding().then(if (short) scroll else Modifier)) {
        Column(
            (if (short) Modifier else Modifier.weight(1f, fill = false).then(scroll))
                .padding(horizontal = Spacing.l).padding(top = Spacing.xs, bottom = Spacing.m),
            verticalArrangement = Arrangement.spacedBy(Spacing.m),
            content = content,
        )
        if (footer != null) {
            HorizontalDivider()
            footer()
        }
    }
}
