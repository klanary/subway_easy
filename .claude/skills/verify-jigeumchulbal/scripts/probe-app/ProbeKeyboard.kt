package verify

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.inputmethodservice.InputMethodService
import android.util.Base64
import androidx.core.content.ContextCompat

/** adb는 한글을 못 친다. 방송으로 받은 글자(base64)를 진짜 입력기처럼 지금 칸에 넣는다. */
class ProbeKeyboard : InputMethodService() {
    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val connection = currentInputConnection ?: return
            val text = String(Base64.decode(intent.getStringExtra("b64"), Base64.DEFAULT))
            if (connection.commitText(text, 1)) resultCode = 1
        }
    }

    override fun onCreate() {
        super.onCreate()
        ContextCompat.registerReceiver(this, receiver, IntentFilter("verify.TEXT"), ContextCompat.RECEIVER_EXPORTED)
    }

    override fun onDestroy() {
        unregisterReceiver(receiver)
        super.onDestroy()
    }
}
