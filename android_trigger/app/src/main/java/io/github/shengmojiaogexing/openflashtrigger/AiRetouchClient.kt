package io.github.shengmojiaogexing.openflashtrigger

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

/**
 * ZHUANG-AI v4.1.2 全渠道手机修图引擎（5 大生图渠道 + 38 条 NB3 原子快速修图 + 69 条精修预设）：
 * 1. GRS 云端（Nano Banana 3/2.1/2/Pro + GPT Image 2.6/2.5/2，/v1/api/generate + /v1/api/result?id=）
 * 2. 墨墨API（https://api.momoapi.icu，[Mo]/[O]/[yu]/[神秘小渠道1] + GPT + Seedream 5.5 + MJ）
 * 3. Google AI Studio 官方直连（generativelanguage.googleapis.com，Gemini 原生 generateContent）
 * 4. Vertex AI 企业节点（aiplatform.googleapis.com，Express Key 或 GCP Bearer Token）
 * 5. New API 中转（Gemini 原生 generateContent -> OpenAI images/edits -> chat/completions 自动回退）
 */
object AiRetouchClient {

    enum class Provider(val title: String, val shortTitle: String, val defaultUrl: String, val defaultModel: String) {
        GRS("GRS 云端", "GRS", "https://grsai.dakka.com.cn", "nano-banana-3"),
        MOMO("墨墨API", "墨墨", "https://api.momoapi.icu", "[Mo]nano-banana3"),
        GOOGLE("Google AI Studio", "AI Studio", "https://generativelanguage.googleapis.com", "gemini-nano-banana-3"),
        VERTEX("Vertex AI", "Vertex", "https://aiplatform.googleapis.com", "gemini-nano-banana-3"),
        NEWAPI("New API 中转", "New API", "http://127.0.0.1:3000", "gemini-nano-banana-3")
    }

    val GRS_MODELS = listOf(
        "nano-banana-3",
        "nano-banana-2.1",
        "nano-banana-2",
        "nano-banana-pro",
        "nano-banana-pro-vt",
        "nano-banana-2-cl",
        "nano-banana-2-2k-cl",
        "nano-banana-2-4k-cl",
        "nano-banana-fast",
        "gpt-image-2.6",
        "gpt-image-2.6-sunburst",
        "gpt-image-2.6-flare",
        "gpt-image-2.5",
        "gpt-image-2.5-sunburst",
        "gpt-image-2.5-flare",
        "gpt-image-2",
        "gpt-image-2-vip"
    )

    val MOMO_MODELS = listOf(
        "[Mo]nano-banana3",
        "[Mo]nano-banana-pro",
        "[O]nano-banana-pro",
        "[yu]gemini-nano-banana-3",
        "[Mo]nano-banana2",
        "[O]nano-banana2",
        "[O]nano-banana-2.1",
        "[yu]gemini-nano-banana-2.1",
        "[神秘小渠道1]nano-banana-2.1",
        "[神秘小渠道1]gemini-3-pro-image-preview",
        "[yu]gemini-3-pro-image-preview",
        "[yu]gemini-3.1-flash-image-preview",
        "[神秘小渠道1]gemini-3.1-flash-image-preview",
        "gpt-image-2.6-flare",
        "gpt-image-2.6-sunburst",
        "gpt-image-2.5-flare",
        "gpt-image-2.5-sunburst",
        "gpt-image-2",
        "seedream-5.5",
        "midjourney"
    )

    val GOOGLE_MODELS = listOf(
        "gemini-nano-banana-3",
        "gemini-nano-banana-2.1",
        "gemini-3-pro-image",
        "gemini-3.1-flash-lite-image",
        "gemini-3.1-flash-image"
    )

    val NEWAPI_DEFAULT_MODELS = listOf(
        "gemini-nano-banana-3",
        "gemini-nano-banana-2.1",
        "gemini-3-pro-image",
        "gpt-image-1"
    )

    fun defaultModelsFor(provider: Provider): List<String> = when (provider) {
        Provider.GRS -> GRS_MODELS
        Provider.MOMO -> MOMO_MODELS
        Provider.GOOGLE, Provider.VERTEX -> GOOGLE_MODELS
        Provider.NEWAPI -> NEWAPI_DEFAULT_MODELS
    }

    val RESOLUTIONS = listOf("auto", "1K", "2K", "3K", "4K", "8K")
    val ASPECT_RATIOS = listOf("auto", "1:1", "3:4", "4:3", "2:3", "3:2", "9:16", "16:9")

    /** ZHUANG-AI Lumina 快速工作台 7 大专业修图快捷短语 */
    val QUICK_CHIPS = listOf(
        "不加对比度" to "Keep original global contrast, gamma, and black point matched to the input—zero contrast boost, zero crushed shadows, and zero S-curve darkening.",
        "保留真实纹理" to "完整保留皮肤毛孔与原生材质纹理",
        "自然光影过渡" to "与周围环境光影、色温和影调无缝自然过渡",
        "主体不变" to "严格保持人物五官神态与未指定区域完全不变",
        "电影柔光" to "柔和通透的电影级漫反射光影",
        "去除杂乱背景" to "背景干净整洁、自然景深虚化",
        "商业质感" to "高端商业摄影质感，画面干净克制无塑料感"
    )

    data class Preset(
        val name: String,
        val prompt: String,
        val category: String,
        val custom: Boolean = false
    )

    data class QuickCategory(val id: String, val name: String)

    data class QuickPreset(
        val id: String,
        val name: String,
        val category: String,
        val summary: String,
        val verified: Boolean,
        val prompt: String
    )

    data class QuickPresetPack(
        val categories: List<QuickCategory>,
        val presets: List<QuickPreset>
    )

    data class GenLog(
        val time: String,
        val provider: String,
        val model: String,
        val ok: Boolean,
        val status: String,
        val prompt: String
    )

    data class RetouchResult(
        val ok: Boolean,
        val bitmap: Bitmap? = null,
        val message: String = ""
    )

    private const val CUSTOM_PRESETS_PREF = "dream_custom_presets_json"
    private const val LOGS_PREF = "dream_gen_logs_json"
    private val MD_DATA_URI_RE = Regex("data:image/[a-zA-Z0-9.+-]+;base64,([A-Za-z0-9+/=\\r\\n]+)")
    private val MD_HTTP_IMG_RE = Regex("https?://[^\\s)\"']+\\.(?:png|jpe?g|webp)(?:\\?[^\\s)\"']*)?", RegexOption.IGNORE_CASE)

    fun loadQuickPresets(ctx: Context): QuickPresetPack {
        return runCatching {
            val raw = ctx.assets.open("zhuang_quick_presets.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
            val root = JSONObject(raw)
            val catsArr = root.optJSONArray("categories") ?: JSONArray()
            val cats = (0 until catsArr.length()).map { i ->
                val o = catsArr.getJSONObject(i)
                QuickCategory(o.getString("id"), o.getString("name"))
            }
            val presArr = root.optJSONArray("presets") ?: JSONArray()
            val pres = (0 until presArr.length()).map { i ->
                val o = presArr.getJSONObject(i)
                QuickPreset(
                    id = o.optString("id"),
                    name = o.optString("name"),
                    category = o.optString("category"),
                    summary = o.optString("summary"),
                    verified = o.optBoolean("verified", false),
                    prompt = o.optString("prompt")
                )
            }
            QuickPresetPack(cats, pres)
        }.getOrElse { QuickPresetPack(emptyList(), emptyList()) }
    }

    fun loadPresets(ctx: Context): List<Preset> {
        val list = ArrayList<Preset>()
        runCatching {
            val sp = ctx.getSharedPreferences("godox_dream_native", Context.MODE_PRIVATE)
            val arr = JSONArray(sp.getString(CUSTOM_PRESETS_PREF, "[]") ?: "[]")
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val name = o.optString("name").trim()
                val prompt = o.optString("prompt").trim()
                val cat = o.optString("category", "自定义").trim().ifEmpty { "自定义" }
                if (name.isNotEmpty() && prompt.isNotEmpty()) list.add(Preset(name, prompt, cat, custom = true))
            }
        }
        runCatching {
            val raw = ctx.assets.open("yushe.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
            val arr = JSONArray(raw)
            for (i in 0 until arr.length()) {
                val obj = arr.getJSONObject(i)
                val name = obj.optString("name").trim()
                val prompt = obj.optString("prompt").trim()
                val cat = obj.optString("category", "一键综合").trim().ifEmpty { "一键综合" }
                if (name.isNotEmpty() && prompt.isNotEmpty()) list.add(Preset(name, prompt, cat, custom = false))
            }
        }
        return list
    }

    fun saveCustomPreset(ctx: Context, name: String, prompt: String, category: String = "自定义") {
        val cleanName = name.trim()
        val cleanPrompt = prompt.trim()
        if (cleanName.isEmpty() || cleanPrompt.isEmpty()) return
        val sp = ctx.getSharedPreferences("godox_dream_native", Context.MODE_PRIVATE)
        val arr = runCatching { JSONArray(sp.getString(CUSTOM_PRESETS_PREF, "[]") ?: "[]") }.getOrElse { JSONArray() }
        val next = JSONArray()
        next.put(JSONObject().put("name", cleanName).put("prompt", cleanPrompt).put("category", category))
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            if (o.optString("name") != cleanName) next.put(o)
        }
        sp.edit().putString(CUSTOM_PRESETS_PREF, next.toString()).apply()
    }

    fun deleteCustomPreset(ctx: Context, name: String): Boolean {
        val sp = ctx.getSharedPreferences("godox_dream_native", Context.MODE_PRIVATE)
        val arr = runCatching { JSONArray(sp.getString(CUSTOM_PRESETS_PREF, "[]") ?: "[]") }.getOrElse { JSONArray() }
        val next = JSONArray()
        var removed = false
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            if (o.optString("name") == name) removed = true else next.put(o)
        }
        if (removed) sp.edit().putString(CUSTOM_PRESETS_PREF, next.toString()).apply()
        return removed
    }

    fun appendLog(ctx: Context, provider: String, model: String, ok: Boolean, status: String, prompt: String) {
        val sp = ctx.getSharedPreferences("godox_dream_native", Context.MODE_PRIVATE)
        val arr = runCatching { JSONArray(sp.getString(LOGS_PREF, "[]") ?: "[]") }.getOrElse { JSONArray() }
        val next = JSONArray()
        val now = SimpleDateFormat("MM-dd HH:mm:ss", Locale.US).format(Date())
        next.put(JSONObject().apply {
            put("time", now); put("provider", provider); put("model", model)
            put("ok", ok); put("status", status); put("prompt", prompt)
        })
        for (i in 0 until minOf(arr.length(), 79)) arr.optJSONObject(i)?.let { next.put(it) }
        sp.edit().putString(LOGS_PREF, next.toString()).apply()
    }

    fun loadLogs(ctx: Context): List<GenLog> {
        val sp = ctx.getSharedPreferences("godox_dream_native", Context.MODE_PRIVATE)
        val arr = runCatching { JSONArray(sp.getString(LOGS_PREF, "[]") ?: "[]") }.getOrElse { JSONArray() }
        return (0 until arr.length()).mapNotNull { i ->
            val o = arr.optJSONObject(i) ?: return@mapNotNull null
            GenLog(o.optString("time"), o.optString("provider"), o.optString("model"), o.optBoolean("ok"), o.optString("status"), o.optString("prompt"))
        }
    }

    fun clearLogs(ctx: Context) {
        ctx.getSharedPreferences("godox_dream_native", Context.MODE_PRIVATE).edit().putString(LOGS_PREF, "[]").apply()
    }

    fun galleryDir(ctx: Context): File = File(ctx.filesDir, "dream_gallery").apply { if (!exists()) mkdirs() }

    fun saveToLocalGallery(ctx: Context, bmp: Bitmap): File? = runCatching {
        val file = File(galleryDir(ctx), "dream_${System.currentTimeMillis()}.jpg")
        FileOutputStream(file).use { bmp.compress(Bitmap.CompressFormat.JPEG, 94, it) }
        file
    }.getOrNull()

    fun listLocalGallery(ctx: Context): List<File> =
        galleryDir(ctx).listFiles { f -> f.isFile && f.name.endsWith(".jpg", ignoreCase = true) }
            ?.sortedByDescending { it.lastModified() } ?: emptyList()

    fun clearLocalGallery(ctx: Context) { listLocalGallery(ctx).forEach { runCatching { it.delete() } } }

    fun fetchModels(provider: Provider, baseUrl: String, apiKey: String): List<String> {
        if (apiKey.isBlank()) return defaultModelsFor(provider)
        if (provider == Provider.GRS || provider == Provider.GOOGLE || provider == Provider.VERTEX) {
            return defaultModelsFor(provider)
        }
        return runCatching {
            val root = normalizeBaseUrl(baseUrl.ifBlank { provider.defaultUrl })
            val conn = (URL("$root/v1/models").openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"; connectTimeout = 10_000; readTimeout = 10_000
                setRequestProperty("Authorization", "Bearer $apiKey")
            }
            val code = conn.responseCode
            val body = if (code in 200..299) conn.inputStream.bufferedReader().use { it.readText() } else ""
            conn.disconnect()
            val arr = JSONObject(body).optJSONArray("data") ?: return defaultModelsFor(provider)
            val out = ArrayList<String>()
            for (i in 0 until arr.length()) {
                val id = arr.optJSONObject(i)?.optString("id")?.trim().orEmpty()
                if (id.isNotEmpty()) out.add(id)
            }
            if (out.isEmpty()) defaultModelsFor(provider) else out
        }.getOrElse { defaultModelsFor(provider) }
    }

    fun fetchNewApiModels(baseUrl: String, apiKey: String): List<String> = fetchModels(Provider.NEWAPI, baseUrl, apiKey)

    fun encodeBitmapJpeg(bmp: Bitmap, maxSide: Int = 1600, quality: Int = 92): ByteArray {
        val w = bmp.width; val h = bmp.height
        val scaled = if (w > maxSide || h > maxSide) {
            val s = maxSide.toFloat() / maxOf(w, h).toFloat()
            Bitmap.createScaledBitmap(bmp, (w * s).toInt().coerceAtLeast(1), (h * s).toInt().coerceAtLeast(1), true)
        } else bmp
        val out = ByteArrayOutputStream()
        scaled.compress(Bitmap.CompressFormat.JPEG, quality, out)
        if (scaled !== bmp) scaled.recycle()
        return out.toByteArray()
    }

    fun normalizeBaseUrl(raw: String): String {
        var u = raw.trim().trimEnd('/')
        if (u.endsWith("/v1", ignoreCase = true)) u = u.dropLast(3)
        if (u.endsWith("/v1beta", ignoreCase = true)) u = u.dropLast(7)
        return u
    }

    fun testConnection(provider: Provider, baseUrl: String, apiKey: String): Pair<Boolean, String> {
        if (apiKey.isBlank()) return Pair(false, "API KEY 为空")
        return runCatching {
            val root = normalizeBaseUrl(baseUrl.ifBlank { provider.defaultUrl })
            when (provider) {
                Provider.GRS -> {
                    val conn = (URL("$root/client/openapi/getAPIKeyCredits").openConnection() as HttpURLConnection).apply {
                        requestMethod = "POST"; doOutput = true; connectTimeout = 10_000; readTimeout = 10_000
                        setRequestProperty("Authorization", "Bearer $apiKey")
                        setRequestProperty("Content-Type", "application/json")
                    }
                    conn.outputStream.use { it.write("""{"apiKey":"$apiKey"}""".toByteArray(Charsets.UTF_8)) }
                    val code = conn.responseCode
                    val body = runCatching { (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: "" }.getOrDefault("")
                    conn.disconnect()
                    if (code !in 200..299) return@runCatching Pair(false, "HTTP $code · ${body.take(80)}")
                    val j = runCatching { JSONObject(body) }.getOrNull()
                    if ((j?.optInt("code", 0) ?: 0) != 0) return@runCatching Pair(false, "GRS ERR: ${j?.optString("msg", body.take(80))}")
                    val credits = j?.optJSONObject("data")?.optLong("credits", -1L) ?: -1L
                    Pair(true, if (credits >= 0) "GRS 连通 · 积分 $credits" else "GRS 连通 ($code)")
                }
                Provider.GOOGLE -> {
                    val conn = (URL("$root/v1beta/models").openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"; connectTimeout = 10_000; readTimeout = 10_000
                        setRequestProperty("x-goog-api-key", apiKey.trim())
                    }
                    val code = conn.responseCode
                    conn.disconnect()
                    if (code in 200..299) Pair(true, "AI Studio 连通 ($code)") else Pair(false, "AI Studio HTTP $code")
                }
                Provider.VERTEX -> {
                    val keyClean = apiKey.trim()
                    val conn = (URL("$root/v1/publishers/google/models").openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"; connectTimeout = 10_000; readTimeout = 10_000
                        if (keyClean.startsWith("ya29.") || keyClean.startsWith("Bearer ", ignoreCase = true)) {
                            setRequestProperty("Authorization", if (keyClean.startsWith("Bearer ", true)) keyClean else "Bearer $keyClean")
                        } else {
                            setRequestProperty("x-goog-api-key", keyClean)
                        }
                    }
                    val code = conn.responseCode
                    conn.disconnect()
                    if (code in 200..299 || code == 404) Pair(true, "Vertex AI 节点可达 ($code)") else Pair(false, "Vertex HTTP $code")
                }
                Provider.MOMO, Provider.NEWAPI -> {
                    val conn = (URL("$root/v1/models").openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"; connectTimeout = 10_000; readTimeout = 10_000
                        setRequestProperty("Authorization", "Bearer $apiKey")
                    }
                    val code = conn.responseCode
                    val body = runCatching { (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: "" }.getOrDefault("")
                    conn.disconnect()
                    if (code in 200..299) Pair(true, "${provider.shortTitle} 连通 ($code)") else Pair(false, "HTTP $code · ${body.take(80)}")
                }
            }
        }.getOrElse { Pair(false, "ERR: ${it.message}") }
    }

    fun retouchImage(
        provider: Provider,
        baseUrl: String,
        apiKey: String,
        model: String,
        imageSize: String,
        aspectRatio: String = "auto",
        sourceBitmap: Bitmap,
        extraRefBitmaps: List<Bitmap> = emptyList(),
        prompt: String,
        onProgress: (Int, String) -> Unit
    ): RetouchResult {
        if (apiKey.isBlank()) return RetouchResult(false, message = "请先在设置中填写 ${provider.title} 的 API Key")
        if (prompt.isBlank()) return RetouchResult(false, message = "提示词不能为空")

        val jpeg = encodeBitmapJpeg(sourceBitmap)
        val extraJpegs = extraRefBitmaps.take(4).map { encodeBitmapJpeg(it, maxSide = 1280, quality = 86) }
        val root = normalizeBaseUrl(baseUrl.ifBlank { provider.defaultUrl })
        val mdl = model.trim().ifBlank { provider.defaultModel }
        val res = imageSize.ifBlank { "auto" }
        val ar = aspectRatio.ifBlank { "auto" }

        return runCatching {
            when (provider) {
                Provider.GRS -> callGrsGenerate(root, apiKey, mdl, res, ar, jpeg, extraJpegs, prompt, onProgress)
                Provider.GOOGLE -> callGeminiNative(root, apiKey, mdl, res, ar, jpeg, extraJpegs, prompt, isVertex = false, onProgress = onProgress)
                Provider.VERTEX -> callGeminiNative(root, apiKey, mdl, res, ar, jpeg, extraJpegs, prompt, isVertex = true, onProgress = onProgress)
                Provider.MOMO, Provider.NEWAPI -> callRelaySmart(provider, root, apiKey, mdl, res, ar, jpeg, extraJpegs, prompt, onProgress)
            }
        }.getOrElse { RetouchResult(false, message = "ERR: ${it.message}") }
    }

    private fun callGeminiNative(
        root: String,
        apiKey: String,
        model: String,
        imageSize: String,
        aspectRatio: String,
        jpeg: ByteArray,
        extraJpegs: List<ByteArray>,
        prompt: String,
        isVertex: Boolean,
        onProgress: (Int, String) -> Unit
    ): RetouchResult {
        onProgress(15, "UPLOAD")
        val safeModel = URLEncoder.encode(model.removePrefix("models/").trim(), "UTF-8")
        val endpoint = if (isVertex) {
            "$root/v1/publishers/google/models/$safeModel:generateContent"
        } else {
            "$root/v1beta/models/$safeModel:generateContent"
        }

        val parts = JSONArray().apply {
            put(JSONObject().put("text", prompt))
            put(JSONObject().put("inlineData", JSONObject().put("mimeType", "image/jpeg").put("data", Base64.encodeToString(jpeg, Base64.NO_WRAP))))
            for (ref in extraJpegs) {
                put(JSONObject().put("inlineData", JSONObject().put("mimeType", "image/jpeg").put("data", Base64.encodeToString(ref, Base64.NO_WRAP))))
            }
        }
        val genCfg = JSONObject().put("responseModalities", JSONArray().put("TEXT").put("IMAGE"))
        val imgCfg = JSONObject()
        if (aspectRatio != "auto") imgCfg.put("aspectRatio", aspectRatio)
        if (imageSize in listOf("1K", "2K", "4K", "8K")) imgCfg.put("imageSize", imageSize)
        if (imgCfg.length() > 0) genCfg.put("imageConfig", imgCfg)

        val payload = JSONObject()
            .put("contents", JSONArray().put(JSONObject().put("role", "user").put("parts", parts)))
            .put("generationConfig", genCfg)

        val keyClean = apiKey.trim()
        val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 25_000; readTimeout = 180_000
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            if (isVertex && (keyClean.startsWith("ya29.") || keyClean.startsWith("Bearer ", ignoreCase = true))) {
                setRequestProperty("Authorization", if (keyClean.startsWith("Bearer ", true)) keyClean else "Bearer $keyClean")
            } else {
                setRequestProperty("x-goog-api-key", keyClean)
                setRequestProperty("Authorization", "Bearer $keyClean")
            }
        }
        onProgress(45, "RENDER")
        conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
        val code = conn.responseCode
        val text = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
        conn.disconnect()
        if (code !in 200..299) return RetouchResult(false, message = "HTTP $code: ${text.take(140)}")
        val json = runCatching { JSONObject(text) }.getOrNull() ?: return RetouchResult(false, message = "响应非合法 JSON")
        val bmp = extractBitmapFromJson(json) ?: return RetouchResult(false, message = "模型未返回图像数据")
        onProgress(100, "DONE")
        return RetouchResult(true, bmp, "${bmp.width}x${bmp.height}")
    }

    private fun callRelaySmart(
        provider: Provider,
        root: String,
        apiKey: String,
        model: String,
        imageSize: String,
        aspectRatio: String,
        jpeg: ByteArray,
        extraJpegs: List<ByteArray>,
        prompt: String,
        onProgress: (Int, String) -> Unit
    ): RetouchResult {
        val low = model.lowercase(Locale.US)
        // 1. Gemini / Nano Banana 系优先走原生 generateContent（支持真 2K/4K/8K imageConfig）
        if (low.contains("gemini") || low.contains("banana")) {
            val nativeRes = callGeminiNative(root, apiKey, model, imageSize, aspectRatio, jpeg, extraJpegs, prompt, isVertex = false, onProgress = onProgress)
            if (nativeRes.ok) return nativeRes
            // 回退到 OpenAI 多模态 chat/completions
            val chatRes = callOpenAiChatImage(root, apiKey, model, jpeg, extraJpegs, prompt, onProgress)
            if (chatRes.ok) return chatRes
        }
        // 2. 标准 /v1/images/edits
        val editRes = callNewApiEdits(provider.shortTitle, root, apiKey, model, jpeg, prompt, onProgress)
        if (editRes.ok) return editRes
        // 3. 最后兜底 chat/completions
        val fallback = callOpenAiChatImage(root, apiKey, model, jpeg, extraJpegs, prompt, onProgress)
        return if (fallback.ok) fallback else editRes
    }

    private fun callOpenAiChatImage(
        root: String,
        apiKey: String,
        model: String,
        jpeg: ByteArray,
        extraJpegs: List<ByteArray>,
        prompt: String,
        onProgress: (Int, String) -> Unit
    ): RetouchResult {
        onProgress(50, "CHAT-IMG")
        val content = JSONArray().put(JSONObject().put("type", "text").put("text", prompt))
        content.put(JSONObject().put("type", "image_url").put("image_url", JSONObject().put("url", "data:image/jpeg;base64," + Base64.encodeToString(jpeg, Base64.NO_WRAP))))
        for (ref in extraJpegs) {
            content.put(JSONObject().put("type", "image_url").put("image_url", JSONObject().put("url", "data:image/jpeg;base64," + Base64.encodeToString(ref, Base64.NO_WRAP))))
        }
        val payload = JSONObject()
            .put("model", model)
            .put("messages", JSONArray().put(JSONObject().put("role", "user").put("content", content)))
        val conn = (URL("$root/v1/chat/completions").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 25_000; readTimeout = 180_000
            setRequestProperty("Authorization", "Bearer $apiKey")
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
        }
        conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
        val code = conn.responseCode
        val text = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
        conn.disconnect()
        if (code !in 200..299) return RetouchResult(false, message = "CHAT HTTP $code: ${text.take(120)}")
        val json = runCatching { JSONObject(text) }.getOrNull() ?: return RetouchResult(false, message = "CHAT 响应解析失败")
        val bmp = extractBitmapFromJson(json) ?: return RetouchResult(false, message = "CHAT 响应中未找到图像")
        onProgress(100, "DONE")
        return RetouchResult(true, bmp, "${bmp.width}x${bmp.height}")
    }

    private fun callGrsGenerate(
        root: String,
        apiKey: String,
        model: String,
        imageSize: String,
        aspectRatio: String,
        jpeg: ByteArray,
        extraJpegs: List<ByteArray>,
        prompt: String,
        onProgress: (Int, String) -> Unit
    ): RetouchResult {
        onProgress(10, "UPLOAD")
        val imagesArr = JSONArray().put("data:image/jpeg;base64," + Base64.encodeToString(jpeg, Base64.NO_WRAP))
        extraJpegs.forEach { ref -> imagesArr.put("data:image/jpeg;base64," + Base64.encodeToString(ref, Base64.NO_WRAP)) }

        val isGpt = model.lowercase(Locale.US).startsWith("gpt-image")
        val endpoint = if (isGpt) "$root/v1/draw/completions" else "$root/v1/api/generate"
        val payload = if (isGpt) {
            JSONObject().apply {
                put("model", model); put("prompt", prompt); put("size", aspectRatio)
                put("variants", 1); put("shutProgress", true); put("webHook", "-1"); put("urls", imagesArr)
            }
        } else {
            JSONObject().apply {
                put("model", model); put("prompt", prompt); put("aspectRatio", aspectRatio)
                if (imageSize != "auto") put("imageSize", imageSize)
                put("replyType", "async"); put("images", imagesArr)
            }
        }

        val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 20_000; readTimeout = 150_000
            setRequestProperty("Authorization", "Bearer $apiKey")
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
        }
        conn.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
        val code = conn.responseCode
        val text = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
        conn.disconnect()
        if (code !in 200..299) return RetouchResult(false, message = "GRS HTTP $code: ${text.take(120)}")

        val json = JSONObject(text)
        extractBitmapFromJson(json)?.let {
            onProgress(100, "DONE")
            return RetouchResult(true, it, "${it.width}x${it.height}")
        }

        val dataObj = json.optJSONObject("data") ?: json
        val taskId = dataObj.optString("id").ifEmpty { json.optString("id") }
        if (taskId.isEmpty()) {
            val err = dataObj.optString("message").ifEmpty { json.optString("msg", text.take(100)) }
            return RetouchResult(false, message = "GRS NO TASK ID: $err")
        }

        // 新版 Nano Banana 优先轮询 GET /v1/api/result?id=，GPT Image 轮询 POST /v1/draw/result
        for (attempt in 0 until 100) {
            Thread.sleep(2400)
            val pConn = if (!isGpt) {
                (URL("$root/v1/api/result?id=${URLEncoder.encode(taskId, "UTF-8")}").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"; connectTimeout = 15_000; readTimeout = 30_000
                    setRequestProperty("Authorization", "Bearer $apiKey")
                }
            } else {
                (URL("$root/v1/draw/result").openConnection() as HttpURLConnection).apply {
                    requestMethod = "POST"; doOutput = true; connectTimeout = 15_000; readTimeout = 30_000
                    setRequestProperty("Authorization", "Bearer $apiKey")
                    setRequestProperty("Content-Type", "application/json; charset=utf-8")
                }
            }
            if (isGpt) pConn.outputStream.use { it.write("""{"id":"$taskId"}""".toByteArray(Charsets.UTF_8)) }
            val pCode = pConn.responseCode
            val pText = (if (pCode in 200..299) pConn.inputStream else pConn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
            pConn.disconnect()
            if (pCode !in 200..299 && pCode != 400) continue

            val pj = runCatching { JSONObject(pText) }.getOrNull() ?: continue
            val pd = pj.optJSONObject("data") ?: pj
            val st = pd.optString("status").ifEmpty { pd.optString("state") }.lowercase(Locale.US)
            if (st in listOf("failed", "failure", "error", "violation", "canceled", "cancelled")) {
                val reason = pd.optString("failure_reason").ifEmpty { pd.optString("error").ifEmpty { pd.optString("message", st) } }
                return RetouchResult(false, message = "GRS $st: $reason")
            }
            val isRunning = st in listOf("running", "pending", "queued", "processing")
            if (!isRunning) {
                extractBitmapFromJson(pj)?.let {
                    onProgress(100, "DONE")
                    return RetouchResult(true, it, "${it.width}x${it.height}")
                }
            }
            val prog = pd.optInt("progress", (15 + attempt * 2).coerceAtMost(95))
            onProgress(prog.coerceIn(10, 99), st.uppercase(Locale.US).ifEmpty { "RUNNING" })
        }
        return RetouchResult(false, message = "GRS 任务轮询超时")
    }

    private fun callNewApiEdits(
        label: String,
        root: String,
        apiKey: String,
        model: String,
        jpeg: ByteArray,
        prompt: String,
        onProgress: (Int, String) -> Unit
    ): RetouchResult {
        onProgress(20, "UPLOAD")
        val boundary = "----GodoxCyber${UUID.randomUUID().toString().replace("-", "")}"
        val conn = (URL("$root/v1/images/edits").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 20_000; readTimeout = 150_000
            setRequestProperty("Authorization", "Bearer $apiKey")
            setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
        }
        DataOutputStream(conn.outputStream).use { dos ->
            fun field(k: String, v: String) {
                dos.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"$k\"\r\n\r\n")
                dos.write(v.toByteArray(Charsets.UTF_8)); dos.writeBytes("\r\n")
            }
            field("model", model); field("prompt", prompt); field("response_format", "b64_json")
            dos.writeBytes("--$boundary\r\nContent-Disposition: form-data; name=\"image\"; filename=\"photo.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n")
            dos.write(jpeg); dos.writeBytes("\r\n--$boundary--\r\n"); dos.flush()
        }
        onProgress(65, "RENDER")
        val code = conn.responseCode
        val text = (if (code in 200..299) conn.inputStream else conn.errorStream)?.bufferedReader()?.use { it.readText() } ?: ""
        conn.disconnect()
        if (code !in 200..299) return RetouchResult(false, message = "$label HTTP $code: ${text.take(120)}")
        val bmp = extractBitmapFromJson(JSONObject(text)) ?: return RetouchResult(false, message = "未返回图像")
        onProgress(100, "DONE")
        return RetouchResult(true, bmp, "${bmp.width}x${bmp.height}")
    }

    private fun extractBitmapFromJson(json: JSONObject): Bitmap? {
        val candidates = mutableListOf<String>()
        fun scanObj(obj: JSONObject?) {
            if (obj == null) return
            // Gemini native inlineData / inline_data
            for (ik in listOf("inlineData", "inline_data")) {
                val idObj = obj.optJSONObject(ik)
                val b64 = idObj?.optString("data").orEmpty()
                if (b64.length > 200) candidates.add(b64)
            }
            for (k in listOf("b64_json", "url", "image", "image_url", "result_url", "download_url")) {
                val s = obj.optString(k)
                if (s.isNotEmpty()) candidates.add(s)
            }
            // OpenAI chat content markdown / data URI
            val txt = obj.optString("content").ifEmpty { obj.optString("text") }
            if (txt.length > 30) {
                MD_DATA_URI_RE.find(txt)?.groupValues?.getOrNull(1)?.let { candidates.add(it) }
                MD_HTTP_IMG_RE.find(txt)?.value?.let { candidates.add(it) }
            }
            for (arrKey in listOf("results", "data", "images", "candidates", "parts", "choices")) {
                val arr = obj.optJSONArray(arrKey) ?: continue
                for (i in 0 until arr.length()) {
                    val item = arr.opt(i)
                    if (item is JSONObject) scanObj(item)
                    else if (item is String && item.isNotEmpty()) candidates.add(item)
                }
            }
            for (subKey in listOf("data", "content", "message")) {
                val sub = obj.optJSONObject(subKey)
                if (sub != null && sub !== obj) scanObj(sub)
            }
        }
        scanObj(json)

        for (raw in candidates) {
            if (raw.startsWith("http://") || raw.startsWith("https://")) {
                val bmp = runCatching {
                    val bytes = URL(raw).openStream().use { it.readBytes() }
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                }.getOrNull()
                if (bmp != null) return bmp
            } else {
                val clean = if (raw.contains(",")) raw.substringAfter(",") else raw
                if (clean.length > 200) {
                    val bmp = runCatching {
                        val bytes = Base64.decode(clean, Base64.DEFAULT)
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                    }.getOrNull()
                    if (bmp != null) return bmp
                }
            }
        }
        return null
    }

    fun saveBitmapToGallery(ctx: Context, bmp: Bitmap): Boolean = runCatching {
        val filename = "OpenFlashAI_${System.currentTimeMillis()}.jpg"
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, filename)
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/OpenFlashAI")
                put(MediaStore.Images.Media.IS_PENDING, 1)
            }
        }
        val resolver = ctx.contentResolver
        val uri = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) ?: return false
        resolver.openOutputStream(uri)?.use { bmp.compress(Bitmap.CompressFormat.JPEG, 95, it) }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            values.clear(); values.put(MediaStore.Images.Media.IS_PENDING, 0)
            resolver.update(uri, values, null, null)
        }
        true
    }.getOrDefault(false)
}
