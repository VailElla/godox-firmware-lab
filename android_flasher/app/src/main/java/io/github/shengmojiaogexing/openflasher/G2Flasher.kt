package io.github.shengmojiaogexing.openflasher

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

/**
 * Godox G2 (STM32 ST DfuSe v1.1a) 刷写状态机（与 PC 端 flasher/proto_g2.py 100% 对齐，含防擦 Bootloader 联锁）。
 */
class G2Flasher(
    private val tx: DfuControlTransport,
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
                        "B", "" -> 1L
                        "K" -> 1024L
                        "M" -> 1024L * 1024L
                        else -> 1L
                    }
                    val permVal = m.groupValues[4].lowercase(Locale.US)[0] - 'a' + 1
                    val r = (permVal and 1) != 0
                    val e = (permVal and 2) != 0
                    val w = (permVal and 4) != 0
                    val secSize = szNum * mult
                    repeat(count) {
                        sectors.add(FlashSector(addr, secSize, r, e, w))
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
                throw G2ProtocolError(
                    "固件目标区间 0x${start.toString(16)}..0x${end.toString(16)}（${size}B）" +
                        "超出设备 Flash 物理边界 0x${minAddr.toString(16)}..0x${maxAddr.toString(16)}，已禁止擦除防变砖！"
                )
            }
            val overlapping = sectors.filter { it.start < end && it.end > start }.sortedBy { it.start }
            if (overlapping.isEmpty()) {
                throw G2ProtocolError("目标地址未命中任何有效 Flash 扇区，已拒绝擦除")
            }
            val protected = overlapping.firstOrNull { !(it.erasable && it.writable) }
            if (protected != null) {
                throw G2ProtocolError(
                    "目标地址触及只读/受保护 Bootloader 分区 (0x${protected.start.toString(16)}..0x${protected.end.toString(16)})，已禁止擦除防变砖！"
                )
            }
            var covered = start
            for (s in overlapping) {
                if (s.start > covered) {
                    throw G2ProtocolError("目标地址在 0x${covered.toString(16)} 处存在未映射 Flash 空洞，已拒绝擦除")
                }
                covered = maxOf(covered, minOf(end, s.end))
            }
            if (covered < end) {
                throw G2ProtocolError("目标地址尾部超出可写 Flash 边界，已拒绝擦除")
            }
            return overlapping.map { it.start }
        }

        fun selectSectorsForRange(sectors: List<FlashSector>, start: Long, size: Int, fallbackPageSize: Long = 2048L): List<Long> {
            if (size <= 0) return emptyList()
            if (sectors.isNotEmpty()) return validateRangeAgainstSectors(sectors, start, size)
            val end = start + size.toLong()
            val out = mutableListOf<Long>()
            var cur = (start / fallbackPageSize) * fallbackPageSize
            while (cur < end) {
                out.add(cur)
                cur += fallbackPageSize
            }
            return out
        }
    }

    private val xferSize: Int = transferSize ?: tx.getDfuTransferSize().takeIf { it in 64..4096 } ?: 2048

    data class DfuStatus(val status: Int, val pollMs: Int, val state: Int)

    private fun getStatus(timeoutMs: Int = 5000): DfuStatus {
        val raw = tx.controlIn(0xA1, DFU_GETSTATUS, 0, iface, 6, timeoutMs)
        if (raw.size < 6) throw G2ProtocolError("DFU_GETSTATUS 返回长度不足: ${raw.size}B")
        val st = raw[0].toInt() and 0xFF
        val poll = (raw[1].toInt() and 0xFF) or
            ((raw[2].toInt() and 0xFF) shl 8) or
            ((raw[3].toInt() and 0xFF) shl 16)
        val state = raw[4].toInt() and 0xFF
        return DfuStatus(st, poll, state)
    }

    private fun clrStatus() {
        tx.controlOut(0x21, DFU_CLRSTATUS, 0, iface, ByteArray(0), 2000)
    }

    private fun abort() {
        tx.controlOut(0x21, DFU_ABORT, 0, iface, ByteArray(0), 2000)
    }

    private fun dnload(wValue: Int, data: ByteArray, timeoutMs: Int = 5000) {
        tx.controlOut(0x21, DFU_DNLOAD, wValue, iface, data, timeoutMs)
    }

    private fun upload(wValue: Int, length: Int, timeoutMs: Int = 5000): ByteArray =
        tx.controlIn(0xA1, DFU_UPLOAD, wValue, iface, length, timeoutMs)

    private fun makeIdle() {
        repeat(5) {
            val st = getStatus()
            if (st.state == STATE_DFU_IDLE && st.status == 0) return
            if (st.state == STATE_DFU_ERROR || st.status != 0) clrStatus() else abort()
        }
        val st = getStatus()
        if (st.state != STATE_DFU_IDLE || st.status != 0) {
            throw G2ProtocolError("无法使 G2 STM32 进入 dfuIDLE (state=${st.state}, status=${st.status})")
        }
    }

    private fun waitDnloadDone(actionDesc: String, timeoutMs: Long = 15_000L, minPollMs: Long = 5L) {
        val deadline = System.currentTimeMillis() + timeoutMs
        var transientErrs = 0
        while (true) {
            val st = try {
                getStatus(5000).also { transientErrs = 0 }
            } catch (e: TransportError) {
                transientErrs++
                if (transientErrs > 2 || System.currentTimeMillis() >= deadline) {
                    throw G2ProtocolError("G2 $actionDesc 等待设备响应超时（请检查是否已拆下电池及 OTG 数据线）", e)
                }
                Thread.sleep(100)
                continue
            }
            if (st.state == STATE_DFU_DNBUSY) {
                if (System.currentTimeMillis() > deadline) throw G2ProtocolError("G2 $actionDesc 超时")
                Thread.sleep(maxOf(minPollMs, minOf(st.pollMs.toLong(), 5000L)))
                continue
            }
            if (st.status != 0 || st.state == STATE_DFU_ERROR) {
                clrStatus()
                throw G2ProtocolError("G2 $actionDesc 失败 (bStatus=${st.status}, bState=${st.state})")
            }
            if (st.state == STATE_DFU_DNLOAD_IDLE || st.state == STATE_DFU_IDLE) return
            if (System.currentTimeMillis() > deadline) throw G2ProtocolError("G2 $actionDesc 状态异常 (state=${st.state})")
            Thread.sleep(10)
        }
    }

    private fun packAddrCmd(cmd: Int, addr: Long): ByteArray {
        val buf = ByteBuffer.allocate(5).order(ByteOrder.LITTLE_ENDIAN)
        buf.put(cmd.toByte())
        buf.putInt((addr and 0xFFFFFFFFL).toInt())
        return buf.array()
    }

    private fun setAddressPointer(addr: Long) {
        dnload(0, packAddrCmd(DFUSE_CMD_SET_ADDRESS, addr))
        waitDnloadDone("设置地址指针 0x${addr.toString(16)}")
    }

    private fun eraseSector(addr: Long) {
        val cmd = packAddrCmd(DFUSE_CMD_ERASE, addr)
        var lastErr: G2ProtocolError? = null
        for (attempt in 0 until 2) {
            try {
                dnload(0, cmd)
                waitDnloadDone("擦除扇区 0x${addr.toString(16)}", timeoutMs = 15_000L, minPollMs = 50L)
                return
            } catch (e: G2ProtocolError) {
                lastErr = e
                if (attempt == 0) {
                    runCatching { makeIdle() }
                    continue
                }
                throw e
            }
        }
        if (lastErr != null) throw lastErr
    }

    private fun leaveDfu(entryAddr: Long) {
        setAddressPointer(entryAddr)
        dnload(0, ByteArray(0))
        runCatching { getStatus(2000) }
    }

    private fun readFlashLayout(): Pair<String, List<FlashSector>> {
        val candidates = mutableListOf<Int>()
        tx.getDfuInterfaceStringIndex(0)?.takeIf { it > 0 }?.let { candidates.add(it) }
        for (idx in listOf(4, 5, 6, 3, 2, 1)) {
            if (idx !in candidates) candidates.add(idx)
        }
        for (idx in candidates) {
            val s = runCatching { tx.getStringDescriptor(idx) }.getOrNull().orEmpty()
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
        if (fw.g2Targets.isEmpty()) throw G2ProtocolError("G2 固件缺少有效 Target / Element 数据")
        val allElems = fw.g2Targets.flatMap { it.elements }
        val totalBytes = allElems.sumOf { it.size }
        if (totalBytes <= 0) throw G2ProtocolError("G2 固件所有 Element 均为空")

        progressCb?.invoke("init", 0, totalBytes, "正在初始化 STM32 ST DfuSe 并读取 Flash 扇区布局...")
        makeIdle()
        val (layoutStr, sectors) = readFlashLayout()
        if (layoutStr.isNotEmpty()) {
            progressCb?.invoke("init", 0, totalBytes, "Flash 映射: $layoutStr (xfer=${xferSize}B)")
        }

        // 先对全部 Element 核验 Flash 范围与 Bootloader 保护，再执行擦除
        val eraseAddrs = LinkedHashSet<Long>()
        for (el in allElems) {
            eraseAddrs.addAll(selectSectorsForRange(sectors, el.address, el.size))
        }

        // 擦除扇区
        var erased = 0
        for (addr in eraseAddrs) {
            if (cancelCheck?.invoke() == true) throw G2ProtocolError("用户中止了 G2 擦除")
            eraseSector(addr)
            erased++
            progressCb?.invoke("erase", erased, eraseAddrs.size, "正在擦除扇区 0x${addr.toString(16)} ($erased/${eraseAddrs.size})")
        }

        // 写入数据
        var written = 0
        for (el in allElems) {
            setAddressPointer(el.address)
            var blockNum = 0
            var pos = 0
            while (pos < el.size) {
                if (cancelCheck?.invoke() == true) throw G2ProtocolError("用户中止了 G2 写入（芯片已擦除，请重新完整刷入）")
                val len = minOf(xferSize, el.size - pos)
                val chunk = el.data.copyOfRange(pos, pos + len)
                dnload(2 + blockNum, chunk)
                waitDnloadDone("写入块 #$blockNum @ 0x${(el.address + pos).toString(16)}")
                pos += len
                written += len
                blockNum++
                progressCb?.invoke("write", written, totalBytes, "正在写入 G2 STM32 ($written/$totalBytes 字节)")
            }
        }

        // 可选回读校验
        if (verify) {
            var verified = 0
            for (el in allElems) {
                setAddressPointer(el.address)
                abort()
                var blockNum = 0
                var pos = 0
                while (pos < el.size) {
                    if (cancelCheck?.invoke() == true) throw G2ProtocolError("用户中止了 G2 校验")
                    val len = minOf(xferSize, el.size - pos)
                    val readBack = upload(2 + blockNum, len)
                    val expected = el.data.copyOfRange(pos, pos + len)
                    if (!readBack.contentEquals(expected)) {
                        throw G2ProtocolError("G2 回读校验失败！地址 0x${(el.address + pos).toString(16)} 处字节不一致")
                    }
                    pos += len
                    verified += len
                    blockNum++
                    progressCb?.invoke("verify", verified, totalBytes, "正在回读校验 G2 ($verified/$totalBytes 字节)")
                }
                abort()
            }
        }

        val entryAddr = allElems.first().address
        progressCb?.invoke("boot", totalBytes, totalBytes, "正在退出 DFU 并启动固件 (0x${entryAddr.toString(16)})...")
        leaveDfu(entryAddr)
        progressCb?.invoke("done", totalBytes, totalBytes, "G2 STM32 DfuSe 刷写完成（$totalBytes 字节）")
    }
}
