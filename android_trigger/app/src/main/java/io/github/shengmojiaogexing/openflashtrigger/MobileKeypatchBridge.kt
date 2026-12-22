package io.github.shengmojiaogexing.openflashtrigger

import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject

/**
 * Android 端 Chaquopy 真 Python keypatch 桥接层：
 * 直接在手机本地运行仓库内 100% 原版 keypatch/devices 模块与 flasher/auto_match.py，
 * 支持全 124+ 机型全部开关/下拉/实验选项的任意组合定制生成，与桌面版 OpenFlashStudio.exe 逐字节完全一致！
 */
object MobileKeypatchBridge {

    data class OptionChoice(val value: String, val label: String)

    data class DeviceOptionSpec(
        val id: String,
        val type: String,          // "bool" | "enum" | "select" | "int"
        val defaultVal: Any?,
        val label: String,
        val description: String,
        val risk: String,
        val choices: List<OptionChoice> = emptyList(),
        val minVal: Int = 0,
        val maxVal: Int = 3
    )

    data class FullDeviceMeta(
        val id: String,
        val name: String,
        val model: String,
        val role: String,
        val protocol: String,
        val ext: String,
        val version: String,
        val stockSha256: String,
        val expectedFilename: String,
        val urls: List<String>,
        val containerBuiltin: Boolean,
        val power: JSONObject,
        val identity: JSONObject,
        val capabilities: JSONObject,
        val options: List<DeviceOptionSpec>
    ) {
        val inputVersion: String
            get() = if (identity.optBoolean("matched")) identity.getString("input_version") else version

        fun panelSummary(values: Map<String, Any>): String {
            val parts = mutableListOf<String>()
            if (identity.optBoolean("matched")) {
                identity.optString("board").takeIf { it.isNotEmpty() }?.let { parts.add(it) }
                parts.add("底包 $inputVersion → 增强版 ${identity.optString("firmware_version")}")
            }
            val controls = capabilities.optJSONObject("controls") ?: return parts.joinToString(" · ")
            for (code in listOf("A03", "A04", "B06", "C02", "C03")) {
                val control = controls.optJSONObject(code) ?: continue
                val required = control.getJSONArray("requires")
                val missing = (0 until required.length()).map { required.getString(it) }
                    .filter { values[it] != true }
                val condition = control.optJSONObject("condition")
                val state = when {
                    condition != null && values[condition.getString("key")] != condition.getString("value") ->
                        condition.getString("hint")
                    missing.isNotEmpty() -> "需开启" + missing.joinToString("和") { key ->
                        "「${options.firstOrNull { it.id == key }?.label ?: key}」"
                    }
                    code == "B06" -> " P1–P${capabilities.getInt("preset_capacity")}"
                    required.length() == 0 -> "内置"
                    else -> "已编入"
                }
                parts.add(control.getString("label") + state)
            }
            return parts.joinToString(" · ")
        }

        fun toCatalogItem(): FirmwarePatcher.DeviceCatalogItem =
            FirmwarePatcher.DeviceCatalogItem(
                id = id,
                model = model,
                role = role,
                protocol = protocol,
                wrap = when (ext) {
                    ".dfu" -> "dfu"
                    ".fri" -> "fri"
                    else -> if (containerBuiltin) "g3_v2" else "raw"
                },
                ext = ext,
                version = version,
                stockSha256 = stockSha256,
                stockSize = 0,
                expectedFilename = expectedFilename,
                urls = urls
            )
    }

    @Volatile
    private var cachedDevices: List<FullDeviceMeta>? = null

    @Synchronized
    private fun pyModule(context: Context): PyObject {
        if (!Python.isStarted()) {
            Python.start(AndroidPlatform(context.applicationContext))
        }
        return Python.getInstance().getModule("mobile_studio_api")
    }

    fun loadAllDevices(context: Context): List<FullDeviceMeta> {
        cachedDevices?.let { return it }
        val jsonStr = pyModule(context).callAttr("list_devices_json").toString()
        val arr = JSONArray(jsonStr)
        val out = ArrayList<FullDeviceMeta>(arr.length())
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val urlsArr = o.optJSONArray("urls")
            val urls = mutableListOf<String>()
            if (urlsArr != null) {
                for (j in 0 until urlsArr.length()) urls.add(urlsArr.getString(j))
            }
            val optsArr = o.optJSONArray("options")
            val opts = mutableListOf<DeviceOptionSpec>()
            if (optsArr != null) {
                for (j in 0 until optsArr.length()) {
                    val oo = optsArr.getJSONObject(j)
                    val chArr = oo.optJSONArray("choices")
                    val choices = mutableListOf<OptionChoice>()
                    if (chArr != null) {
                        for (c in 0 until chArr.length()) {
                            val co = chArr.getJSONObject(c)
                            choices.add(OptionChoice(co.optString("value"), co.optString("label", co.optString("value"))))
                        }
                    }
                    opts.add(
                        DeviceOptionSpec(
                            id = oo.optString("id"),
                            type = oo.optString("type", "bool"),
                            defaultVal = oo.opt("default"),
                            label = oo.optString("label", oo.optString("id")),
                            description = oo.optString("description", ""),
                            risk = oo.optString("risk", ""),
                            choices = choices,
                            minVal = oo.optInt("min", 0),
                            maxVal = oo.optInt("max", 3)
                        )
                    )
                }
            }
            out.add(
                FullDeviceMeta(
                    id = o.getString("id"),
                    name = o.optString("name", o.getString("id")),
                    model = o.optString("model", o.getString("id")),
                    role = o.optString("role", "flash"),
                    protocol = o.optString("protocol", "G3"),
                    ext = o.optString("ext", ".bin"),
                    version = o.optString("version", ""),
                    stockSha256 = o.optString("stock_sha256", ""),
                    expectedFilename = o.optString("expected_filename", ""),
                    urls = urls,
                    containerBuiltin = o.optBoolean("container_builtin", false),
                    power = o.getJSONObject("power"),
                    identity = o.optJSONObject("identity") ?: JSONObject(),
                    capabilities = o.getJSONObject("capabilities"),
                    options = opts
                )
            )
        }
        cachedDevices = out
        return out
    }

    data class PowerChange(val patch: Map<String, Any>, val summary: String)

    /** Both clients consume the same tables. No Python/UI race while editing a device. */
    fun powerChange(meta: FullDeviceMeta, axis: String, value: String): PowerChange {
        val item = meta.power.getJSONObject(axis).getJSONObject(value)
        val patch = item.getJSONObject("patch")
        val fields = patch.keys().asSequence().associateWith { patch.get(it) }
        val actual = item.optString("actual")
        val label = when {
            actual == "stock" -> if (axis == "min_power") "原生下限" else "1/1"
            axis == "min_power" -> "1/$actual"
            else -> "$actual/1"
        }
        val summary = when (item.getString("status")) {
            "exact" -> label
            "range" -> "开放到 $label（包含请求档）"
            else -> "没有对应选项，保持当前值"
        }
        return PowerChange(fields, summary)
    }

    fun generateFirmware(
        context: Context,
        deviceId: String,
        stockBytes: ByteArray,
        key16: Int,
        arSecret: String,
        options: Map<String, Any>,
        makeContainer: Boolean
    ): FirmwarePatcher.GeneratedFirmware {
        val optJson = JSONObject().apply {
            options.forEach { (k, v) -> put(k, v) }
        }.toString()

        val res = pyModule(context).callAttr(
            "generate_firmware",
            deviceId,
            stockBytes,
            key16,
            arSecret,
            optJson,
            makeContainer
        )
        val ok = res.callAttr("get", "ok")?.toBoolean() ?: false
        if (!ok) {
            val err = res.callAttr("get", "error")?.toString() ?: "未知补丁错误"
            throw IllegalStateException(err)
        }
        val filename = res.callAttr("get", "filename")?.toString() ?: "${deviceId}_patched.bin"
        val model = res.callAttr("get", "model")?.toString() ?: deviceId
        val outBytes = res.callAttr("get", "bytes")?.toJava(ByteArray::class.java)
            ?: throw IllegalStateException("Python 返回字节流为空")
        val info = FirmwareProbe.inspect(outBytes, filename)
        return FirmwarePatcher.GeneratedFirmware(
            deviceId = deviceId,
            model = model,
            filename = filename,
            bytes = outBytes,
            info = info
        )
    }
}
