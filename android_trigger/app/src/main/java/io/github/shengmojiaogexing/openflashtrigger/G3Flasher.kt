package io.github.shengmojiaogexing.openflashtrigger

import java.nio.ByteBuffer
import java.nio.ByteOrder

class G3ProtocolError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

class G3Flasher(private val tx: FlashHidTransport) {

    companion object {
        const val REPORT_SIZE = 65
        const val BLOCK_SIZE = 1024
        const val CMD_PREPARE = 0x00
        const val CMD_START = 0x02
        const val CMD_BLOCK_LEGACY = 0x04
        const val CMD_BLOCK_V2 = 0x08
        const val CMD_PROBE = 0xA0
        const val RESP_PROBE_V2 = 0xA1

        fun buildFrame(cmd: Int, payload: ByteArray = ByteArray(0)): ByteArray {
            require(payload.size <= 57)
            val buf = ByteArray(REPORT_SIZE)
            buf[0] = 0x00; buf[1] = 0xAA.toByte(); buf[2] = 0x55; buf[3] = (cmd and 0xFF).toByte()
            if (payload.isNotEmpty()) System.arraycopy(payload, 0, buf, 4, payload.size)
            var sum = 0L
            for (i in 1 until 61) sum += (buf[i].toInt() and 0xFF)
            ByteBuffer.wrap(buf, 61, 4).order(ByteOrder.BIG_ENDIAN).putInt((sum and 0xFFFFFFFFL).toInt())
            return buf
        }

        fun parseResponse(raw: ByteArray): Pair<Int, ByteArray>? {
            if (raw.isEmpty()) return null
            val off = when {
                raw.size >= 65 && raw[0] == 0x00.toByte() && raw[1] == 0xAA.toByte() && raw[2] == 0x55.toByte() -> 1
                raw.size >= 64 && raw[0] == 0xAA.toByte() && raw[1] == 0x55.toByte() -> 0
                else -> return null
            }
            var expected = 0L
            for (i in 0 until 60) expected += (raw[off + i].toInt() and 0xFF)
            val actual = ByteBuffer.wrap(raw, off + 60, 4).order(ByteOrder.BIG_ENDIAN).int.toLong() and 0xFFFFFFFFL
            if (actual != (expected and 0xFFFFFFFFL)) return null
            return (raw[off + 2].toInt() and 0xFF) to raw.copyOfRange(off + 3, off + 60)
        }

        fun padBlock(chunk: ByteArray): ByteArray {
            if (chunk.size == BLOCK_SIZE) return chunk
            require(chunk.size <= BLOCK_SIZE)
            val out = ByteArray(BLOCK_SIZE) { 0xFF.toByte() }
            System.arraycopy(chunk, 0, out, 0, chunk.size)
            return out
        }

        fun buildBlockHeader(blockIdx: Int, totalBlocks: Int, block1024: ByteArray, v2Mode: Boolean): ByteArray {
            var blkSum = 0L
            for (b in block1024) blkSum += (b.toInt() and 0xFF)
            return if (v2Mode) {
                val p = ByteBuffer.allocate(8).order(ByteOrder.BIG_ENDIAN).putInt(blockIdx).putInt((blkSum and 0xFFFFFFFFL).toInt()).array()
                buildFrame(CMD_BLOCK_V2, p)
            } else {
                val cmd = if (totalBlocks > 0xFF) CMD_BLOCK_LEGACY or ((blockIdx ushr 4) and 0xF0) else CMD_BLOCK_LEGACY
                val p = ByteBuffer.allocate(5).order(ByteOrder.BIG_ENDIAN).put((blockIdx and 0xFF).toByte()).putInt((blkSum and 0xFFFFFFFFL).toInt()).array()
                buildFrame(cmd, p)
            }
        }

        private fun parseDeviceId(payload57: ByteArray): String {
            val end = minOf(32, payload57.size)
            var nul = end
            for (i in 0 until end) if (payload57[i] == 0.toByte()) { nul = i; break }
            return String(payload57, 0, nul, Charsets.UTF_8).trim()
        }

        fun probeDevice(tx: FlashHidTransport, timeoutMs: Int = 480, retries: Int = 2): Pair<Boolean, String> {
            repeat(4) {
                val stale = tx.readReport(10)
                if (stale.isEmpty()) return@repeat
                val parsed = parseResponse(stale)
                if (parsed != null && parsed.first == RESP_PROBE_V2) {
                    val id = parseDeviceId(parsed.second)
                    if (id.isNotEmpty()) return true to id
                }
            }
            val frame = buildFrame(CMD_PROBE)
            val rounds = maxOf(1, retries)
            val perRoundMs = maxOf(100, timeoutMs / rounds)
            for (rnd in 0 until rounds) {
                repeat(if (rnd == 0) 2 else 1) { tx.writeReport(frame) }
                val deadline = System.currentTimeMillis() + perRoundMs
                while (System.currentTimeMillis() < deadline) {
                    val raw = tx.readReport(minOf(80, maxOf(15, (deadline - System.currentTimeMillis()).toInt())))
                    if (raw.isEmpty()) continue
                    val parsed = parseResponse(raw) ?: continue
                    if (parsed.first == RESP_PROBE_V2) return true to parseDeviceId(parsed.second)
                }
            }
            return false to ""
        }
    }

    private fun drainRx() { repeat(8) { if (tx.readReport(10).isEmpty()) return } }

    private fun waitAck(
        stepName: String,
        timeoutMs: Long = 10_000L,
        pollMs: Int = 400,
        cancelCheck: (() -> Boolean)? = null,
        heartbeatCb: ((Long) -> Unit)? = null
    ): Pair<Int, ByteArray> {
        val t0 = System.currentTimeMillis()
        val deadline = t0 + timeoutMs
        var lastHb = t0
        var lastUnparsed: ByteArray? = null
        while (System.currentTimeMillis() < deadline) {
            if (cancelCheck?.invoke() == true) throw G3ProtocolError("用户中止了 G3 刷写（阶段：$stepName）")
            val now = System.currentTimeMillis()
            if (heartbeatCb != null && now - lastHb >= 2000L) {
                lastHb = now; heartbeatCb((now - t0) / 1000L)
            }
            val raw = tx.readReport(minOf(maxOf(50, pollMs), maxOf(15L, deadline - now).toInt()))
            if (raw.isEmpty()) continue
            val parsed = parseResponse(raw)
            if (parsed == null) {
                if (raw.any { it != 0.toByte() }) lastUnparsed = raw.copyOf(minOf(16, raw.size))
                continue
            }
            if (parsed.first == RESP_PROBE_V2) continue
            return parsed
        }
        val hint = lastUnparsed?.let { "（末次非标准回包前缀: ${it.toHexSpaced()}）" }.orEmpty()
        throw G3ProtocolError("G3 $stepName 等待设备 ACK 超时 (${timeoutMs / 1000}s)$hint")
    }

    fun flash(
        fw: FirmwareProbe.FirmwareInfo,
        expectedV2: Boolean? = null,
        expectedDeviceId: String = "",
        force: Boolean = false,
        progressCb: ((stage: String, done: Int, total: Int, msg: String) -> Unit)? = null,
        cancelCheck: (() -> Boolean)? = null
    ) {
        val payload = fw.payload
        val totalBytes = payload.size
        if (totalBytes <= 0) throw G3ProtocolError("G3 固件有效 payload 为空")

        progressCb?.invoke("init", 0, totalBytes, "开刷前实时 A0 握手复核...")
        val (liveV2, liveIdRaw) = probeDevice(tx, timeoutMs = 480, retries = 2)
        val liveId = liveIdRaw.trim()
        val expId = expectedDeviceId.trim()

        if (expectedV2 == false && liveV2) throw G3ProtocolError("硬件复核冲突：接入了 G3 V2.0 ('$liveId')，已中止防变砖")
        if (expectedV2 == true && !liveV2) throw G3ProtocolError("硬件复核失败：预期 G3 V2.0 ('$expId')，已拒绝降级为 Legacy")
        if (liveV2 && expId.isNotEmpty() && liveId.isNotEmpty() && !liveId.equals(expId, ignoreCase = true)) {
            throw G3ProtocolError("设备已更换：预期 '$expId'，实测 '$liveId'，已中止防变砖")
        }

        val v2Mode = liveV2
        val devId = liveId.ifEmpty { expId }
        if (v2Mode && !force) {
            if (devId.isEmpty() || !FirmwareProbe.g3DeviceIdMatchesFirmware(devId, fw)) {
                throw G3ProtocolError("G3 V2.0 设备 ID '${devId.ifEmpty { "未知" }}' 与固件主干不匹配，已阻止写入防变砖！")
            }
        } else if (!v2Mode && fw.g3IsV2Container && !force) {
            throw G3ProtocolError("固件为 G3 V2.0 容器，但设备未响应 V2.0 握手，已拒绝降级写入防变砖！")
        }

        val totalBlocks = (totalBytes + BLOCK_SIZE - 1) / BLOCK_SIZE
        if (!v2Mode && totalBlocks > 4096) throw G3ProtocolError("G3 Legacy 块号超出 4096 上限")

        val protoLabel = if (v2Mode) "G3 V2.0 (${devId.ifEmpty { "A1" }})" else "G3 Legacy"
        progressCb?.invoke("init", 0, totalBytes, "锁定 $protoLabel · $totalBytes B ($totalBlocks 块)")
        if (cancelCheck?.invoke() == true) throw G3ProtocolError("刷写已取消")

        drainRx()
        tx.writeReport(ByteArray(REPORT_SIZE))
        Thread.sleep(50)

        val eraseTimeoutMs = maxOf(45_000L, 25_000L + totalBlocks * 30L)
        progressCb?.invoke("erase", 0, totalBytes, "发送擦除指令 (cmd=0x00，最长等待 ${eraseTimeoutMs / 1000}s)...")
        tx.writeReport(buildFrame(CMD_PREPARE))
        waitAck(
            "准备/擦除 (cmd=0x00)",
            timeoutMs = eraseTimeoutMs,
            pollMs = 500,
            cancelCheck = cancelCheck,
            heartbeatCb = { sec -> progressCb?.invoke("erase", 0, totalBytes, "设备正在擦除 Flash，请勿拔线（已等 ${sec}s）...") }
        )

        progressCb?.invoke("erase", 0, totalBytes, "擦除完成，启动写入 (cmd=0x02)...")
        tx.writeReport(buildFrame(CMD_START))
        waitAck("启动传输 (cmd=0x02)", timeoutMs = 12_000L, cancelCheck = cancelCheck)

        val pkt65 = ByteArray(REPORT_SIZE)
        for (blkIdx in 0 until totalBlocks) {
            if (cancelCheck?.invoke() == true) throw G3ProtocolError("用户中止了 G3 刷写（芯片已擦除，请重新完整刷入）")
            val startOff = blkIdx * BLOCK_SIZE
            val endOff = minOf(totalBytes, startOff + BLOCK_SIZE)
            val block1024 = padBlock(payload.copyOfRange(startOff, endOff))
            tx.writeReport(buildBlockHeader(blkIdx, totalBlocks, block1024, v2Mode))
            for (sub in 0 until 16) {
                pkt65[0] = 0x00
                System.arraycopy(block1024, sub * 64, pkt65, 1, 64)
                tx.writeReport(pkt65)
            }
            waitAck("第 ${blkIdx + 1}/$totalBlocks 块", timeoutMs = 10_000L, cancelCheck = cancelCheck)
            progressCb?.invoke("write", endOff, totalBytes, "写入 $protoLabel (${blkIdx + 1}/$totalBlocks 块 · $endOff/$totalBytes B)")
        }
        progressCb?.invoke("done", totalBytes, totalBytes, "$protoLabel 刷写完成（$totalBytes 字节）！")
    }
}
