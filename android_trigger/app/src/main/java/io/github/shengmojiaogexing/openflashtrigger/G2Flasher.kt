package io.github.shengmojiaogexing.openflashtrigger

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Locale

class G2ProtocolError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

data class FlashSector(
    val start: Long,
    val size: Long,
    val readable: Boolean = true,
    val erasable: Boolean = true,
    val writable: Boolean = true
) {
    val end: Long get() = start + size
}

class G2Flasher(
    private val tx: FlashDfuTransport,
    private val iface: Int = 0,
    transferSize: Int? = null
) {
    companion object {
        const val DFU_DNLOAD = 0x01
        const val DFU_UPLOAD = 0x02
        const val DFU_GETSTATUS = 0x03
        const val DFU_CLRSTATUS = 0x04
        const val DFU_ABORT = 0x06
        const val DFUSE_CMD_SET_ADDRESS = 0x21
        const val DFUSE_CMD_ERASE = 0x41
        const val STATE_DFU_IDLE = 2
        const val STATE_DFU_DNBUSY = 4
        const val STATE_DFU_DNLOAD_IDLE = 5
        const val STATE_DFU_ERROR = 10

        private val SEG_RE = Regex("^\\s*(\\d+)\\*(\\d+)\\s*([BKMbkm]?)\\s*([a-gA-G])\\s*$")

        fun parseMemoryLayout(desc: String): List<FlashSector> {
            if (desc.isEmpty() || !desc.contains('/')) return emptyList()
            val parts = desc.split('/')
            if (parts.size < 3) return emptyList()
            val sectors = mutableListOf<FlashSector>()
            var idx = 1
            while (idx + 1 < parts.size) {
                val addrStr = parts[idx].trim().removePrefix("0x").removePrefix("0X")
                val segsStr = parts[idx + 1].trim()
                idx += 2
                var addr = addrStr.toLongOrNull(16) ?: continue
                for (seg in segsStr.split(',')) {
                    val m = SEG_RE.matchEntire(seg) ?: continue
                    val count = m.groupValues[1].toInt()
                    val szNum = m.groupValues[2].toLong()
                    val mult = when (m.groupValues[3].uppercase(Locale.US)) {
                        "B", "" -> 1L; "K" -> 1024L; "M" -> 1024L * 1024L; else -> 1L
                    }
                    val permVal = m.groupValues[4].lowercase(Locale.US)[0] - 'a' + 1
                    val secSize = szNum * mult
                    repeat(count) {
                        sectors.add(FlashSector(addr, secSize, (permVal and 1) != 0, (permVal and 2) != 0, (permVal and 4) != 0))
                        addr += secSize
                    }
                }
            }
            return sectors
        }

        fun validateRangeAgainstSectors(sectors: List<FlashSector>, start: Long, size: Int): List<Long> {
            if (size <= 0 || sectors.isEmpty()) return emptyList()
            val end = start + size.toLong()
            val minAddr = sectors.minOf { it.start }
            val maxAddr = sectors.maxOf { it.end }
            if (start < minAddr || end > maxAddr) {
                throw G2ProtocolError("固件目标区间超出设备 Flash 物理边界，已禁止擦除防变砖！")
            }
            val overlapping = sectors.filter { it.start < end && it.end > start }.sortedBy { it.start }
            if (overlapping.isEmpty()) throw G2ProtocolError("目标地址未命中有效 Flash 扇区")
            val protected = overlapping.firstOrNull { !(it.erasable && it.writable) }
            if (protected != null) {
                throw G2ProtocolError("目标地址触及只读 Bootloader 分区 (0x${protected.start.toString(16)})，已禁止擦除防变砖！")
            }
            var covered = start
            for (s in overlapping) {
                if (s.start > covered) throw G2ProtocolError("目标区间存在未映射 Flash 空洞")
                covered = maxOf(covered, minOf(end, s.end))
            }
            if (covered < end) throw G2ProtocolError("目标区间尾部超出可写 Flash 边界")
            return overlapping.map { it.start }
        }

        fun selectSectorsForRange(sectors: List<FlashSector>, start: Long, size: Int, fallbackPageSize: Long = 2048L): List<Long> {
            if (size <= 0) return emptyList()
            if (sectors.isNotEmpty()) return validateRangeAgainstSectors(sectors, start, size)
            val end = start + size.toLong()
            val out = mutableListOf<Long>()
            var cur = (start / fallbackPageSize) * fallbackPageSize
            while (cur < end) { out.add(cur); cur += fallbackPageSize }
            return out
        }
    }

    private val xferSize: Int = transferSize ?: tx.getDfuTransferSize().takeIf { it in 64..4096 } ?: 2048
    data class DfuStatus(val status: Int, val pollMs: Int, val state: Int)

    private fun getStatus(timeoutMs: Int = 5000): DfuStatus {
        val raw = tx.controlIn(0xA1, DFU_GETSTATUS, 0, iface, 6, timeoutMs)
        if (raw.size < 6) throw G2ProtocolError("DFU_GETSTATUS 长度不足: ${raw.size}B")
        val st = raw[0].toInt() and 0xFF
        val poll = (raw[1].toInt() and 0xFF) or ((raw[2].toInt() and 0xFF) shl 8) or ((raw[3].toInt() and 0xFF) shl 16)
        return DfuStatus(st, poll, raw[4].toInt() and 0xFF)
    }

    private fun clrStatus() { tx.controlOut(0x21, DFU_CLRSTATUS, 0, iface, ByteArray(0), 2000) }
    private fun abort() { tx.controlOut(0x21, DFU_ABORT, 0, iface, ByteArray(0), 2000) }
    private fun dnload(wValue: Int, data: ByteArray, timeoutMs: Int = 5000) { tx.controlOut(0x21, DFU_DNLOAD, wValue, iface, data, timeoutMs) }
    private fun upload(wValue: Int, length: Int, timeoutMs: Int = 5000): ByteArray = tx.controlIn(0xA1, DFU_UPLOAD, wValue, iface, length, timeoutMs)

    private fun makeIdle() {
        repeat(5) {
            val st = getStatus()
            if (st.state == STATE_DFU_IDLE && st.status == 0) return
            if (st.state == STATE_DFU_ERROR || st.status != 0) clrStatus() else abort()
        }
        val st = getStatus()
        if (st.state != STATE_DFU_IDLE || st.status != 0) throw G2ProtocolError("G2 无法进入 dfuIDLE")
    }

    private fun waitDnloadDone(actionDesc: String, timeoutMs: Long = 15_000L, minPollMs: Long = 5L) {
        val deadline = System.currentTimeMillis() + timeoutMs
        var errs = 0
        while (true) {
            val st = try { getStatus(5000).also { errs = 0 } } catch (e: FlashTransportError) {
                errs++
                if (errs > 2 || System.currentTimeMillis() >= deadline) throw G2ProtocolError("G2 $actionDesc 响应超时", e)
                Thread.sleep(100); continue
            }
            if (st.state == STATE_DFU_DNBUSY) {
                if (System.currentTimeMillis() > deadline) throw G2ProtocolError("G2 $actionDesc 超时")
                Thread.sleep(maxOf(minPollMs, minOf(st.pollMs.toLong(), 5000L))); continue
            }
            if (st.status != 0 || st.state == STATE_DFU_ERROR) {
                clrStatus(); throw G2ProtocolError("G2 $actionDesc 失败 (status=${st.status}, state=${st.state})")
            }
            if (st.state == STATE_DFU_DNLOAD_IDLE || st.state == STATE_DFU_IDLE) return
            if (System.currentTimeMillis() > deadline) throw G2ProtocolError("G2 $actionDesc 状态异常")
            Thread.sleep(10)
        }
    }

    private fun packAddrCmd(cmd: Int, addr: Long): ByteArray =
        ByteBuffer.allocate(5).order(ByteOrder.LITTLE_ENDIAN).put(cmd.toByte()).putInt((addr and 0xFFFFFFFFL).toInt()).array()

    private fun setAddressPointer(addr: Long) {
        dnload(0, packAddrCmd(DFUSE_CMD_SET_ADDRESS, addr))
        waitDnloadDone("设置地址 0x${addr.toString(16)}")
    }

    private fun eraseSector(addr: Long) {
        val cmd = packAddrCmd(DFUSE_CMD_ERASE, addr)
        for (attempt in 0 until 2) {
            try {
                dnload(0, cmd)
                waitDnloadDone("擦除扇区 0x${addr.toString(16)}", timeoutMs = 15_000L, minPollMs = 50L)
                return
            } catch (e: G2ProtocolError) {
                if (attempt == 0) { runCatching { makeIdle() }; continue }
                throw e
            }
        }
    }

    private fun readFlashLayout(): Pair<String, List<FlashSector>> {
        val cands = mutableListOf<Int>()
        tx.getDfuInterfaceStringIndex(0)?.takeIf { it > 0 }?.let { cands.add(it) }
        for (i in listOf(4, 5, 6, 3, 2, 1)) if (i !in cands) cands.add(i)
        for (i in cands) {
            val s = runCatching { tx.getStringDescriptor(i) }.getOrNull().orEmpty()
            if (s.startsWith("@") && s.lowercase(Locale.US).contains("0x08")) {
                val secs = parseMemoryLayout(s)
                if (secs.isNotEmpty()) return s to secs
            }
        }
        return "" to emptyList()
    }

    fun flash(
        fw: FirmwareProbe.FirmwareInfo,
        verify: Boolean = true,
        progressCb: ((stage: String, done: Int, total: Int, msg: String) -> Unit)? = null,
        cancelCheck: (() -> Boolean)? = null
    ) {
        if (fw.g2Targets.isEmpty()) throw G2ProtocolError("G2 固件缺少有效 Target / Element")
        val allElems = fw.g2Targets.flatMap { it.elements }
        val totalBytes = allElems.sumOf { it.size }
        if (totalBytes <= 0) throw G2ProtocolError("G2 固件为空")

        progressCb?.invoke("init", 0, totalBytes, "初始化 G2 ST DfuSe 并读取扇区表...")
        makeIdle()
        val (layoutStr, sectors) = readFlashLayout()
        if (layoutStr.isNotEmpty()) progressCb?.invoke("init", 0, totalBytes, "Flash: $layoutStr (xfer=${xferSize}B)")

        val eraseAddrs = LinkedHashSet<Long>()
        for (el in allElems) eraseAddrs.addAll(selectSectorsForRange(sectors, el.address, el.size))

        var erased = 0
        for (addr in eraseAddrs) {
            if (cancelCheck?.invoke() == true) throw G2ProtocolError("用户中止了 G2 擦除")
            eraseSector(addr)
            erased++
            progressCb?.invoke("erase", erased, eraseAddrs.size, "擦除扇区 0x${addr.toString(16)} ($erased/${eraseAddrs.size})")
        }

        var written = 0
        for (el in allElems) {
            setAddressPointer(el.address)
            var blk = 0; var pos = 0
            while (pos < el.size) {
                if (cancelCheck?.invoke() == true) throw G2ProtocolError("用户中止了 G2 写入")
                val len = minOf(xferSize, el.size - pos)
                dnload(2 + blk, el.data.copyOfRange(pos, pos + len))
                waitDnloadDone("写入块 #$blk")
                pos += len; written += len; blk++
                progressCb?.invoke("write", written, totalBytes, "正在写入 G2 ($written/$totalBytes B)")
            }
        }

        if (verify) {
            var verified = 0
            for (el in allElems) {
                setAddressPointer(el.address); abort()
                var blk = 0; var pos = 0
                while (pos < el.size) {
                    if (cancelCheck?.invoke() == true) throw G2ProtocolError("用户中止了 G2 校验")
                    val len = minOf(xferSize, el.size - pos)
                    val rb = upload(2 + blk, len)
                    if (!rb.contentEquals(el.data.copyOfRange(pos, pos + len))) {
                        throw G2ProtocolError("G2 回读校验失败 @0x${(el.address + pos).toString(16)}")
                    }
                    pos += len; verified += len; blk++
                    progressCb?.invoke("verify", verified, totalBytes, "正在校验 G2 ($verified/$totalBytes B)")
                }
                abort()
            }
        }

        val entry = allElems.first().address
        progressCb?.invoke("boot", totalBytes, totalBytes, "退出 DFU 并启动新固件...")
        setAddressPointer(entry)
        dnload(0, ByteArray(0))
        runCatching { getStatus(2000) }
        progressCb?.invoke("done", totalBytes, totalBytes, "G2 刷写完成（$totalBytes 字节）")
    }
}
