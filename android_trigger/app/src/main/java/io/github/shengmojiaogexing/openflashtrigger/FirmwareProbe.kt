package io.github.shengmojiaogexing.openflashtrigger

import java.io.ByteArrayInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.Locale
import java.util.zip.CRC32
import java.util.zip.ZipInputStream

/**
 * 统一神牛固件格式解析、容器重封与防变砖主干匹配（与 PC 端 flasher/firmware_probe.py、keypatch/dfuse.py、keypatch/fri.py 100% 对齐）。
 */
object FirmwareProbe {

    val G3_CONTAINER_MAGIC = byteArrayOf(
        0xAA.toByte(), 0x55, 0x66, 0x99.toByte(),
        0x77, 0x88.toByte(), 0x22, 0x33
    )

    data class DfuElement(val address: Long, val data: ByteArray) {
        val size: Int get() = data.size
    }

    data class DfuTarget(
        val altSetting: Int,
        val name: String,
        val elements: List<DfuElement>
    )

    data class FirmwareInfo(
        val protocol: String,          // "G1" | "G2" | "G3"
        val formatId: String,          // "G1_FRI" | "G2_DFU" | "G3_CONTAINER" | "G3_RAW_BIN"
        val filename: String,
        val fileSize: Int,
        val payloadSize: Int,
        val sha256: String,
        val md5: String,
        val valid: Boolean,
        val warnings: List<String> = emptyList(),
        val errors: List<String> = emptyList(),
        val modelHint: String = "",
        val expectedVid: Int? = null,
        val expectedPid: Int? = null,
        val targetMcu: String = "",
        val baseAddr: Long? = null,
        val g3IsV2Container: Boolean = false,
        val g3ContainerName: String = "",
        val g1ArchFlag: Int? = null,
        val armVectorOk: Boolean? = null,
        val fromZip: Boolean = false,
        val zipMember: String = "",
        val rawBytes: ByteArray = ByteArray(0),
        val payload: ByteArray = ByteArray(0),
        val g2Targets: List<DfuTarget> = emptyList()
    )

    private val FRI_ROTATIONS = intArrayOf(2, 3, 4, 5)
    private val NON_ALNUM_RE = Regex("[^a-z0-9]+")
    private val EXT_RE = Regex("\\.(bin|dfu|fri|zip)$", RegexOption.IGNORE_CASE)
    private val STEM_SPLIT_RE = Regex(
        "(?:[_\\-\\s]+(?:v\\d[\\d._]*|rf\\d+v\\d[\\d._]*|key[0-9a-f]{1,4}|app|container|mask|stock|patched|s[0-9a-f]{6,}|ar|wz)\\b|[\\u4e00-\\u9fff])",
        RegexOption.IGNORE_CASE
    )
    private val SINGLE_MOUNT_RE = Regex("^[_\\-\\s]+[cnsfolp](?:$|[_\\-\\s])", RegexOption.IGNORE_CASE)
    private val VALID_SUFFIX_RE = Regex(
        "^[_\\-\\s]+(?:v\\d|z\\d+|app\\b|key[0-9a-f]+|container\\b|mask\\b|[\\u4e00-\\u9fff])",
        RegexOption.IGNORE_CASE
    )
    private val IT_NEXT_RE = Regex("^iT\\d")
    private val MODEL_GUESS_RE = Regex(
        "[_-]*(?:v\\d+(?:\\.\\d+)*|app|patched|patch|keypatch|mod|container).*$",
        RegexOption.IGNORE_CASE
    )

    fun sha256Hex(data: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(data).toHexLower()

    fun md5Bytes(data: ByteArray): ByteArray =
        MessageDigest.getInstance("MD5").digest(data)

    fun md5Hex(data: ByteArray): String = md5Bytes(data).toHexLower()

    fun calcDfuCrc32(data: ByteArray, length: Int = data.size): Long {
        val crc = CRC32()
        crc.update(data, 0, length)
        return (crc.value.inv()) and 0xFFFFFFFFL
    }

    fun decodeFriBytes(encoded: ByteArray): ByteArray {
        val out = ByteArray(encoded.size)
        for (i in encoded.indices) {
            val b = encoded[i].toInt() and 0xFF
            val r = FRI_ROTATIONS[i and 3]
            out[i] = (((b shl r) or (b ushr (8 - r))) and 0xFF).toByte()
        }
        return out
    }

    fun encodeFriBytes(plain: ByteArray): ByteArray {
        val out = ByteArray(plain.size)
        for (i in plain.indices) {
            val b = plain[i].toInt() and 0xFF
            val r = FRI_ROTATIONS[i and 3]
            out[i] = (((b ushr r) or (b shl (8 - r))) and 0xFF).toByte()
        }
        return out
    }

    fun packG3V2Container(payload: ByteArray, name: String): ByteArray {
        val nameBytes = name.toByteArray(Charsets.UTF_8)
        require(nameBytes.size in 1..0xFFFF) { "容器文件名长度非法: ${nameBytes.size}" }
        val md5 = md5Bytes(payload)
        val out = ByteArray(payload.size + 16 + nameBytes.size + 2 + 8)
        System.arraycopy(payload, 0, out, 0, payload.size)
        System.arraycopy(md5, 0, out, payload.size, 16)
        System.arraycopy(nameBytes, 0, out, payload.size + 16, nameBytes.size)
        val lenOff = payload.size + 16 + nameBytes.size
        out[lenOff] = (nameBytes.size and 0xFF).toByte()
        out[lenOff + 1] = ((nameBytes.size ushr 8) and 0xFF).toByte()
        System.arraycopy(G3_CONTAINER_MAGIC, 0, out, lenOff + 2, 8)
        return out
    }

    /**
     * 原位重封 ST DfuSe v1.1a 容器（替换单 Target 单 Element 载荷并重算反转 IEEE CRC32）。
     */
    fun repackDfu(origDfu: ByteArray, newPayload: ByteArray): ByteArray {
        val info = inspect(origDfu, "orig.dfu")
        require(info.valid && info.protocol == "G2") { "原始 .dfu 容器无效" }
        val targets = info.g2Targets
        require(targets.size == 1 && targets[0].elements.size == 1) { "暂仅支持单 Target 单 Element DfuSe 重封" }
        val origElem = targets[0].elements[0]

        val out = ByteBuffer.allocate(11 + 274 + 8 + newPayload.size + 16).order(ByteOrder.LITTLE_ENDIAN)
        val newImageSize = 11 + 274 + 8 + newPayload.size
        // 11B DFU Prefix
        out.put(origDfu, 0, 6)
        out.putInt(newImageSize)
        out.put(origDfu[10])
        // 274B Target Prefix (update dwTargetSize at offset 11 + 266)
        out.put(origDfu, 11, 266)
        out.putInt(8 + newPayload.size)
        out.putInt(1)
        // 8B Element header + new payload
        out.putInt((origElem.address and 0xFFFFFFFFL).toInt())
        out.putInt(newPayload.size)
        out.put(newPayload)
        // 12B Suffix without CRC
        out.put(origDfu, origDfu.size - 16, 12)
        val arr = out.array()
        val crc = calcDfuCrc32(arr, arr.size - 4)
        ByteBuffer.wrap(arr, arr.size - 4, 4).order(ByteOrder.LITTLE_ENDIAN).putInt(crc.toInt())
        return arr
    }

    /**
     * 原位重封 Godox G1 `.fri` 容器（保留原始 16B 头与 Intel HEX 分行/段记录，替换字节 + 重算行校验 + MD5 + ROR8）。
     */
    fun repackFri(origFri: ByteArray, newPayload: ByteArray): ByteArray {
        val plain = decodeFriBytes(origFri)
        require(plain.size >= 48) { "原始 .fri 文件过短" }
        val ihexText = String(plain, 32, plain.size - 32, Charsets.US_ASCII)

        // 先扫一遍找 minAddr
        var extAddr = 0
        var minAddr: Int? = null
        val lines = ihexText.split("\r\n", "\n")
        val sep = if (ihexText.contains("\r\n")) "\r\n" else "\n"
        val endsWithNl = ihexText.endsWith("\n")

        for (rawLine in lines) {
            val line = rawLine.trim()
            if (line.isEmpty() || !line.startsWith(":")) continue
            val rec = hexToBytes(line.substring(1)) ?: continue
            val cnt = rec[0].toInt() and 0xFF
            val addr = ((rec[1].toInt() and 0xFF) shl 8) or (rec[2].toInt() and 0xFF)
            when (rec[3].toInt() and 0xFF) {
                0x00 -> {
                    val full = extAddr + addr
                    if (minAddr == null || full < minAddr) minAddr = full
                }
                0x02 -> extAddr = (((rec[4].toInt() and 0xFF) shl 8) or (rec[5].toInt() and 0xFF)) shl 4
                0x04 -> extAddr = (((rec[4].toInt() and 0xFF) shl 8) or (rec[5].toInt() and 0xFF)) shl 16
            }
        }
        val base = minAddr ?: 0

        // 重建每行 Intel HEX（保留原始分段与每行长度，若 newPayload 比原文件更长则会在 EOF 前补写，当前所有 G1 补丁均为等长原位替换）
        val sb = StringBuilder(ihexText.length + 64)
        extAddr = 0
        for (idx in lines.indices) {
            val rawLine = lines[idx]
            if (idx == lines.lastIndex && rawLine.isEmpty() && endsWithNl) break
            val line = rawLine.trim()
            if (line.isEmpty() || !line.startsWith(":")) {
                sb.append(rawLine).append(sep)
                continue
            }
            val rec = hexToBytes(line.substring(1))!!
            val cnt = rec[0].toInt() and 0xFF
            val addr = ((rec[1].toInt() and 0xFF) shl 8) or (rec[2].toInt() and 0xFF)
            val rtype = rec[3].toInt() and 0xFF
            when (rtype) {
                0x00 -> {
                    val full = extAddr + addr
                    val rel = full - base
                    var sum = cnt + (rec[1].toInt() and 0xFF) + (rec[2].toInt() and 0xFF) + rtype
                    sb.append(String.format(Locale.US, ":%02X%04X00", cnt, addr))
                    for (k in 0 until cnt) {
                        val b = if (rel + k in newPayload.indices) {
                            newPayload[rel + k].toInt() and 0xFF
                        } else {
                            rec[4 + k].toInt() and 0xFF
                        }
                        sum += b
                        sb.append(String.format(Locale.US, "%02X", b))
                    }
                    sb.append(String.format(Locale.US, "%02X", (-sum) and 0xFF)).append(sep)
                }
                0x02 -> {
                    extAddr = (((rec[4].toInt() and 0xFF) shl 8) or (rec[5].toInt() and 0xFF)) shl 4
                    sb.append(line).append(sep)
                }
                0x04 -> {
                    extAddr = (((rec[4].toInt() and 0xFF) shl 8) or (rec[5].toInt() and 0xFF)) shl 16
                    sb.append(line).append(sep)
                }
                else -> sb.append(line).append(sep)
            }
        }
        val newIhex = sb.toString().toByteArray(Charsets.US_ASCII)
        val newMd5 = md5Bytes(newIhex)
        val outPlain = ByteArray(32 + newIhex.size)
        System.arraycopy(plain, 0, outPlain, 0, 16)
        System.arraycopy(newMd5, 0, outPlain, 16, 16)
        System.arraycopy(newIhex, 0, outPlain, 32, newIhex.size)
        return encodeFriBytes(outPlain)
    }

    private fun endsWithG3Magic(raw: ByteArray): Boolean {
        if (raw.size < 10) return false
        val base = raw.size - 8
        for (i in 0 until 8) {
            if (raw[base + i] != G3_CONTAINER_MAGIC[i]) return false
        }
        return true
    }

    private fun checkArmCortexMVectors(payload: ByteArray): Triple<Boolean, Long?, Long?> {
        if (payload.size < 16) return Triple(false, null, null)
        val bb = ByteBuffer.wrap(payload, 0, 8).order(ByteOrder.LITTLE_ENDIAN)
        val sp = bb.int.toLong() and 0xFFFFFFFFL
        val reset = bb.int.toLong() and 0xFFFFFFFFL
        val spOk = ((sp in 0x20000000L..0x20200000L) || (sp in 0x10000000L..0x10040000L)) && (sp and 3L) == 0L
        val resetOk = (reset in 0x08000000L..0x08400000L) && (reset and 1L) == 1L
        return Triple(spOk && resetOk, sp, reset)
    }

    private fun guessModelFromFilename(filename: String): String {
        val base = filename.substringAfterLast('/').substringAfterLast('\\')
        val stem = EXT_RE.replace(base, "")
        val cleaned = MODEL_GUESS_RE.replace(stem, "").trim('_', '-', ' ')
        return cleaned.ifEmpty { stem }
    }

    fun extractFromZip(raw: ByteArray, zipName: String): Triple<ByteArray, String, String> {
        var bestName = ""
        var bestMember = ""
        var bestBytes: ByteArray? = null
        ZipInputStream(ByteArrayInputStream(raw)).use { zis ->
            while (true) {
                val entry = zis.nextEntry ?: break
                val name = entry.name
                if (!entry.isDirectory && !name.contains("__MACOSX")) {
                    val leaf = name.substringAfterLast('/').substringAfterLast('\\')
                    val low = leaf.lowercase(Locale.US)
                    if (!leaf.startsWith("._") && (low.endsWith(".fri") || low.endsWith(".dfu") || low.endsWith(".bin"))) {
                        val bytes = zis.readBytes()
                        if (bestBytes == null || bytes.size > bestBytes!!.size) {
                            bestBytes = bytes
                            bestName = leaf
                            bestMember = name
                        }
                    }
                }
                zis.closeEntry()
            }
        }
        val found = bestBytes ?: throw IllegalArgumentException("压缩包 $zipName 中未找到 .fri / .dfu / .bin 固件文件")
        return Triple(found, bestName, bestMember)
    }

    private fun isDfuSeHeader(raw: ByteArray): Boolean =
        raw.size >= 5 && raw[0] == 'D'.code.toByte() && raw[1] == 'f'.code.toByte() &&
            raw[2] == 'u'.code.toByte() && raw[3] == 'S'.code.toByte() && raw[4] == 'e'.code.toByte()

    private fun parseDfuSe(raw: ByteArray, fname: String, fromZip: Boolean, zipMember: String): FirmwareInfo {
        val sha = sha256Hex(raw)
        val md5 = md5Hex(raw)
        fun fail(msg: String) = FirmwareInfo(
            protocol = "G2",
            formatId = "G2_DFU",
            filename = fname,
            fileSize = raw.size,
            payloadSize = 0,
            sha256 = sha,
            md5 = md5,
            valid = false,
            errors = listOf("G2 DfuSe 容器校验失败: $msg"),
            modelHint = guessModelFromFilename(fname),
            expectedVid = 0x0483,
            expectedPid = 0xDF11,
            fromZip = fromZip,
            zipMember = zipMember,
            rawBytes = raw
        )

        if (raw.size < 27) return fail("文件过短 (${raw.size}B)")
        if (!isDfuSeHeader(raw)) return fail("缺少 DfuSe 前缀签名")

        val bb = ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN)
        val ver = raw[5].toInt() and 0xFF
        val imgSize = bb.getInt(6).toLong() and 0xFFFFFFFFL
        val bTargets = raw[10].toInt() and 0xFF
        if (ver != 1) return fail("不支持的版本 $ver")
        if (imgSize != (raw.size - 16).toLong()) return fail("DFUImageSize 不符 (声明 $imgSize, 实际 ${raw.size - 16})")
        if (bTargets < 1) return fail("bTargets 为 0")

        val suffixOff = raw.size - 16
        val idProd = bb.getShort(suffixOff + 2).toInt() and 0xFFFF
        val idVend = bb.getShort(suffixOff + 4).toInt() and 0xFFFF
        val ufdOk = raw[suffixOff + 8] == 'U'.code.toByte() &&
            raw[suffixOff + 9] == 'F'.code.toByte() &&
            raw[suffixOff + 10] == 'D'.code.toByte()
        val bLen = raw[suffixOff + 11].toInt() and 0xFF
        val dwCrc = bb.getInt(suffixOff + 12).toLong() and 0xFFFFFFFFL
        if (!ufdOk || bLen != 16) return fail("DFU Suffix 签名或长度非法")
        val wantCrc = calcDfuCrc32(raw, raw.size - 4)
        if (dwCrc != wantCrc) {
            return fail("CRC32 校验失败 (文件 0x${dwCrc.toString(16)}, 计算 0x${wantCrc.toString(16)})")
        }

        var pos = 11
        val targets = mutableListOf<DfuTarget>()
        for (tIdx in 0 until bTargets) {
            if (pos + 274 > suffixOff) return fail("Target #$tIdx 前缀越界")
            val sig = String(raw, pos, 6, Charsets.US_ASCII)
            if (sig != "Target") return fail("Target #$tIdx 签名不符: $sig")
            val alt = raw[pos + 6].toInt() and 0xFF
            val named = bb.getInt(pos + 7)
            val nameBytes = raw.copyOfRange(pos + 11, pos + 266)
            val nulIdx = nameBytes.indexOf(0.toByte()).let { if (it >= 0) it else nameBytes.size }
            val tName = if (named != 0) String(nameBytes, 0, nulIdx, Charsets.UTF_8).trim() else ""
            val tSize = bb.getInt(pos + 266).toLong() and 0xFFFFFFFFL
            val nbElems = bb.getInt(pos + 270)
            pos += 274
            val elemStart = pos
            val elems = mutableListOf<DfuElement>()
            for (eIdx in 0 until nbElems) {
                if (pos + 8 > suffixOff) return fail("Target #$tIdx Element #$eIdx 头越界")
                val eAddr = bb.getInt(pos).toLong() and 0xFFFFFFFFL
                val eSize = bb.getInt(pos + 4)
                pos += 8
                if (eSize < 0 || pos + eSize > suffixOff) return fail("Target #$tIdx Element #$eIdx 数据越界")
                elems.add(DfuElement(eAddr, raw.copyOfRange(pos, pos + eSize)))
                pos += eSize
            }
            if ((pos - elemStart).toLong() != tSize) return fail("Target #$tIdx 长度不符")
            targets.add(DfuTarget(alt, tName, elems))
        }
        if (pos != suffixOff) return fail("Target 结束位置 ($pos) 与 Suffix ($suffixOff) 不一致")

        val totalPayload = targets.sumOf { t -> t.elements.sumOf { it.size } }
        val firstElem = targets.firstOrNull()?.elements?.firstOrNull()
        val vid = if (idVend != 0 && idVend != 0xFFFF) idVend else 0x0483
        val pid = if (idProd != 0 && idProd != 0xFFFF) idProd else 0xDF11
        return FirmwareInfo(
            protocol = "G2",
            formatId = "G2_DFU",
            filename = fname,
            fileSize = raw.size,
            payloadSize = totalPayload,
            sha256 = sha,
            md5 = md5,
            valid = true,
            modelHint = guessModelFromFilename(fname).ifEmpty { targets.firstOrNull()?.name ?: "" },
            expectedVid = vid,
            expectedPid = pid,
            targetMcu = "STM32 (ST DfuSe)",
            baseAddr = firstElem?.address,
            fromZip = fromZip,
            zipMember = zipMember,
            rawBytes = raw,
            payload = firstElem?.data ?: ByteArray(0),
            g2Targets = targets
        )
    }

    private fun isLikelyFri(raw: ByteArray): Boolean {
        if (raw.size < 48) return false
        val plain = decodeFriBytes(raw.copyOfRange(0, 48))
        if (plain[32] != ':'.code.toByte()) return false
        val nulIdx = plain.copyOfRange(0, 15).indexOf(0.toByte())
        if (nulIdx <= 0) return false
        for (i in 0 until nulIdx) {
            val c = plain[i].toInt() and 0xFF
            if (c !in 0x20..0x7E) return false
        }
        return true
    }

    private fun parseFri(raw: ByteArray, fname: String, fromZip: Boolean, zipMember: String): FirmwareInfo {
        val sha = sha256Hex(raw)
        val rawMd5 = md5Hex(raw)
        fun fail(msg: String) = FirmwareInfo(
            protocol = "G1",
            formatId = "G1_FRI",
            filename = fname,
            fileSize = raw.size,
            payloadSize = 0,
            sha256 = sha,
            md5 = rawMd5,
            valid = false,
            errors = listOf("G1 .fri 容器校验失败: $msg"),
            modelHint = guessModelFromFilename(fname),
            expectedVid = 0x03EB,
            fromZip = fromZip,
            zipMember = zipMember,
            rawBytes = raw
        )

        if (raw.size < 48) return fail("文件过短 (${raw.size}B)")
        val plain = decodeFriBytes(raw)
        val modelBuf = plain.copyOfRange(0, 15)
        val nulIdx = modelBuf.indexOf(0.toByte())
        if (nulIdx <= 0) return fail("头部缺少有效 ASCII 型号标识")
        val model = String(modelBuf, 0, nulIdx, Charsets.US_ASCII).trim()
        val archFlag = plain[15].toInt() and 0xFF
        val storedMd5 = plain.copyOfRange(16, 32)
        val ihexBytes = plain.copyOfRange(32, plain.size)
        val actualMd5 = md5Bytes(ihexBytes)
        if (!storedMd5.contentEquals(actualMd5)) {
            return fail("MD5 校验不符")
        }

        val text = String(ihexBytes, Charsets.US_ASCII)
        var extAddr = 0
        val chunks = mutableListOf<Pair<Int, ByteArray>>()
        var minAddr: Int? = null
        var maxAddr = 0
        var sawEof = false
        var lineNo = 0
        for (rawLine in text.lineSequence()) {
            val line = rawLine.trim()
            if (line.isEmpty()) continue
            lineNo++
            if (!line.startsWith(":") || line.length < 11 || (line.length - 1) % 2 != 0) {
                return fail("第 $lineNo 行不是合法 Intel HEX 记录")
            }
            val rec = hexToBytes(line.substring(1)) ?: return fail("第 $lineNo 行十六进制解析失败")
            val cnt = rec[0].toInt() and 0xFF
            if (rec.size != cnt + 5) return fail("第 $lineNo 行字节计数不符")
            var sum = 0
            for (b in rec) sum += (b.toInt() and 0xFF)
            if ((sum and 0xFF) != 0) return fail("第 $lineNo 行校验和错误")

            val addr = ((rec[1].toInt() and 0xFF) shl 8) or (rec[2].toInt() and 0xFF)
            val rtype = rec[3].toInt() and 0xFF
            val body = rec.copyOfRange(4, 4 + cnt)
            when (rtype) {
                0x00 -> {
                    val full = extAddr + addr
                    chunks.add(full to body)
                    if (minAddr == null || full < minAddr) minAddr = full
                    if (full + cnt > maxAddr) maxAddr = full + cnt
                }
                0x01 -> sawEof = true
                0x02 -> extAddr = (((body[0].toInt() and 0xFF) shl 8) or (body[1].toInt() and 0xFF)) shl 4
                0x04 -> extAddr = (((body[0].toInt() and 0xFF) shl 8) or (body[1].toInt() and 0xFF)) shl 16
            }
        }
        if (!sawEof || minAddr == null || maxAddr <= minAddr) {
            return fail("Intel HEX 缺少有效数据或 EOF 记录")
        }
        val flat = ByteArray(maxAddr - minAddr) { 0xFF.toByte() }
        for ((a, body) in chunks) {
            System.arraycopy(body, 0, flat, a - minAddr, body.size)
        }

        val isB1 = archFlag == 1
        return FirmwareInfo(
            protocol = "G1",
            formatId = "G1_FRI",
            filename = fname,
            fileSize = raw.size,
            payloadSize = flat.size,
            sha256 = sha,
            md5 = storedMd5.toHexLower(),
            valid = true,
            modelHint = model,
            expectedVid = 0x03EB,
            expectedPid = if (isB1) 0x2FEA else 0x2FED,
            targetMcu = if (isB1) "atxmega128b1" else "atxmega128a1u",
            baseAddr = minAddr.toLong(),
            g1ArchFlag = archFlag,
            fromZip = fromZip,
            zipMember = zipMember,
            rawBytes = raw,
            payload = flat
        )
    }

    fun inspect(sourceBytes: ByteArray, filename: String): FirmwareInfo {
        var raw = sourceBytes
        var fname = filename.ifBlank { "firmware.bin" }
        var fromZip = false
        var zipMember = ""

        if (raw.size >= 4 && raw[0] == 'P'.code.toByte() && raw[1] == 'K'.code.toByte() &&
            raw[2] == 0x03.toByte() && raw[3] == 0x04.toByte()
        ) {
            val (zBytes, zName, zMem) = extractFromZip(raw, fname)
            raw = zBytes
            fname = zName
            zipMember = zMem
            fromZip = true
        }

        val low = fname.lowercase(Locale.US)
        if (isDfuSeHeader(raw) || low.endsWith(".dfu")) return parseDfuSe(raw, fname, fromZip, zipMember)
        if (isLikelyFri(raw) || low.endsWith(".fri")) return parseFri(raw, fname, fromZip, zipMember)

        val sha = sha256Hex(raw)
        val md5 = md5Hex(raw)

        if (endsWithG3Magic(raw)) {
            val nameLen = ((raw[raw.size - 10].toInt() and 0xFF) or ((raw[raw.size - 9].toInt() and 0xFF) shl 8))
            val footerLen = nameLen + 26
            if (nameLen == 0 || raw.size <= footerLen) {
                return FirmwareInfo(
                    protocol = "G3", formatId = "G3_CONTAINER", filename = fname,
                    fileSize = raw.size, payloadSize = 0, sha256 = sha, md5 = md5, valid = false,
                    errors = listOf("G3 V2.0 容器尾部长度非法"), modelHint = guessModelFromFilename(fname),
                    expectedVid = 0x0483, expectedPid = 0x572B, g3IsV2Container = true,
                    fromZip = fromZip, zipMember = zipMember, rawBytes = raw
                )
            }
            val payloadLen = raw.size - footerLen
            val payload = raw.copyOfRange(0, payloadLen)
            val storedMd5 = raw.copyOfRange(payloadLen, payloadLen + 16)
            val actualMd5 = md5Bytes(payload)
            if (!storedMd5.contentEquals(actualMd5)) {
                return FirmwareInfo(
                    protocol = "G3", formatId = "G3_CONTAINER", filename = fname,
                    fileSize = raw.size, payloadSize = 0, sha256 = sha, md5 = md5, valid = false,
                    errors = listOf("G3 V2.0 容器 MD5 校验失败"), modelHint = guessModelFromFilename(fname),
                    expectedVid = 0x0483, expectedPid = 0x572B, g3IsV2Container = true,
                    fromZip = fromZip, zipMember = zipMember, rawBytes = raw
                )
            }
            val cName = String(raw, payloadLen + 16, nameLen, Charsets.UTF_8)
            val (vecOk, _, reset) = checkArmCortexMVectors(payload)
            return FirmwareInfo(
                protocol = "G3", formatId = "G3_CONTAINER", filename = fname,
                fileSize = raw.size, payloadSize = payload.size, sha256 = sha, md5 = storedMd5.toHexLower(),
                valid = true,
                warnings = if (vecOk) emptyList() else listOf("容器载荷前 8 字节不符合常见 ARM 向量表"),
                modelHint = guessModelFromFilename(cName),
                expectedVid = 0x0483, expectedPid = 0x572B,
                targetMcu = "STM32 / AT32 (G3 V2.0 HID)",
                baseAddr = if (vecOk && reset != null) (reset and 0xFFFFFC00L) else null,
                g3IsV2Container = true, g3ContainerName = cName, armVectorOk = vecOk,
                fromZip = fromZip, zipMember = zipMember, rawBytes = raw, payload = payload
            )
        }

        val (vecOk, _, reset) = checkArmCortexMVectors(raw)
        val errors = if (raw.size < 1024) listOf("固件体积过小 (${raw.size}B)") else emptyList()
        val warnings = if (errors.isEmpty() && !vecOk) listOf("文件头不符合标准 ARM Cortex-M 向量表，请谨慎核对") else emptyList()
        return FirmwareInfo(
            protocol = "G3", formatId = "G3_RAW_BIN", filename = fname,
            fileSize = raw.size, payloadSize = raw.size, sha256 = sha, md5 = md5,
            valid = errors.isEmpty(), warnings = warnings, errors = errors,
            modelHint = guessModelFromFilename(fname),
            expectedVid = 0x0483, expectedPid = 0x572B,
            targetMcu = "STM32 / AT32 (G3 HID)",
            baseAddr = if (vecOk && reset != null) (reset and 0xFFFFFC00L) else null,
            g3IsV2Container = false, armVectorOk = vecOk,
            fromZip = fromZip, zipMember = zipMember, rawBytes = raw, payload = raw
        )
    }

    private fun normModelToken(text: String): String =
        NON_ALNUM_RE.replace(text.lowercase(Locale.US), "")

    fun extractModelStem(name: String): String {
        val base = name.trim().substringAfterLast('/').substringAfterLast('\\')
        val noExt = EXT_RE.replace(base, "")
        val cut = STEM_SPLIT_RE.split(noExt, 2).firstOrNull().orEmpty().trim(' ', '_', '-')
        return normModelToken(cut)
    }

    fun g3DeviceIdMatchesText(hwDeviceId: String, targetText: String): Boolean {
        val rawHw = hwDeviceId.trim()
        val rawTgt = targetText.trim().substringAfterLast('/').substringAfterLast('\\')
        val hwNorm = normModelToken(rawHw)
        if (hwNorm.length < 2 || rawTgt.isEmpty()) return false

        val tgtStem = extractModelStem(rawTgt)
        if (tgtStem.isEmpty()) return false
        if (hwNorm == tgtStem) return true

        val rawStem = EXT_RE.replace(rawTgt, "")
        if (rawStem.lowercase(Locale.US).startsWith(rawHw.lowercase(Locale.US))) {
            val rest = rawStem.substring(rawHw.length)
            if (rest.isEmpty()) return true
            if (rest[0] == '_' || rest[0] == '-' || rest[0] == ' ') {
                if (SINGLE_MOUNT_RE.containsMatchIn(rest)) return false
                if (VALID_SUFFIX_RE.containsMatchIn(rest)) return true
            }
            if (IT_NEXT_RE.containsMatchIn(rest)) return true
        }
        return false
    }

    fun g3DeviceIdMatchesFirmware(hwDeviceId: String, fw: FirmwareInfo): Boolean {
        val hwClean = hwDeviceId.trim()
        if (hwClean.isEmpty()) return false
        if (fw.g3IsV2Container && fw.g3ContainerName.isNotEmpty()) {
            return g3DeviceIdMatchesText(hwClean, fw.g3ContainerName)
        }
        return g3DeviceIdMatchesText(hwClean, fw.filename)
    }

    fun hexToBytes(hex: String): ByteArray? {
        if (hex.length % 2 != 0) return null
        val out = ByteArray(hex.length / 2)
        for (i in out.indices) {
            val hi = Character.digit(hex[i * 2], 16)
            val lo = Character.digit(hex[i * 2 + 1], 16)
            if (hi < 0 || lo < 0) return null
            out[i] = ((hi shl 4) or lo).toByte()
        }
        return out
    }
}

fun ByteArray.toHexLower(): String {
    val sb = StringBuilder(size * 2)
    for (b in this) sb.append(String.format(Locale.US, "%02x", b.toInt() and 0xFF))
    return sb.toString()
}

fun ByteArray.toHexSpaced(limit: Int = size): String {
    val n = minOf(size, limit)
    val sb = StringBuilder(n * 3)
    for (i in 0 until n) {
        if (i > 0) sb.append(' ')
        sb.append(String.format(Locale.US, "%02X", this[i].toInt() and 0xFF))
    }
    return sb.toString()
}
