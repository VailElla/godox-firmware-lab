package io.github.shengmojiaogexing.openflashtrigger

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Locale
import java.util.zip.ZipInputStream
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/**
 * Android 端全系 124 款神牛设备原生固件定制生成引擎（零外部依赖，与 PC keypatch / antireplay 100% 逐字节一致）。
 */
object FirmwarePatcher {

    private const val BLUEPRINTS_ASSET = "openflash_blueprints.zip"
    private const val AR_SALT = "GODOX-AR-V9.1.2"
    private val HEX128_RE = Regex("^[0-9A-Fa-f]{32}$")
    private val HEX16_RE = Regex("^[0-9A-Fa-f]{4}$")
    private val EXTRA_FORBIDDEN = setOf(0x0000, 0xFFFF, 0xAAAA, 0x5555, 0x8000)
    private val PUBLIC_SYNCS: Set<Int> by lazy { (0 until 100).map { 50024 / (it + 1) }.toSet() }
    private val RNG = SecureRandom()

    data class DeviceCatalogItem(
        val id: String,
        val model: String,
        val role: String,
        val protocol: String,
        val wrap: String,
        val ext: String,
        val version: String,
        val stockSha256: String,
        val stockSize: Int,
        val expectedFilename: String,
        val urls: List<String>
    )

    data class KeySlot(val type: String, val offset: Int, val rd: Int = 0)
    data class FreqSlot(val offset: Int, val table: Map<Int, ByteArray>)

    data class DeviceBlueprint(
        val id: String,
        val model: String,
        val role: String,
        val protocol: String,
        val wrap: String,
        val ext: String,
        val stockSha256: String,
        val stockSize: Int,
        val outPayloadLen: Int,
        val outPattern: String,
        val containerName: String,
        val chunks: List<Pair<Int, ByteArray>>,
        val keySlots: List<KeySlot>,
        val arKeyOffsets: List<Int>,
        val freqSlots: List<FreqSlot>
    )

    data class KeyPreset(
        val id: String,
        val name: String,
        val keyHex: String,
        val arSecret: String
    )

    data class GeneratedFirmware(
        val deviceId: String,
        val model: String,
        val filename: String,
        val bytes: ByteArray,
        val info: FirmwareProbe.FirmwareInfo
    )

    // ==================== 1. 16-bit 私有密钥校验与派生 ====================

    fun parseKeyText(text: String): Int? {
        val clean = text.trim().removePrefix("0x").removePrefix("0X").uppercase(Locale.US)
        if (!HEX16_RE.matches(clean)) return null
        return clean.toIntOrNull(16)
    }

    fun validateKey16(key: Int): String? {
        if (key !in 0..0xFFFF) return "密钥必须在 0x0000..0xFFFF 范围内"
        val kHex = String.format(Locale.US, "0x%04X", key)
        if (key in EXTRA_FORBIDDEN) return "$kHex 是保留/危险同步字"
        if (key in PUBLIC_SYNCS) return "$kHex 与原厂 ID 同步字冲突，会破坏隔离性"
        for (id in 0 until 100) {
            val ps = (key xor (id and 0x7F)) and 0xFFFF
            if (ps in EXTRA_FORBIDDEN) {
                return String.format(Locale.US, "%s 在 ID=%02d 下派生同步字 0x%04X 命中危险保留值", kHex, id, ps)
            }
            if (ps in PUBLIC_SYNCS) {
                return String.format(Locale.US, "%s 在 ID=%02d 下派生同步字 0x%04X 与原厂同步字冲突", kHex, id, ps)
            }
        }
        return null
    }

    fun randomKey16(): Int {
        repeat(10_000) {
            val cand = RNG.nextInt(0x10000)
            if (validateKey16(cand) == null) return cand
        }
        return 0xD798
    }

    fun deriveKey16FromPassphrase(passphrase: String): Int {
        val seed = passphrase.trim()
        require(seed.isNotEmpty()) { "口令不能为空" }
        val md = MessageDigest.getInstance("SHA-256")
        for (nonce in 0 until 10_000) {
            val msg = if (nonce == 0) "godox-key:$seed" else "godox-key:$seed:$nonce"
            val d = md.digest(msg.toByteArray(Charsets.UTF_8))
            val cand = ((d[0].toInt() and 0xFF) shl 8) or (d[1].toInt() and 0xFF)
            if (validateKey16(cand) == null) return cand
        }
        return 0xD798
    }

    // ==================== 2. 128-bit AR 独立密钥与 CC2500 频偏派生 ====================

    fun normalizeArSecret(secret: String?): String {
        val s = (secret ?: "").trim()
        if (s.isEmpty()) return ""
        return if (HEX128_RE.matches(s)) s.uppercase(Locale.US) else s
    }

    fun generateArSecret(): String {
        val b = ByteArray(16)
        RNG.nextBytes(b)
        return b.toHexLower().uppercase(Locale.US)
    }

    /**
     * 从文件原始字节派生 128-bit AR 密钥：SHA-256(bytes) 前 16 字节 → 32 位大写 HEX。
     * 与 Studio「从文件派生」、CLI `--ar-secret-file`、`keypatch/antireplay.py` 同规则；
     * 同一份文件（逐字节一致）在任意端得到同一密钥。空文件拒绝。
     */
    fun deriveArSecretFromFileBytes(bytes: ByteArray): String {
        require(bytes.isNotEmpty()) { "AR 密钥文件为空" }
        val h = MessageDigest.getInstance("SHA-256").digest(bytes)
        return h.copyOf(16).toHexLower().uppercase(Locale.US)
    }

    fun arSecretFingerprint(secret: String?): String {
        val norm = normalizeArSecret(secret)
        if (norm.isEmpty()) return ""
        val h = MessageDigest.getInstance("SHA-256")
            .digest("GODOX-AR-FP:$norm".toByteArray(Charsets.UTF_8))
        return h.copyOf(2).toHexLower().uppercase(Locale.US)
    }

    fun arSecurityLabel(secret: String?): String {
        val norm = normalizeArSecret(secret)
        return when {
            norm.isEmpty() -> "兼容模式 (16-bit)"
            HEX128_RE.matches(norm) -> "128-bit 独立加密 · FP ${arSecretFingerprint(norm)}"
            norm.length >= 8 -> "PBKDF2 口令加密 · FP ${arSecretFingerprint(norm)}"
            else -> "短口令 (建议 ≥8 位或随机 128-bit)"
        }
    }

    fun deriveMasterKey128Bytes(key16: Int, secret: String? = ""): ByteArray {
        val k16 = key16 and 0xFFFF
        val sec = normalizeArSecret(secret)
        val kHex = String.format(Locale.US, "%04X", k16)
        val sha = MessageDigest.getInstance("SHA-256")
        return when {
            sec.isEmpty() -> {
                sha.digest("$AR_SALT:$kHex".toByteArray(Charsets.UTF_8)).copyOf(16)
            }
            HEX128_RE.matches(sec) -> {
                val rawSec = FirmwareProbe.hexToBytes(sec)!!
                val prefix = "GODOX-AR-K128-V2:$AR_SALT:$kHex:".toByteArray(Charsets.UTF_8)
                val msg = ByteArray(prefix.size + rawSec.size)
                System.arraycopy(prefix, 0, msg, 0, prefix.size)
                System.arraycopy(rawSec, 0, msg, prefix.size, rawSec.size)
                sha.digest(msg).copyOf(16)
            }
            else -> {
                val salt = "GODOX-AR-PBKDF2-V2:$AR_SALT:$kHex".toByteArray(Charsets.UTF_8)
                val spec = PBEKeySpec(sec.toCharArray(), salt, 100_000, 128)
                SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
            }
        }
    }

    fun deriveFreqOffsetSteps(key16: Int, secret: String? = ""): Int {
        val k16 = key16 and 0xFFFF
        val sec = normalizeArSecret(secret)
        val sha = MessageDigest.getInstance("SHA-256")
        val hByte = if (sec.isEmpty()) {
            val msg = String.format(Locale.US, "GODOX-FREQ:%04X", k16).toByteArray(Charsets.US_ASCII)
            sha.digest(msg)[0].toInt() and 0xFF
        } else {
            val k128 = deriveMasterKey128Bytes(k16, sec)
            val prefix = "GODOX-FREQ-V2:".toByteArray(Charsets.US_ASCII)
            val buf = ByteBuffer.allocate(prefix.size + 16 + 2).order(ByteOrder.LITTLE_ENDIAN)
            buf.put(prefix)
            buf.put(k128)
            buf.putShort(k16.toShort())
            sha.digest(buf.array())[0].toInt() and 0xFF
        }
        val raw = (hByte % 12) - 6
        return if (raw < 0) raw else raw + 1
    }

    // ==================== 3. 架构指令编码器 ====================

    private fun thumb2Movw(rd: Int, imm16: Int): ByteArray {
        val imm4 = (imm16 ushr 12) and 0xF
        val i = (imm16 ushr 11) and 0x1
        val imm3 = (imm16 ushr 8) and 0x7
        val imm8 = imm16 and 0xFF
        val hw1 = 0xF240 or (i shl 10) or imm4
        val hw2 = (imm3 shl 12) or ((rd and 0xF) shl 8) or imm8
        return ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN)
            .putShort(hw1.toShort())
            .putShort(hw2.toShort())
            .array()
    }

    private fun avrLdi(rd: Int, imm8: Int): ByteArray {
        val r = (rd - 16) and 0xF
        val kHi = (imm8 ushr 4) and 0xF
        val kLo = imm8 and 0xF
        val word = 0xE000 or (kHi shl 8) or (r shl 4) or kLo
        return byteArrayOf((word and 0xFF).toByte(), ((word ushr 8) and 0xFF).toByte())
    }

    // ==================== 4. 蓝图加载与原位打补丁 ====================

    fun loadCatalog(context: Context): List<DeviceCatalogItem> {
        val jsonText = readZipEntryFromAssets(context, "index.json")
            ?: return emptyList()
        return parseCatalogJson(jsonText)
    }

    fun parseCatalogJson(jsonText: String): List<DeviceCatalogItem> {
        val arr = JSONArray(jsonText)
        val out = ArrayList<DeviceCatalogItem>(arr.length())
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val urlsArr = o.optJSONArray("urls")
            val urls = mutableListOf<String>()
            if (urlsArr != null) {
                for (j in 0 until urlsArr.length()) urls.add(urlsArr.getString(j))
            }
            out.add(
                DeviceCatalogItem(
                    id = o.getString("id"),
                    model = o.optString("model", o.getString("id")),
                    role = o.optString("role", "flash"),
                    protocol = o.optString("protocol", "G3"),
                    wrap = o.optString("wrap", "raw"),
                    ext = o.optString("ext", ".bin"),
                    version = o.optString("version", ""),
                    stockSha256 = o.optString("stock_sha256", ""),
                    stockSize = o.optInt("stock_size", 0),
                    expectedFilename = o.optString("expected_filename", ""),
                    urls = urls
                )
            )
        }
        return out
    }

    fun loadBlueprint(context: Context, deviceId: String): DeviceBlueprint? {
        val jsonText = readZipEntryFromAssets(context, "bp/$deviceId.json") ?: return null
        return parseBlueprintJson(jsonText)
    }

    fun parseBlueprintJson(jsonText: String): DeviceBlueprint {
        val o = JSONObject(jsonText)
        val chunksArr = o.getJSONArray("chunks")
        val chunks = ArrayList<Pair<Int, ByteArray>>(chunksArr.length())
        for (i in 0 until chunksArr.length()) {
            val item = chunksArr.getJSONArray(i)
            chunks.add(item.getInt(0) to FirmwareProbe.hexToBytes(item.getString(1))!!)
        }
        val ksArr = o.getJSONArray("key_slots")
        val keySlots = ArrayList<KeySlot>(ksArr.length())
        for (i in 0 until ksArr.length()) {
            val s = ksArr.getJSONObject(i)
            keySlots.add(KeySlot(s.getString("t"), s.getInt("o"), s.optInt("rd", 0)))
        }
        val arArr = o.getJSONArray("ar_key_offsets")
        val arOffsets = ArrayList<Int>(arArr.length())
        for (i in 0 until arArr.length()) arOffsets.add(arArr.getInt(i))

        val fsArr = o.getJSONArray("freq_slots")
        val freqSlots = ArrayList<FreqSlot>(fsArr.length())
        for (i in 0 until fsArr.length()) {
            val f = fsArr.getJSONObject(i)
            val tblObj = f.getJSONObject("tbl")
            val tbl = HashMap<Int, ByteArray>(12)
            val keys = tblObj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                tbl[k.toInt()] = FirmwareProbe.hexToBytes(tblObj.getString(k))!!
            }
            freqSlots.add(FreqSlot(f.getInt("o"), tbl))
        }
        return DeviceBlueprint(
            id = o.getString("id"),
            model = o.optString("model", o.getString("id")),
            role = o.optString("role", "flash"),
            protocol = o.optString("protocol", "G3"),
            wrap = o.optString("wrap", "raw"),
            ext = o.optString("ext", ".bin"),
            stockSha256 = o.optString("stock_sha256", ""),
            stockSize = o.optInt("stock_size", 0),
            outPayloadLen = o.getInt("out_payload_len"),
            outPattern = o.optString("out_pattern", "${o.getString("id")}_key{key:04X}${o.optString("ext", ".bin")}"),
            containerName = o.optString("container_name", ""),
            chunks = chunks,
            keySlots = keySlots,
            arKeyOffsets = arOffsets,
            freqSlots = freqSlots
        )
    }

    private fun readZipEntryFromAssets(context: Context, entryPath: String): String? {
        context.assets.open(BLUEPRINTS_ASSET).use { raw ->
            ZipInputStream(raw).use { zis ->
                while (true) {
                    val e = zis.nextEntry ?: break
                    if (e.name == entryPath) {
                        return zis.readBytes().toString(Charsets.UTF_8)
                    }
                    zis.closeEntry()
                }
            }
        }
        return null
    }

    /**
     * 对已校验的原厂固件字节流应用蓝图，生成 100% 逐字节对齐 PC 端的定制固件。
     */
    fun applyBlueprint(
        stockRaw: ByteArray,
        bp: DeviceBlueprint,
        key16: Int,
        arSecret: String = ""
    ): GeneratedFirmware {
        val err = validateKey16(key16)
        require(err == null) { err!! }

        val actualSha = FirmwareProbe.sha256Hex(stockRaw)
        if (bp.stockSha256.isNotEmpty() && !actualSha.equals(bp.stockSha256, ignoreCase = true)) {
            throw IllegalArgumentException(
                "原厂固件 SHA-256 不匹配！期望 ${bp.stockSha256.take(12)}...，实际 ${actualSha.take(12)}...（请核对是否为 ${bp.model} 对应版本原厂固件）"
            )
        }

        val stockInfo = FirmwareProbe.inspect(stockRaw, "stock${bp.ext}")
        val stockPayload = when (bp.wrap) {
            "dfu", "fri", "g3_v2" -> stockInfo.payload
            else -> stockRaw
        }

        val buf = ByteArray(bp.outPayloadLen)
        System.arraycopy(stockPayload, 0, buf, 0, minOf(stockPayload.size, bp.outPayloadLen))

        // 1. 静态补丁块
        for ((off, data) in bp.chunks) {
            System.arraycopy(data, 0, buf, off, data.size)
        }

        // 2. 16-bit KEY 槽位
        val kLo = (key16 and 0xFF).toByte()
        val kHi = ((key16 ushr 8) and 0xFF).toByte()
        val ascii4 = String.format(Locale.US, "%04X", key16).toByteArray(Charsets.US_ASCII)
        for (slot in bp.keySlots) {
            when (slot.type) {
                "u16le" -> { buf[slot.offset] = kLo; buf[slot.offset + 1] = kHi }
                "u16le_xor80" -> {
                    val x = key16 xor 0x0080
                    buf[slot.offset] = (x and 0xFF).toByte()
                    buf[slot.offset + 1] = ((x ushr 8) and 0xFF).toByte()
                }
                "u16be" -> { buf[slot.offset] = kHi; buf[slot.offset + 1] = kLo }
                "ascii4" -> System.arraycopy(ascii4, 0, buf, slot.offset, 4)
                "movw" -> {
                    val insn = thumb2Movw(slot.rd, key16)
                    System.arraycopy(insn, 0, buf, slot.offset, 4)
                }
                "avr_lo" -> {
                    val insn = avrLdi(slot.rd, key16 and 0xFF)
                    System.arraycopy(insn, 0, buf, slot.offset, 2)
                }
                "avr_hi" -> {
                    val insn = avrLdi(slot.rd, (key16 ushr 8) and 0xFF)
                    System.arraycopy(insn, 0, buf, slot.offset, 2)
                }
                "u8_lo" -> buf[slot.offset] = kLo
                "u8_hi" -> buf[slot.offset] = kHi
            }
        }

        // 3. 128-bit AR 主密钥槽位
        val k128 = deriveMasterKey128Bytes(key16, arSecret)
        for (off in bp.arKeyOffsets) {
            System.arraycopy(k128, 0, buf, off, 16)
        }

        // 4. CC2500 频偏 12 步进精确查表
        val step = deriveFreqOffsetSteps(key16, arSecret)
        for (fs in bp.freqSlots) {
            val bytes = fs.table[step] ?: throw IllegalStateException("蓝图缺少 freq step=$step 条目")
            System.arraycopy(bytes, 0, buf, fs.offset, bytes.size)
        }

        // 5. 容器封装
        val finalBytes = when (bp.wrap) {
            "dfu" -> FirmwareProbe.repackDfu(stockRaw, buf)
            "fri" -> FirmwareProbe.repackFri(stockRaw, buf)
            "g3_v2" -> FirmwareProbe.packG3V2Container(buf, bp.containerName.ifEmpty { stockInfo.g3ContainerName })
            else -> buf
        }

        val kHex = String.format(Locale.US, "%04X", key16)
        var outName = bp.outPattern
            .replace("{key:04X}", kHex)
            .replace("{key:04x}", kHex.lowercase(Locale.US))
            .replace("{key}", kHex)
            .substringAfterLast('/')
            .substringAfterLast('\\')
        val fp = arSecretFingerprint(arSecret)
        if (fp.isNotEmpty()) {
            val dot = outName.lastIndexOf('.')
            outName = if (dot > 0) "${outName.substring(0, dot)}_s$fp${outName.substring(dot)}" else "${outName}_s$fp"
        }

        val outInfo = FirmwareProbe.inspect(finalBytes, outName)
        return GeneratedFirmware(bp.id, bp.model, outName, finalBytes, outInfo)
    }

    // ==================== 5. 官网原厂固件自动拉取与本机缓存 ====================

    fun stockCacheFile(context: Context, item: DeviceCatalogItem): File {
        val dir = File(context.filesDir, "stock_fw").apply { mkdirs() }
        return File(dir, "${item.id}${item.ext}")
    }

    fun hasCachedStock(context: Context, item: DeviceCatalogItem): Boolean {
        val f = stockCacheFile(context, item)
        return f.isFile && f.length() > 0
    }

    fun saveImportedStock(context: Context, item: DeviceCatalogItem, rawBytes: ByteArray, origName: String): ByteArray {
        val extracted = if (rawBytes.size >= 4 && rawBytes[0] == 'P'.code.toByte() && rawBytes[1] == 'K'.code.toByte()) {
            FirmwareProbe.extractFromZip(rawBytes, origName).first
        } else {
            rawBytes
        }
        val actualSha = FirmwareProbe.sha256Hex(extracted)
        if (item.stockSha256.isNotEmpty() && !actualSha.equals(item.stockSha256, ignoreCase = true)) {
            throw IllegalArgumentException(
                "导入的原厂固件 SHA-256 与 ${item.model} 不符（期望 ${item.stockSha256.take(10)}，实际 ${actualSha.take(10)}）"
            )
        }
        stockCacheFile(context, item).writeBytes(extracted)
        return extracted
    }

    fun fetchOrLoadStock(
        context: Context,
        item: DeviceCatalogItem,
        logCb: ((String) -> Unit)? = null
    ): ByteArray {
        val cache = stockCacheFile(context, item)
        if (cache.isFile && cache.length() > 0) {
            val cached = cache.readBytes()
            if (item.stockSha256.isEmpty() || FirmwareProbe.sha256Hex(cached).equals(item.stockSha256, ignoreCase = true)) {
                logCb?.invoke("命中本机原厂固件缓存: ${item.expectedFilename} (${cached.size}B)")
                return cached
            }
        }
        if (item.urls.isEmpty()) {
            throw IllegalStateException("${item.model} 未配置官网直链，请手动点击「导入原厂固件」选择本地文件")
        }
        var lastErr: Throwable? = null
        for (urlStr in item.urls) {
            try {
                logCb?.invoke("正在从神牛官网下载原厂固件: $urlStr")
                val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                    connectTimeout = 15_000
                    readTimeout = 45_000
                    instanceFollowRedirects = true
                    setRequestProperty("User-Agent", "OpenFlashStudio-Android/1.0")
                }
                val code = conn.responseCode
                if (code !in 200..299) {
                    conn.disconnect()
                    throw IllegalStateException("HTTP $code")
                }
                val raw = conn.inputStream.use { it.readBytes() }
                conn.disconnect()
                val extracted = if (raw.size >= 4 && raw[0] == 'P'.code.toByte() && raw[1] == 'K'.code.toByte()) {
                    FirmwareProbe.extractFromZip(raw, urlStr).first
                } else {
                    raw
                }
                val sha = FirmwareProbe.sha256Hex(extracted)
                if (item.stockSha256.isNotEmpty() && !sha.equals(item.stockSha256, ignoreCase = true)) {
                    throw IllegalStateException("下载文件 SHA-256 校验失败 ($sha)")
                }
                cache.writeBytes(extracted)
                logCb?.invoke("官网原厂固件校验通过并已缓存 (${extracted.size}B, SHA256=${sha.take(12)}...)")
                return extracted
            } catch (e: Throwable) {
                lastErr = e
                logCb?.invoke("镜像下载失败，尝试备用源: ${e.message}")
            }
        }
        throw IllegalStateException("所有官网源均下载失败：${lastErr?.message}（也可手动导入原厂固件）", lastErr)
    }

    // ==================== 6. 密钥预设本机持久化 ====================

    private const val PREF_FILE = "openflash_key_presets"
    private const val KEY_PRESETS_JSON = "presets_json"
    private const val KEY_LAST_KEY = "last_key_hex"
    private const val KEY_LAST_AR = "last_ar_secret"

    fun loadPresets(context: Context): List<KeyPreset> {
        val raw = context.getSharedPreferences(PREF_FILE, Context.MODE_PRIVATE)
            .getString(KEY_PRESETS_JSON, "[]") ?: "[]"
        return runCatching {
            val arr = JSONArray(raw)
            (0 until arr.length()).map { i ->
                val o = arr.getJSONObject(i)
                KeyPreset(
                    id = o.getString("id"),
                    name = o.getString("name"),
                    keyHex = o.getString("keyHex"),
                    arSecret = o.optString("arSecret", "")
                )
            }
        }.getOrDefault(emptyList())
    }

    fun savePresets(context: Context, presets: List<KeyPreset>) {
        val arr = JSONArray()
        for (p in presets) {
            arr.put(JSONObject().apply {
                put("id", p.id)
                put("name", p.name)
                put("keyHex", p.keyHex)
                put("arSecret", p.arSecret)
            })
        }
        context.getSharedPreferences(PREF_FILE, Context.MODE_PRIVATE)
            .edit().putString(KEY_PRESETS_JSON, arr.toString()).apply()
    }

    fun loadLastKeys(context: Context): Pair<String, String> {
        val sp = context.getSharedPreferences(PREF_FILE, Context.MODE_PRIVATE)
        return (sp.getString(KEY_LAST_KEY, "D798") ?: "D798") to (sp.getString(KEY_LAST_AR, "") ?: "")
    }

    fun saveLastKeys(context: Context, keyHex: String, arSecret: String) {
        context.getSharedPreferences(PREF_FILE, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY_LAST_KEY, keyHex)
            .putString(KEY_LAST_AR, arSecret)
            .apply()
    }
}
