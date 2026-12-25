package io.github.klanary.jigeumchulbal.baselineprofile

import androidx.benchmark.macro.junit4.BaselineProfileRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class BaselineProfileGenerator {
    @get:Rule
    val rule = BaselineProfileRule()

    /** 앱이 켜질 때 쓰는 코드. 설치 파일 안에서도 앞에 모아 둔다. */
    @Test
    fun start() = rule.collect(packageName = targetApp, includeInStartupProfile = true) {
        openHome()
    }

    @Test
    fun startAndFindRoute() = rule.collect(packageName = targetApp) {
        openHome()
        findRoute()
    }
}
