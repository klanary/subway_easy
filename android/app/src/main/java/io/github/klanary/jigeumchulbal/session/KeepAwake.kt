package io.github.klanary.jigeumchulbal.session

import android.content.Context
import android.os.PowerManager

/**
 * 대기가 가장 길 때보다 조금 길게: 최대 대기 60분, 그 뒤 30분 안에 알릴 열차까지, 역까지 걷기 30분.
 * 놓아 주지 못한 경우에도 여기서 풀린다.
 */
private const val MAX_AWAKE_MS = 150 * 60_000L

/**
 * [work]가 도는 동안 화면이 꺼져도 CPU가 잠들지 않게 한다. 포그라운드 서비스만으로는 CPU가 잠들 수 있고,
 * 그러면 30초 조회가 멈춰 당겨진 열차를 놓친다.
 */
suspend fun keepingAwake(context: Context, work: suspend () -> Unit) {
    val lock = context.getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "jigeumchulbal:waiting")
    lock.setReferenceCounted(false)
    lock.acquire(MAX_AWAKE_MS)
    try {
        work()
    } finally {
        lock.release()
    }
}
