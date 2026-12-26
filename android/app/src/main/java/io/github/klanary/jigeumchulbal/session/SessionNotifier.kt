package io.github.klanary.jigeumchulbal.session

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import io.github.klanary.jigeumchulbal.R
import java.util.concurrent.atomic.AtomicInteger

/** 진행 중 알림은 이 id 하나를 계속 고쳐 쓴다. 대기 서비스도 같은 id로 포그라운드 알림을 띄운다. */
const val ONGOING_NOTIFICATION_ID = 1

/** 출발·하차 알림은 id 100부터 최근 50개를 돌려 쓴다. */
const val ALERT_ID_BASE = 100
const val ALERT_SLOTS = 50

/** 루틴 소식에 붙이는 표시. 지금 통학 알림을 꺼도 지우지 않는다. */
private const val ROUTINE_TAG = "routine"

/**
 * 세션 알림을 안드로이드 알림으로 보인다(스펙 8.2~8.5). 알림을 누르면 홈 시트의 통학 알림이 열리고,
 * 진행 중 알림의 버튼은 [SessionActionReceiver]로 간다.
 * 알림 권한이 없으면 시스템이 알림을 조용히 버린다(그런 세션은 앱 안 모드라 여기까지 오지 않는다).
 */
class SessionNotifier(
    private val context: Context,
    private val scheduler: AlarmScheduler,
) : SessionNotifierPort {
    private val manager = context.getSystemService(NotificationManager::class.java)
    private val alertCount = AtomicInteger()

    override fun showOngoing(state: SessionState, now: Long) {
        val content = ongoingContent(state, now, scheduler.canScheduleExact())
        if (content == null) clearOngoing() else manager.notify(ONGOING_NOTIFICATION_ID, ongoing(content))
    }

    override fun clearOngoing() = manager.cancel(ONGOING_NOTIFICATION_ID)

    override fun alert(content: AlertContent) {
        val (title, text) = alertText(content)
        val builder = Notification.Builder(context, CHANNEL_ALERTS)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setContentIntent(openSessionPendingIntent(context))
            .setAutoCancel(true)
        val tag = ROUTINE_TAG.takeIf { content is AlertContent.RoutineSkipped || content is AlertContent.RoutineFailed }
        manager.notify(tag, ALERT_ID_BASE + alertCount.getAndIncrement() % ALERT_SLOTS, builder.build())
    }

    override fun clearAlerts() = manager.activeNotifications
        .filter { it.tag == null && it.id >= ALERT_ID_BASE }
        .forEach { manager.cancel(it.id) }

    /** 대기 서비스가 startForeground에 쓴다. 세션이 그새 끝났어도 띄울 알림은 있어야 한다. */
    fun foregroundNotification(state: SessionState, now: Long): Notification =
        ongoing(ongoingContent(state, now, scheduler.canScheduleExact()) ?: CLEARING_UP)

    private fun ongoing(content: OngoingContent): Notification {
        val builder = Notification.Builder(context, CHANNEL_ONGOING)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(content.title)
            .setContentText(content.text)
            .setSubText(content.subText)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setContentIntent(openSessionPendingIntent(context))
        content.countdownTo?.let {
            // 시스템이 남은 시간을 직접 세므로 앱이 꺼져 있어도 갱신된다(스펙 8.3).
            builder.setWhen(it).setShowWhen(true).setUsesChronometer(true).setChronometerCountDown(true)
        }
        content.actions.forEach { action ->
            val icon = Icon.createWithResource(context, R.drawable.ic_notification)
            builder.addAction(Notification.Action.Builder(icon, action.label, actionIntent(action)).build())
        }
        return builder.build()
    }

    private fun actionIntent(action: SessionAction): PendingIntent = PendingIntent.getBroadcast(
        context,
        action.requestCode,
        Intent(action.intentAction).setClass(context, SessionActionReceiver::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )
}
