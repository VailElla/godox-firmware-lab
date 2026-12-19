package io.github.shengmojiaogexing.openflashtrigger

import android.app.Application
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/**
 * 应用级启动：在任何 Keypatch 模块导入前初始化内容包目录并加载已安装的固件内容包。
 * 这样固件规则更新无需重装 APK；核心/UI 改动仍通过 APK 自更新。
 */
class OpenFlashApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        try {
            if (!Python.isStarted()) Python.start(AndroidPlatform(this))
            val py = Python.getInstance()
            py.getModule("mobile_studio_api").callAttr("update_bootstrap_json", filesDir.absolutePath)
        } catch (_: Throwable) {
            // 更新中心不可用时不影响应用正常启动
        }
    }
}
