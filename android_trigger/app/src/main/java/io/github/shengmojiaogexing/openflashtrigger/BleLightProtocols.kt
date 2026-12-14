package io.github.shengmojiaogexing.openflashtrigger

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.spec.SecretKeySpec
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * 三品牌 BLE 常亮灯原生 Kotlin 协议库（零第三方依赖）。
 * 100% 逐字节对齐仓库 ble_bridge/protocols/{godox_mesh, zhiyun_zybl, sidande_sis, x3pro_uart}.py
 * 与 ble_bridge/tests/test_e2e.py 全量黄金向量。
 */
object BleLightProtocols {

    // =========================================================================
    // 1. 通用校验与十六进制工具
    // =========================================================================

    /** CRC-8/MAXIM-DOW (poly=0x31, reflected=0x8C, init=0x00) */
    fun crc8Maxim(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Int {
        var crc = 0
        for (i in offset until offset + length) {
            crc = crc xor (data[i].toInt() and 0xFF)
            repeat(8) {
                crc = if ((crc and 0x01) != 0) (crc ushr 1) xor 0x8C else (crc ushr 1)
            }
        }
        return crc and 0xFF
    }

    /** CRC-16/XMODEM (poly=0x1021, init=0x0000, non-reflected) —— 智云 ZYBL */
    fun crc16Xmodem(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Int {
        var crc = 0x0000
        for (i in offset until offset + length) {
            crc = crc xor ((data[i].toInt() and 0xFF) shl 8)
            repeat(8) {
                crc = if ((crc and 0x8000) != 0) ((crc shl 1) xor 0x1021) and 0xFFFF else (crc shl 1) and 0xFFFF
            }
        }
        return crc and 0xFFFF
    }

    /** CRC-16/MODBUS (poly=0xA001 reflected, init=0xFFFF) —— 斯丹德 SIS */
    fun crc16Modbus(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Int {
        var crc = 0xFFFF
        for (i in offset until offset + length) {
            crc = crc xor (data[i].toInt() and 0xFF)
            repeat(8) {
                crc = if ((crc and 0x0001) != 0) (crc ushr 1) xor 0xA001 else (crc ushr 1)
            }
        }
        return crc and 0xFFFF
    }

    fun xor8(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): Int {
        var acc = 0
        for (i in offset until offset + length) acc = acc xor (data[i].toInt() and 0xFF)
        return acc and 0xFF
    }

    fun hexToBytes(hex: String): ByteArray {
        val clean = hex.replace(" ", "").replace(":", "").replace("-", "").trim()
        require(clean.length % 2 == 0) { "Hex length must be even" }
        return ByteArray(clean.length / 2) { i ->
            clean.substring(i * 2, i * 2 + 2).toInt(16).toByte()
        }
    }

    fun bytesToHex(bytes: ByteArray): String {
        val sb = StringBuilder(bytes.size * 2)
        for (b in bytes) sb.append(String.format("%02x", b.toInt() and 0xFF))
        return sb.toString()
    }

    // =========================================================================
    // 2. 神牛 2.4G 0xBC 手动功率码 <-> 常亮灯亮度 (0..100%) 精确映射表
    // =========================================================================

    object GodoxPowerCodec {
        private val PWR_TO_DIM = intArrayOf(
            100, 97, 93, 90, 87, 84, 81, 78, 76, 73, 71, 68, 66, 64, 62, 59,
            57, 55, 54, 52, 50, 48, 47, 45, 44, 42, 41, 39, 38, 37, 35, 34,
            33, 32, 31, 30, 29, 28, 27, 26, 25, 24, 23, 23, 22, 21, 20, 20,
            19, 18, 18, 17, 16, 16, 15, 15, 14, 14, 13, 13, 12, 12, 12, 11,
            11, 11, 10, 10, 9, 9, 9, 9, 8, 8, 8, 7, 7, 7, 7, 6,
            6, 6, 6, 6, 5, 5, 5, 5, 5, 5, 4, 4, 4, 4, 4, 4,
            4, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 2, 2, 2, 2, 2,
            2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1,
            1, 1, 1
        )

        /** 0x00=1/1 .. 0x64=1/1024 .. 0x82=1/8192, 0xFE=1.1/1, 0xFF=OFF -> 0..100% */
        fun powerRawToDim(powerRaw: Int): Int {
            val p = powerRaw and 0xFF
            return when {
                p == 0xFF -> 0
                p == 0xFE -> 100
                p <= 0x82 -> PWR_TO_DIM[p]
                else -> 1
            }
        }

        fun dimToPowerRaw(dim: Int): Int {
            if (dim <= 0) return 0xFF
            if (dim >= 100) return 0x00
            var bestIdx = 0
            var bestDiff = 255
            for (i in PWR_TO_DIM.indices) {
                val diff = abs(PWR_TO_DIM[i] - dim)
                if (diff < bestDiff) {
                    bestDiff = diff
                    bestIdx = i
                    if (diff == 0) break
                }
            }
            return bestIdx
        }

        /** App 内 0..100 滑块值 (100=1/1, 50=1/32, 0=1/1024) <-> 0xBC 线编码 */
        fun powerDecimalToRaw(powerDecimal: Int): Int =
            if (powerDecimal < 0) 0xFF else (100 - powerDecimal.coerceIn(0, 100))

        fun powerRawToDecimal(powerRaw: Int): Int {
            val p = powerRaw and 0xFF
            return when {
                p == 0xFF -> -1
                p == 0xFE -> 100
                else -> (100 - p).coerceIn(0, 100)
            }
        }

        fun formatPowerRaw(powerRaw: Int): String {
            val p = powerRaw and 0xFF
            if (p == 0xFF) return "OFF"
            if (p == 0xFE) return "1.1/1"
            if (p > 0x82) return "1/8192"
            val q = p / 10
            val rem = p % 10
            return if (rem == 0) "1/${1 shl q}" else "1/${1 shl (q + 1)}+0.${10 - rem}"
        }
    }

    // =========================================================================
    // 3. 引闪器双向镜像事件解码器 (X3 USB HID IN & X3 Pro 0xF0 0xBB/0xB8)
    // =========================================================================

    sealed class TriggerMirrorEvent {
        data class GroupProp(val groupIndex: Int, val rfGroup: Int, val key: Int, val value: Int) : TriggerMirrorEvent()
        data class ShutterFire(val cmd: Int) : TriggerMirrorEvent()
        data class GlobalLamp(val on: Boolean) : TriggerMirrorEvent()
        data class HandshakePong(val protoVer: Int, val mirrorEnabled: Boolean) : TriggerMirrorEvent()
        data class FlashPulse(
            val fireCmd: Int,
            val phase: Int,
            val groupIndex: Int,
            val dim: Int,
            val cctKelvin: Int,
            val pulseMs: Int
        ) : TriggerMirrorEvent()
    }

    fun rfGroupToIndex(rfGroup: Int): Int = when (rfGroup and 0xFF) {
        in 0x0A..0x0F -> (rfGroup and 0xFF) - 0x0A  // A..F -> 0..5
        0x50 -> -1                                  // ALL
        in 0x00..0x09 -> 6 + (rfGroup and 0xFF)     // 0..9 -> 6..15
        else -> -2
    }

    fun indexToRfGroup(groupIndex: Int): Int = when {
        groupIndex in 0..5 -> 0x0A + groupIndex
        groupIndex == -1 -> 0x50
        groupIndex in 6..15 -> groupIndex - 6
        else -> 0x0A
    }

    fun groupIndexLabel(groupIndex: Int): String = when (groupIndex) {
        in 0..5 -> ('A' + groupIndex).toString()
        -1 -> "ALL"
        in 6..15 -> (groupIndex - 6).toString()
        else -> "?"
    }

    /** 解码 X3 Type-C USB HID IN 64B 上行事件报告：[5A A5 EVT A1 A2 A3 XOR SEQ] */
    fun decodeX3UsbInEvent(packet: ByteArray): TriggerMirrorEvent? {
        if (packet.size < 8) return null
        if ((packet[0].toInt() and 0xFF) != TriggerProtocol.X3_MAGIC_0) return null
        if ((packet[1].toInt() and 0xFF) != TriggerProtocol.X3_MAGIC_1) return null
        val evt = packet[2].toInt() and 0xFF
        val a1 = packet[3].toInt() and 0xFF
        val a2 = packet[4].toInt() and 0xFF
        val a3 = packet[5].toInt() and 0xFF
        val xorVal = packet[6].toInt() and 0xFF
        if ((evt xor a1 xor a2 xor a3) != xorVal) return null

        return when (evt) {
            TriggerProtocol.X3_EVT_PROP -> {
                val gi = rfGroupToIndex(a1)
                if (gi >= -1) TriggerMirrorEvent.GroupProp(gi, a1, a2, a3) else null
            }
            TriggerProtocol.X3_EVT_SHORT -> when (a1) {
                0x09, 0x0A, 0x21 -> TriggerMirrorEvent.ShutterFire(a1)
                0x88 -> TriggerMirrorEvent.GlobalLamp(false)
                0x89 -> TriggerMirrorEvent.GlobalLamp(true)
                else -> null
            }
            TriggerProtocol.X3_EVT_PONG -> TriggerMirrorEvent.HandshakePong(a1, a2 != 0)
            else -> null
        }
    }

    /** 解码 X3 Pro BLE Notify (0xFEC8) 上的 0xF0 0xBB / 0xF0 0xB8 / 0xF0 0xA1 镜像帧 */
    fun decodeX3ProNotifyFrame(frame: ByteArray): TriggerMirrorEvent? {
        if (frame.size < 4 || (frame[0].toInt() and 0xFF) != 0xF0) return null
        val cmd = frame[1].toInt() and 0xFF
        val len = frame[2].toInt() and 0xFF
        if (frame.size < 4 + len) return null
        val calcCrc = crc8Maxim(frame, 0, 3 + len)
        val rxCrc = frame[3 + len].toInt() and 0xFF
        if (calcCrc != rxCrc) return null

        return when (cmd) {
            // 0xBB GROUP_PROP_MIRROR (LEN=4): [gid, prop_key, prop_val, flags]
            0xBB -> {
                if (len < 4) return null
                val gid = frame[3].toInt() and 0xFF
                val pkey = frame[4].toInt() and 0xFF
                val pval = frame[5].toInt() and 0xFF
                val flags = frame[6].toInt() and 0xFF
                if ((flags and 0x01) != 0) {
                    when (pkey) {
                        0x88 -> TriggerMirrorEvent.GlobalLamp(false)
                        0x89 -> TriggerMirrorEvent.GlobalLamp(true)
                        0x09, 0x0A, 0x21 -> TriggerMirrorEvent.ShutterFire(pkey)
                        else -> null
                    }
                } else {
                    val gi = rfGroupToIndex(gid)
                    if (gi >= -1) TriggerMirrorEvent.GroupProp(gi, gid, pkey, pval) else null
                }
            }
            // 0xB8 EVENT_FLASH_PULSE (LEN=9): [fire_cmd, phase, brand_mask, gid, dim, cct_100k, pulse_lo, pulse_hi, mode]
            0xB8 -> {
                if (len < 9) return null
                val fireCmd = frame[3].toInt() and 0xFF
                val phase = frame[4].toInt() and 0xFF
                val gid = frame[6].toInt() and 0xFF
                val dim = frame[7].toInt() and 0xFF
                val cct = (frame[8].toInt() and 0xFF) * 100
                val ticks = (frame[9].toInt() and 0xFF) or ((frame[10].toInt() and 0xFF) shl 8)
                TriggerMirrorEvent.FlashPulse(fireCmd, phase, rfGroupToIndex(gid), dim, cct, ticks * 5)
            }
            // 原厂 0xA1 状态回传 (LEN>=7): [rawGrp, mode, pwrByte, modDim, ...]
            0xA1 -> {
                if (len < 3) return null
                val rawGrp = frame[3].toInt() and 0xFF
                val mode = frame[4].toInt() and 0xFF
                val pwrByte = if (mode == 0) 0xFF else (frame[5].toInt() and 0xFF)
                val gi = rfGroupToIndex(rawGrp)
                if (gi >= 0) TriggerMirrorEvent.GroupProp(gi, rawGrp, TriggerProtocol.RF_KEY_POWER, pwrByte) else null
            }
            else -> null
        }
    }

    // =========================================================================
    // 4. 神牛 (Godox) BLE Mesh 常亮灯协议 (SIG Mesh + Telink Vendor 0x0211)
    // =========================================================================

    object GodoxMesh {
        val UUID_PROXY_SERVICE: UUID = UUID.fromString("00001828-0000-1000-8000-00805f9b34fb")
        val UUID_PROXY_DATA_IN: UUID = UUID.fromString("00002add-0000-1000-8000-00805f9b34fb")
        val UUID_PROXY_DATA_OUT: UUID = UUID.fromString("00002ade-0000-1000-8000-00805f9b34fb")
        val UUID_PROV_SERVICE: UUID = UUID.fromString("00001827-0000-1000-8000-00805f9b34fb")

        const val OPCODE_REQ = 0x0211F0
        const val OPCODE_RSP = 0x0211F1

        // Telink Fast Provisioning 公开默认网络参数（蓝牙固件 >= 85）
        val TELINK_DEFAULT_NET_KEY: ByteArray = hexToBytes("a1d7364cd842ad18c17c74656c696e6b")
        val TELINK_DEFAULT_APP_KEY: ByteArray = hexToBytes("a2964771734fbd76e3b474656c696e6b")
        const val TELINK_DEFAULT_IV_INDEX: Int = 0x12345678

        const val FX_TRIGGER_AUTO_LOOP = 0x00
        const val FX_TRIGGER_MANUAL_ARMED = 0x01
        const val FX_TRIGGER_MANUAL_FIRE_ONCE = 0x02
        const val FX_TRIGGER_MANUAL_ARM_AND_FIRE = 0x03

        data class K2Result(val nid: Int, val encryptionKey: ByteArray, val privacyKey: ByteArray)
        data class DecryptedMeshMessage(val src: Int, val dst: Int, val seq: Int, val ttl: Int, val accessPayload: ByteArray)

        fun aes128EcbEncrypt(key: ByteArray, block: ByteArray): ByteArray {
            require(key.size == 16 && block.size == 16) { "AES-128 key and block must be 16 bytes" }
            val cipher = Cipher.getInstance("AES/ECB/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"))
            return cipher.doFinal(block)
        }

        private fun xorBlocks(a: ByteArray, b: ByteArray): ByteArray =
            ByteArray(minOf(a.size, b.size)) { i -> ((a[i].toInt() xor b[i].toInt()) and 0xFF).toByte() }

        private fun leftShift1Bit(block: ByteArray): ByteArray {
            val out = ByteArray(16)
            var carry = 0
            for (i in 15 downTo 0) {
                val v = block[i].toInt() and 0xFF
                out[i] = (((v shl 1) or carry) and 0xFF).toByte()
                carry = (v ushr 7) and 1
            }
            return out
        }

        /** RFC-4493 AES-128-CMAC */
        fun aesCmac(key: ByteArray, data: ByteArray): ByteArray {
            val rb = ByteArray(16).apply { this[15] = 0x87.toByte() }
            val l = aes128EcbEncrypt(key, ByteArray(16))
            var k1 = leftShift1Bit(l)
            if ((l[0].toInt() and 0x80) != 0) k1 = xorBlocks(k1, rb)
            var k2 = leftShift1Bit(k1)
            if ((k1[0].toInt() and 0x80) != 0) k2 = xorBlocks(k2, rb)

            val nBlocks = if (data.isEmpty()) 1 else (data.size + 15) / 16
            val complete = data.isNotEmpty() && (data.size % 16 == 0)
            val lastStart = (nBlocks - 1) * 16
            val mLast = if (complete) {
                xorBlocks(data.copyOfRange(lastStart, data.size), k1)
            } else {
                val padded = ByteArray(16)
                val remLen = data.size - lastStart
                if (remLen > 0) System.arraycopy(data, lastStart, padded, 0, remLen)
                padded[remLen] = 0x80.toByte()
                xorBlocks(padded, k2)
            }
            var x = ByteArray(16)
            for (i in 0 until nBlocks - 1) {
                x = aes128EcbEncrypt(key, xorBlocks(x, data.copyOfRange(i * 16, (i + 1) * 16)))
            }
            return aes128EcbEncrypt(key, xorBlocks(x, mLast))
        }

        private fun ccmCbcMac(key: ByteArray, nonce: ByteArray, plaintext: ByteArray, micLen: Int, aad: ByteArray = ByteArray(0)): ByteArray {
            require(nonce.size == 13 && (micLen == 4 || micLen == 8))
            val flags = ((if (aad.isNotEmpty()) 1 else 0) shl 6) or (((micLen - 2) / 2) shl 3) or 1
            val b0 = ByteArray(16)
            b0[0] = flags.toByte()
            System.arraycopy(nonce, 0, b0, 1, 13)
            b0[14] = ((plaintext.size ushr 8) and 0xFF).toByte()
            b0[15] = (plaintext.size and 0xFF).toByte()
            var x = aes128EcbEncrypt(key, b0)

            if (aad.isNotEmpty()) {
                val totalAad = 2 + aad.size
                val paddedLen = ((totalAad + 15) / 16) * 16
                val aadBuf = ByteArray(paddedLen)
                aadBuf[0] = ((aad.size ushr 8) and 0xFF).toByte()
                aadBuf[1] = (aad.size and 0xFF).toByte()
                System.arraycopy(aad, 0, aadBuf, 2, aad.size)
                var i = 0
                while (i < paddedLen) {
                    x = aes128EcbEncrypt(key, xorBlocks(x, aadBuf.copyOfRange(i, i + 16)))
                    i += 16
                }
            }
            if (plaintext.isNotEmpty()) {
                val paddedLen = ((plaintext.size + 15) / 16) * 16
                val ptBuf = ByteArray(paddedLen)
                System.arraycopy(plaintext, 0, ptBuf, 0, plaintext.size)
                var i = 0
                while (i < paddedLen) {
                    x = aes128EcbEncrypt(key, xorBlocks(x, ptBuf.copyOfRange(i, i + 16)))
                    i += 16
                }
            }
            return x.copyOfRange(0, micLen)
        }

        private fun ccmCtrCrypt(key: ByteArray, nonce: ByteArray, data: ByteArray): Pair<ByteArray, ByteArray> {
            val a0 = ByteArray(16).apply {
                this[0] = 0x01
                System.arraycopy(nonce, 0, this, 1, 13)
            }
            val s0 = aes128EcbEncrypt(key, a0)
            val out = ByteArray(data.size)
            var ctr = 1
            var i = 0
            while (i < data.size) {
                val ai = ByteArray(16).apply {
                    this[0] = 0x01
                    System.arraycopy(nonce, 0, this, 1, 13)
                    this[14] = ((ctr ushr 8) and 0xFF).toByte()
                    this[15] = (ctr and 0xFF).toByte()
                }
                val si = aes128EcbEncrypt(key, ai)
                val chunk = minOf(16, data.size - i)
                for (j in 0 until chunk) {
                    out[i + j] = ((data[i + j].toInt() xor si[j].toInt()) and 0xFF).toByte()
                }
                ctr++
                i += 16
            }
            return Pair(out, s0)
        }

        fun aesCcmEncrypt(key: ByteArray, nonce: ByteArray, plaintext: ByteArray, micLen: Int): ByteArray {
            val tag = ccmCbcMac(key, nonce, plaintext, micLen)
            val (ct, s0) = ccmCtrCrypt(key, nonce, plaintext)
            val encTag = xorBlocks(tag, s0.copyOfRange(0, micLen))
            return ct + encTag
        }

        fun aesCcmDecrypt(key: ByteArray, nonce: ByteArray, ctAndTag: ByteArray, micLen: Int): ByteArray {
            require(ctAndTag.size >= micLen) { "Ciphertext shorter than MIC" }
            val ct = ctAndTag.copyOfRange(0, ctAndTag.size - micLen)
            val encTag = ctAndTag.copyOfRange(ctAndTag.size - micLen, ctAndTag.size)
            val (pt, s0) = ccmCtrCrypt(key, nonce, ct)
            val expectedTag = ccmCbcMac(key, nonce, pt, micLen)
            val actualTag = xorBlocks(encTag, s0.copyOfRange(0, micLen))
            require(actualTag.contentEquals(expectedTag)) { "AES-CCM MIC verification failed" }
            return pt
        }

        fun meshS1(m: ByteArray): ByteArray = aesCmac(ByteArray(16), m)

        fun meshK2(netKey: ByteArray, p: ByteArray = byteArrayOf(0x00)): K2Result {
            val t = aesCmac(meshS1("smk2".toByteArray(Charsets.US_ASCII)), netKey)
            val t1 = aesCmac(t, p + byteArrayOf(0x01))
            val t2 = aesCmac(t, t1 + p + byteArrayOf(0x02))
            val t3 = aesCmac(t, t2 + p + byteArrayOf(0x03))
            return K2Result(t1[15].toInt() and 0x7F, t2, t3)
        }

        fun meshK3(netKey: ByteArray): ByteArray {
            val t = aesCmac(meshS1("smk3".toByteArray(Charsets.US_ASCII)), netKey)
            return aesCmac(t, "id64\u0001".toByteArray(Charsets.US_ASCII)).copyOfRange(8, 16)
        }

        fun meshK4(appKey: ByteArray): Int {
            val t = aesCmac(meshS1("smk4".toByteArray(Charsets.US_ASCII)), appKey)
            return aesCmac(t, "id6\u0001".toByteArray(Charsets.US_ASCII))[15].toInt() and 0x3F
        }

        private fun putU16Be(buf: ByteArray, off: Int, v: Int) {
            buf[off] = ((v ushr 8) and 0xFF).toByte()
            buf[off + 1] = (v and 0xFF).toByte()
        }

        private fun putU24Be(buf: ByteArray, off: Int, v: Int) {
            buf[off] = ((v ushr 16) and 0xFF).toByte()
            buf[off + 1] = ((v ushr 8) and 0xFF).toByte()
            buf[off + 2] = (v and 0xFF).toByte()
        }

        private fun putU32Be(buf: ByteArray, off: Int, v: Int) {
            buf[off] = ((v ushr 24) and 0xFF).toByte()
            buf[off + 1] = ((v ushr 16) and 0xFF).toByte()
            buf[off + 2] = ((v ushr 8) and 0xFF).toByte()
            buf[off + 3] = (v and 0xFF).toByte()
        }

        fun meshObfuscate(networkPdu: ByteArray, privacyKey: ByteArray, ivIndex: Int): ByteArray {
            val privPlain = ByteArray(16)
            putU32Be(privPlain, 5, ivIndex)
            System.arraycopy(networkPdu, 7, privPlain, 9, 7)
            val pecb = aes128EcbEncrypt(privacyKey, privPlain)
            val out = networkPdu.copyOf()
            for (i in 1..6) {
                out[i] = ((networkPdu[i].toInt() xor pecb[i - 1].toInt()) and 0xFF).toByte()
            }
            return out
        }

        fun meshEncryptAccess(accessPayload: ByteArray, appKey: ByteArray, ivIndex: Int, seq: Int, src: Int, dst: Int): ByteArray {
            val nonce = ByteArray(13)
            nonce[0] = 0x01
            nonce[1] = 0x00
            putU24Be(nonce, 2, seq)
            putU16Be(nonce, 5, src)
            putU16Be(nonce, 7, dst)
            putU32Be(nonce, 9, ivIndex)
            val aid = meshK4(appKey)
            return byteArrayOf((0x40 or aid).toByte()) + aesCcmEncrypt(appKey, nonce, accessPayload, 4)
        }

        fun meshDecryptAccess(encAccess: ByteArray, appKey: ByteArray, ivIndex: Int, seq: Int, src: Int, dst: Int): ByteArray {
            val nonce = ByteArray(13)
            nonce[0] = 0x01
            nonce[1] = 0x00
            putU24Be(nonce, 2, seq)
            putU16Be(nonce, 5, src)
            putU16Be(nonce, 7, dst)
            putU32Be(nonce, 9, ivIndex)
            return aesCcmDecrypt(appKey, nonce, encAccess.copyOfRange(1, encAccess.size), 4)
        }

        fun meshSegmentUpperTransport(headerByte: Int, upper: ByteArray, seqZero: Int): List<ByteArray> {
            val segSize = 12
            val count = (upper.size + segSize - 1) / segSize
            require(count in 1..32)
            val segN = count - 1
            val sz = seqZero and 0x1FFF
            val list = ArrayList<ByteArray>(count)
            for (segO in 0 until count) {
                val hdr = byteArrayOf(
                    (0x80 or (headerByte and 0x7F)).toByte(),
                    ((sz ushr 6) and 0x7F).toByte(),
                    (((sz and 0x3F) shl 2) or (segO ushr 3)).toByte(),
                    (((segO and 0x07) shl 5) or segN).toByte()
                )
                val end = minOf(upper.size, (segO + 1) * segSize)
                list.add(hdr + upper.copyOfRange(segO * segSize, end))
            }
            return list
        }

        fun meshPackNetworkPdu(
            lowerTransportPdu: ByteArray,
            netKey: ByteArray,
            ivIndex: Int,
            seq: Int,
            src: Int,
            dst: Int,
            ttl: Int = 10,
            ctl: Int = 0
        ): ByteArray {
            val k2 = meshK2(netKey)
            val ctlTtl = ((ctl and 1) shl 7) or (ttl and 0x7F)
            val nonce = ByteArray(13)
            nonce[0] = 0x00
            nonce[1] = ctlTtl.toByte()
            putU24Be(nonce, 2, seq)
            putU16Be(nonce, 5, src)
            putU32Be(nonce, 9, ivIndex)
            val plainNet = ByteArray(2 + lowerTransportPdu.size)
            putU16Be(plainNet, 0, dst)
            System.arraycopy(lowerTransportPdu, 0, plainNet, 2, lowerTransportPdu.size)
            val micLen = if (ctl != 0) 8 else 4
            val encNet = aesCcmEncrypt(k2.encryptionKey, nonce, plainNet, micLen)
            val byte0 = (((ivIndex and 1) shl 7) or k2.nid).toByte()
            val rawNet = ByteArray(7 + encNet.size)
            rawNet[0] = byte0
            rawNet[1] = ctlTtl.toByte()
            putU24Be(rawNet, 2, seq)
            putU16Be(rawNet, 5, src)
            System.arraycopy(encNet, 0, rawNet, 7, encNet.size)
            return meshObfuscate(rawNet, k2.privacyKey, ivIndex)
        }

        /** 打包 GATT Proxy Network PDUs（首字节 0x00，自动支持 <=11B 单包与 >11B 标准分片） */
        fun meshPackProxyPdus(
            accessPayload: ByteArray,
            netKey: ByteArray,
            appKey: ByteArray,
            ivIndex: Int,
            seq: Int,
            src: Int,
            dst: Int,
            ttl: Int = 10
        ): List<ByteArray> {
            val encAccess = meshEncryptAccess(accessPayload, appKey, ivIndex, seq, src, dst)
            val lowers = if (accessPayload.size <= 11) {
                listOf(encAccess)
            } else {
                meshSegmentUpperTransport(encAccess[0].toInt() and 0xFF, encAccess.copyOfRange(1, encAccess.size), seq and 0x1FFF)
            }
            return lowers.mapIndexed { idx, lower ->
                byteArrayOf(0x00) + meshPackNetworkPdu(lower, netKey, ivIndex, seq + idx, src, dst, ttl, 0)
            }
        }

        /** 打包 BLE Advertising Bearer AD Structure ([len, 0x2A, netPdu...]) */
        fun meshPackAdvBearerPdus(
            accessPayload: ByteArray,
            netKey: ByteArray,
            appKey: ByteArray,
            ivIndex: Int,
            seq: Int,
            src: Int,
            dst: Int,
            ttl: Int = 10
        ): List<ByteArray> = meshPackProxyPdus(accessPayload, netKey, appKey, ivIndex, seq, src, dst, ttl).map { proxy ->
            val net = proxy.copyOfRange(1, proxy.size)
            byteArrayOf((net.size + 1).toByte(), 0x2A) + net
        }

        fun meshReassembleAndDecryptProxyPdus(
            proxyPdus: List<ByteArray>,
            netKey: ByteArray,
            appKey: ByteArray,
            ivIndex: Int
        ): DecryptedMeshMessage {
            val k2 = meshK2(netKey)
            if (proxyPdus.size == 1) {
                val pdu = proxyPdus[0]
                require(pdu.isNotEmpty() && pdu[0].toInt() == 0x00)
                val deobf = meshObfuscate(pdu.copyOfRange(1, pdu.size), k2.privacyKey, ivIndex)
                val ctlTtl = deobf[1].toInt() and 0xFF
                val ttl = ctlTtl and 0x7F
                val seq = ((deobf[2].toInt() and 0xFF) shl 16) or ((deobf[3].toInt() and 0xFF) shl 8) or (deobf[4].toInt() and 0xFF)
                val src = ((deobf[5].toInt() and 0xFF) shl 8) or (deobf[6].toInt() and 0xFF)
                val nonce = ByteArray(13).apply {
                    this[0] = 0x00; this[1] = ctlTtl.toByte()
                    System.arraycopy(deobf, 2, this, 2, 5)
                    putU32Be(this, 9, ivIndex)
                }
                val plainNet = aesCcmDecrypt(k2.encryptionKey, nonce, deobf.copyOfRange(7, deobf.size), 4)
                val dst = ((plainNet[0].toInt() and 0xFF) shl 8) or (plainNet[1].toInt() and 0xFF)
                val lower = plainNet.copyOfRange(2, plainNet.size)
                if ((lower[0].toInt() and 0x80) == 0) {
                    val access = meshDecryptAccess(lower, appKey, ivIndex, seq, src, dst)
                    return DecryptedMeshMessage(src, dst, seq, ttl, access)
                }
            }
            val chunks = HashMap<Int, ByteArray>()
            var hdrByte = 0
            var src = 0
            var dst = 0
            var ttl = 0
            var firstSeq = 0
            var segNExpected = -1
            for (pdu in proxyPdus) {
                val deobf = meshObfuscate(pdu.copyOfRange(1, pdu.size), k2.privacyKey, ivIndex)
                val ctlTtl = deobf[1].toInt() and 0xFF
                ttl = ctlTtl and 0x7F
                val seq = ((deobf[2].toInt() and 0xFF) shl 16) or ((deobf[3].toInt() and 0xFF) shl 8) or (deobf[4].toInt() and 0xFF)
                src = ((deobf[5].toInt() and 0xFF) shl 8) or (deobf[6].toInt() and 0xFF)
                val nonce = ByteArray(13).apply {
                    this[0] = 0x00; this[1] = ctlTtl.toByte()
                    System.arraycopy(deobf, 2, this, 2, 5)
                    putU32Be(this, 9, ivIndex)
                }
                val plainNet = aesCcmDecrypt(k2.encryptionKey, nonce, deobf.copyOfRange(7, deobf.size), 4)
                dst = ((plainNet[0].toInt() and 0xFF) shl 8) or (plainNet[1].toInt() and 0xFF)
                val lower = plainNet.copyOfRange(2, plainNet.size)
                hdrByte = lower[0].toInt() and 0x7F
                val seqZero = ((lower[1].toInt() and 0x7F) shl 6) or ((lower[2].toInt() ushr 2) and 0x3F)
                val segO = ((lower[2].toInt() and 0x03) shl 3) or ((lower[3].toInt() ushr 5) and 0x07)
                segNExpected = lower[3].toInt() and 0x1F
                if (segO == 0) {
                    firstSeq = (seq and 0x1FFF.inv()) or seqZero
                    if (firstSeq > seq) firstSeq -= 0x2000
                }
                chunks[segO] = lower.copyOfRange(4, lower.size)
            }
            var totalLen = 0
            for (i in 0..segNExpected) totalLen += chunks[i]!!.size
            val upper = ByteArray(1 + totalLen)
            upper[0] = hdrByte.toByte()
            var pos = 1
            for (i in 0..segNExpected) {
                val c = chunks[i]!!
                System.arraycopy(c, 0, upper, pos, c.size)
                pos += c.size
            }
            val access = meshDecryptAccess(upper, appKey, ivIndex, firstSeq, src, dst)
            return DecryptedMeshMessage(src, dst, firstSeq, ttl, access)
        }

        // --- 神牛 Vendor Model V2 / V3 业务指令 ---

        fun wrapAccessPayload(frame: ByteArray, opcode: Int = OPCODE_REQ): ByteArray =
            byteArrayOf((opcode and 0xFF).toByte(), ((opcode ushr 8) and 0xFF).toByte(), ((opcode ushr 16) and 0xFF).toByte()) + frame

        private fun splitBrightness(brightness: Double): Pair<Int, Int> {
            val clamped = brightness.coerceIn(0.0, 100.0)
            val tenthsTotal = (clamped * 10.0).roundToInt()
            return Pair(tenthsTotal / 10, tenthsTotal % 10)
        }

        fun buildV2(subCmd: Int, endByte: Int, data: ByteArray): ByteArray {
            require(data.size <= 5)
            val out = ByteArray(8)
            out[0] = (subCmd and 0xFF).toByte()
            for (i in 0 until 5) {
                out[1 + i] = if (i < data.size) data[i] else 0xFF.toByte()
            }
            out[6] = (endByte and 0xFF).toByte()
            out[7] = crc8Maxim(out, 0, 7).toByte()
            return out
        }

        fun buildV3(subCmd: Int, body: ByteArray): ByteArray {
            val totalLen = body.size + 3
            require(totalLen <= 255)
            val out = ByteArray(totalLen)
            out[0] = (subCmd and 0xFF).toByte()
            out[1] = totalLen.toByte()
            System.arraycopy(body, 0, out, 2, body.size)
            out[totalLen - 1] = crc8Maxim(out, 0, totalLen - 1).toByte()
            return out
        }

        /** 开关机 (0xFE)：极性反转！0x00=开, 0x01=关 */
        fun cmdPower(on: Boolean): ByteArray = buildV2(0xFE, 0xFF, byteArrayOf(if (on) 0x00 else 0x01))

        /** CCT 双色温 (0xF0) */
        fun cmdCct(brightness: Double, kelvin: Int, gm: Int = 0, supportsGm: Boolean = false, curve: Int = 0): ByteArray {
            val (pct, tenths) = splitBrightness(brightness)
            val k = kelvin.coerceIn(1800, 10000)
            val g = gm.coerceIn(-50, 50)
            val curveB = if (curve in 0..3) curve else 0xFF
            return buildV2(
                0xF0, tenths,
                byteArrayOf(
                    pct.toByte(),
                    (k / 100).toByte(),
                    ((g + 50) and 0xFF).toByte(),
                    curveB.toByte(),
                    (if (supportsGm) (g and 0xFF) else 0).toByte()
                )
            )
        }

        /** HSI 全彩 (0xF1)：Hue 为小端 u16le */
        fun cmdHsi(brightness: Double, hue: Int, saturation: Int, mode: Int = 0): ByteArray {
            val (pct, tenths) = splitBrightness(brightness)
            val h = hue.coerceIn(0, 360)
            val s = saturation.coerceIn(0, 100)
            return buildV2(
                0xF1, tenths,
                byteArrayOf(pct.toByte(), (h and 0xFF).toByte(), ((h ushr 8) and 0xFF).toByte(), s.toByte(), (mode and 0xFF).toByte())
            )
        }

        /** 8-bit RGBW (0xF2) */
        fun cmdRgbw(brightness: Double, r: Int, g: Int, b: Int, w: Int = 0): ByteArray {
            val (pct, tenths) = splitBrightness(brightness)
            return buildV2(0xF2, tenths, byteArrayOf(pct.toByte(), r.toByte(), g.toByte(), b.toByte(), w.toByte()))
        }

        /** 旧代 FX (0xF3 V2) */
        fun cmdFxV2(brightness: Int, symbol: Int, speed: Int = 0): ByteArray =
            buildV2(0xF3, 0xFF, byteArrayOf(brightness.coerceIn(0, 100).toByte(), symbol.toByte(), speed.toByte()))

        /** 新版 V3 参数化闪光特效 (0xF7, selector=0x00)：支持硬件单次触发 (trigger=0x01 待命 / 0x02 单次爆闪回暗) */
        fun cmdFxV3Flash(
            brightness: Double,
            speed: Int = 100,
            trigger: Int = FX_TRIGGER_MANUAL_FIRE_ONCE,
            mode: Int = 1,
            option: Int = 0,
            optionValue: Int = 56,
            gm: Int? = null
        ): ByteArray {
            val (pct, tenths) = splitBrightness(brightness)
            val gmB = gm ?: if (option == 0) 50 else 100
            val v0: Byte
            val v1: Byte
            if (option == 1) {
                v0 = ((optionValue ushr 8) and 0xFF).toByte()
                v1 = (optionValue and 0xFF).toByte()
            } else {
                v0 = (optionValue and 0xFF).toByte()
                v1 = 0xFF.toByte()
            }
            val body = byteArrayOf(
                pct.toByte(), tenths.toByte(), 0x00,
                (speed and 0xFF).toByte(), (trigger and 0xFF).toByte(),
                (mode and 0xFF).toByte(), (option and 0xFF).toByte(),
                v0, v1, (gmB and 0xFF).toByte()
            )
            return buildV3(0xF7, body)
        }

        /** 调光平滑度 (0xFC): 0=OFF(最快瞬态), 1=Fast, 2=Smooth */
        fun cmdSmoothness(level: Int): ByteArray =
            buildV3(0xFC, byteArrayOf(0x03, 0x04, 0x01, 0x01, (level and 0xFF).toByte()))
    }

    // =========================================================================
    // 5. 智云 (Zhiyun) ZYBL 免配对直连协议 (0xFEE9)
    // =========================================================================

    object ZhiyunZybl {
        val UUID_SERVICE: UUID = UUID.fromString("0000fee9-0000-1000-8000-00805f9b34fb")
        val UUID_WRITE: UUID = UUID.fromString("d44bc439-abfd-45a2-b575-925416129600")
        val UUID_NOTIFY: UUID = UUID.fromString("d44bc439-abfd-45a2-b575-925416129601")

        const val CMD_NATIVE_FX_MODE = 0x0A01
        const val CMD_BRIGHTNESS = 0x1001
        const val CMD_CCT = 0x1002
        const val CMD_RGB = 0x1003
        const val CMD_HUE = 0x1004
        const val CMD_SATURATION = 0x1005
        const val CMD_SLEEP_POWER = 0x1008
        const val CMD_HSI = 0x100A
        const val CMD_DEVICE_INFO = 0x2003
        const val CMD_DEVICE_ID = 0x2005

        data class Profile(val name: String, val target: Int, val opWrite: Int = 0x01)

        val PROFILE_PL103_G60 = Profile("PL103_G60", 0x0000, 0x01)
        val PROFILE_X100 = Profile("X100", 0x8003, 0x01)
        val PROFILE_M20C = Profile("M20C", 0x8000, 0x01)
        val PROFILE_MESH_SDK = Profile("MESH_SDK", 0x0001, 0x33)

        fun profileForDeviceName(name: String): Profile {
            val up = name.uppercase()
            return when {
                up.contains("PL105") || up.contains("X100") -> PROFILE_X100
                up.contains("PLM103") || up.contains("M20") -> PROFILE_M20C
                else -> PROFILE_PL103_G60
            }
        }

        data class Frame(val cmd: Int, val seq: Int, val payload: ByteArray, val msgType: Int = 0x0100)

        fun encodeFrame(cmd: Int, seq: Int, payload: ByteArray = ByteArray(0), msgType: Int = 0x0100): ByteArray {
            val bodyLen = 6 + payload.size
            val body = ByteArray(bodyLen)
            val bb = ByteBuffer.wrap(body).order(ByteOrder.LITTLE_ENDIAN)
            bb.putShort((msgType and 0xFFFF).toShort())
            bb.putShort((seq and 0xFFFF).toShort())
            bb.putShort((cmd and 0xFFFF).toShort())
            bb.put(payload)
            val crc = crc16Xmodem(body)
            val out = ByteArray(4 + bodyLen + 2)
            out[0] = 0x24
            out[1] = 0x3C
            out[2] = (bodyLen and 0xFF).toByte()
            out[3] = ((bodyLen ushr 8) and 0xFF).toByte()
            System.arraycopy(body, 0, out, 4, bodyLen)
            out[4 + bodyLen] = (crc and 0xFF).toByte()
            out[5 + bodyLen] = ((crc ushr 8) and 0xFF).toByte()
            return out
        }

        fun decodeFrame(raw: ByteArray): Frame {
            require(raw.size >= 12 && raw[0].toInt() == 0x24 && raw[1].toInt() == 0x3C) { "Invalid Zhiyun magic" }
            val bodyLen = (raw[2].toInt() and 0xFF) or ((raw[3].toInt() and 0xFF) shl 8)
            require(bodyLen >= 6 && raw.size == bodyLen + 6) { "Zhiyun length mismatch" }
            val rxCrc = (raw[raw.size - 2].toInt() and 0xFF) or ((raw[raw.size - 1].toInt() and 0xFF) shl 8)
            val calcCrc = crc16Xmodem(raw, 4, bodyLen)
            require(rxCrc == calcCrc) { "Zhiyun CRC16 mismatch" }
            val bb = ByteBuffer.wrap(raw, 4, bodyLen).order(ByteOrder.LITTLE_ENDIAN)
            val msgType = bb.short.toInt() and 0xFFFF
            val seq = bb.short.toInt() and 0xFFFF
            val cmd = bb.short.toInt() and 0xFFFF
            val payload = raw.copyOfRange(10, 4 + bodyLen)
            return Frame(cmd, seq, payload, msgType)
        }

        private fun funcPayload(target: Int, op: Int, valueBytes: ByteArray): ByteArray {
            val out = ByteArray(3 + valueBytes.size)
            out[0] = (target and 0xFF).toByte()
            out[1] = ((target ushr 8) and 0xFF).toByte()
            out[2] = (op and 0xFF).toByte()
            System.arraycopy(valueBytes, 0, out, 3, valueBytes.size)
            return out
        }

        fun cmdGlobalQuery(cmd: Int, seq: Int = 1): ByteArray = encodeFrame(cmd, seq, ByteArray(0))

        /** 亮度 0x1001 (19B 极速帧): brightness == null 为读取查询 */
        fun cmdBrightness(brightness: Float?, seq: Int = 1, profile: Profile = PROFILE_PL103_G60): ByteArray {
            val buf = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN)
            val op = if (brightness == null) {
                buf.putFloat(0f); 0x00
            } else {
                buf.putFloat(brightness.coerceIn(0f, 100f)); profile.opWrite
            }
            return encodeFrame(CMD_BRIGHTNESS, seq, funcPayload(profile.target, op, buf.array()))
        }

        /** 色温 0x1002 (17B): kelvin == null 为读取查询 */
        fun cmdCct(kelvin: Int?, seq: Int = 1, profile: Profile = PROFILE_PL103_G60): ByteArray {
            val buf = ByteBuffer.allocate(2).order(ByteOrder.LITTLE_ENDIAN)
            val op = if (kelvin == null) {
                buf.putShort(0); 0x00
            } else {
                buf.putShort(kelvin.coerceIn(2500, 10000).toShort()); profile.opWrite
            }
            return encodeFrame(CMD_CCT, seq, funcPayload(profile.target, op, buf.array()))
        }

        fun cmdHue(hue: Float, seq: Int = 1, profile: Profile = PROFILE_M20C): ByteArray {
            val buf = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putFloat(hue.coerceIn(0f, 360f))
            return encodeFrame(CMD_HUE, seq, funcPayload(profile.target, profile.opWrite, buf.array()))
        }

        fun cmdSaturation(sat: Float, seq: Int = 1, profile: Profile = PROFILE_M20C): ByteArray {
            val buf = ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putFloat(sat.coerceIn(0f, 100f))
            return encodeFrame(CMD_SATURATION, seq, funcPayload(profile.target, profile.opWrite, buf.array()))
        }

        fun cmdHsi(hue: Float, sat: Float, intensity: Int, seq: Int = 1, profile: Profile = PROFILE_PL103_G60): ByteArray {
            val buf = ByteBuffer.allocate(10).order(ByteOrder.LITTLE_ENDIAN)
                .putFloat(hue.coerceIn(0f, 360f))
                .putFloat(sat.coerceIn(0f, 100f))
                .putShort(intensity.coerceIn(0, 100).toShort())
            return encodeFrame(CMD_HSI, seq, funcPayload(profile.target, profile.opWrite, buf.array()))
        }

        fun cmdSleepPower(state: Int, seq: Int = 1, profile: Profile = PROFILE_M20C): ByteArray =
            encodeFrame(CMD_SLEEP_POWER, seq, funcPayload(profile.target, profile.opWrite, byteArrayOf((state and 0xFF).toByte())))

        fun cmdNativeFxMode(mode: Int, seq: Int = 1): ByteArray =
            encodeFrame(CMD_NATIVE_FX_MODE, seq, byteArrayOf((mode and 0xFF).toByte()))
    }

    // =========================================================================
    // 6. 斯丹德 (Sidande) 新协议 SIS (0xA002) & 旧协议 Nor_Photo (6E400001)
    // =========================================================================

    object SidandeSis {
        val UUID_SIS_SERVICE: UUID = UUID.fromString("0000a002-0000-1000-8000-00805f9b34fb")
        val UUID_SIS_WRITE: UUID = UUID.fromString("0000c304-0000-1000-8000-00805f9b34fb")
        val UUID_SIS_NOTIFY: UUID = UUID.fromString("0000c305-0000-1000-8000-00805f9b34fb")

        val UUID_NOR_SERVICE: UUID = UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
        val UUID_NOR_WRITE: UUID = UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e")
        val UUID_NOR_NOTIFY: UUID = UUID.fromString("6e400003-b5a3-f393-e0a9-e50e24dcca9e")

        const val DEFAULT_TARGET = 0x03
        const val CMD_LIGHT_CONTROL = 0x01
        const val CMD_QUERY_DEVICE_INFO = 0x21
        const val MODE_CCT = 1
        const val MODE_HSI = 2
        const val MODE_FX = 3

        const val NOR_CMD_MODE = 0x01
        const val NOR_CMD_SUB_SELECT = 0x02
        const val NOR_CMD_SUB_VALUE = 0x03
        const val NOR_CMD_BRIGHTNESS = 0x05

        data class SisFrame(val targetAddr: Int, val cmdType: Int, val payload: ByteArray, val crc: Int)

        fun packFrame(cmdType: Int, payload: ByteArray = ByteArray(0), targetAddr: Int = DEFAULT_TARGET): ByteArray {
            val bodyLen = 4 + payload.size
            val body = ByteArray(bodyLen)
            body[0] = (targetAddr and 0xFF).toByte()
            body[1] = (cmdType and 0xFF).toByte()
            body[2] = ((payload.size ushr 8) and 0xFF).toByte()
            body[3] = (payload.size and 0xFF).toByte()
            System.arraycopy(payload, 0, body, 4, payload.size)
            val crc = crc16Modbus(body)
            val out = ByteArray(2 + bodyLen + 2)
            out[0] = 0x55
            out[1] = 0xAA.toByte()
            System.arraycopy(body, 0, out, 2, bodyLen)
            out[2 + bodyLen] = (crc and 0xFF).toByte()
            out[3 + bodyLen] = ((crc ushr 8) and 0xFF).toByte()
            return out
        }

        fun unpackFrame(raw: ByteArray): SisFrame {
            require(raw.size >= 8 && (raw[0].toInt() and 0xFF) == 0x55 && (raw[1].toInt() and 0xFF) == 0xAA) { "Invalid SIS header" }
            val target = raw[2].toInt() and 0xFF
            val cmd = raw[3].toInt() and 0xFF
            val dataLen = ((raw[4].toInt() and 0xFF) shl 8) or (raw[5].toInt() and 0xFF)
            require(raw.size == 8 + dataLen) { "SIS length mismatch" }
            val rxCrc = (raw[raw.size - 2].toInt() and 0xFF) or ((raw[raw.size - 1].toInt() and 0xFF) shl 8)
            val calcCrc = crc16Modbus(raw, 2, 4 + dataLen)
            require(rxCrc == calcCrc) { "SIS CRC16-MODBUS mismatch" }
            return SisFrame(target, cmd, raw.copyOfRange(6, 6 + dataLen), rxCrc)
        }

        private fun padPayload(base: ByteArray, isLcp: Boolean): ByteArray {
            val targetLen = if (isLcp) 13 else 5
            if (base.size == targetLen) return base
            val out = ByteArray(targetLen)
            System.arraycopy(base, 0, out, 0, minOf(base.size, targetLen))
            return out
        }

        fun cmdQuery(cmdType: Int = CMD_QUERY_DEVICE_INFO): ByteArray = packFrame(cmdType, byteArrayOf(0x01))

        /** CCT 模式 (Cmd 0x01, Mode 0x01): brightness 0=关, cctKelvin u16be, colorScale=0..100 */
        fun cmdCct(brightness: Int, cctKelvin: Int, colorScale: Int = 0, isLcp: Boolean = false): ByteArray {
            val k = cctKelvin.coerceIn(2500, 9900)
            val p = byteArrayOf(
                MODE_CCT.toByte(),
                brightness.coerceIn(0, 100).toByte(),
                ((k ushr 8) and 0xFF).toByte(),
                (k and 0xFF).toByte(),
                colorScale.coerceIn(0, 100).toByte()
            )
            return packFrame(CMD_LIGHT_CONTROL, padPayload(p, isLcp))
        }

        /** HSI 模式 (Cmd 0x01, Mode 0x02): 修复官方 JS hue=256 Bug -> 标准大端 01 00 */
        fun cmdHsi(brightness: Int, hue: Int, saturation: Int, isLcp: Boolean = false): ByteArray {
            val h = hue.coerceIn(0, 360)
            val p = byteArrayOf(
                MODE_HSI.toByte(),
                brightness.coerceIn(0, 100).toByte(),
                ((h ushr 8) and 0xFF).toByte(),
                (h and 0xFF).toByte(),
                saturation.coerceIn(0, 100).toByte()
            )
            return packFrame(CMD_LIGHT_CONTROL, padPayload(p, isLcp))
        }

        fun cmdFx(brightness: Int, groupNumber: Int, itemNumber: Int, isLcp: Boolean = false): ByteArray {
            val p = byteArrayOf(
                MODE_FX.toByte(),
                brightness.coerceIn(0, 100).toByte(),
                groupNumber.coerceIn(1, 9).toByte(),
                itemNumber.coerceIn(1, 4).toByte(),
                0x00
            )
            return packFrame(CMD_LIGHT_CONTROL, padPayload(p, isLcp))
        }

        fun cmdCustomRainbow(brightness: Int, speed: Int = 2, direction: Int = 0, strobeFreq: Int = 0): ByteArray {
            val p = ByteArray(13)
            p[0] = MODE_FX.toByte()
            p[1] = brightness.coerceIn(0, 100).toByte()
            p[2] = 8
            p[3] = 4
            p[4] = 0
            p[5] = speed.coerceIn(0, 7).toByte()
            p[6] = direction.coerceIn(0, 1).toByte()
            p[7] = strobeFreq.coerceIn(0, 10).toByte()
            return packFrame(CMD_LIGHT_CONTROL, p)
        }

        fun cmdCustomFlow(
            brightness: Int,
            colors: List<Int>,
            flowMode: Int,
            speed: Int = 0,
            direction: Int = 0,
            breatheInterval: Int = 1,
            strobeFreq: Int = 0
        ): ByteArray {
            val cols = colors.take(4)
            val p1: Int
            val p2: Int
            when (flowMode) {
                0 -> { p1 = speed.coerceIn(0, 7); p2 = direction.coerceIn(0, 1) }
                1 -> { p1 = 0; p2 = 0 }
                2 -> { p1 = breatheInterval.coerceIn(1, 10); p2 = 0 }
                else -> { p1 = strobeFreq.coerceIn(0, 10); p2 = 0 }
            }
            val p = byteArrayOf(
                MODE_FX.toByte(), brightness.coerceIn(0, 100).toByte(), 9, 4, 0,
                cols.size.toByte(),
                (cols.getOrElse(0) { 0 } and 7).toByte(),
                (cols.getOrElse(1) { 0 } and 7).toByte(),
                (cols.getOrElse(2) { 0 } and 7).toByte(),
                (cols.getOrElse(3) { 0 } and 7).toByte(),
                flowMode.coerceIn(0, 3).toByte(),
                p1.toByte(), p2.toByte()
            )
            return packFrame(CMD_LIGHT_CONTROL, p)
        }

        // --- 旧协议 Nor_Photo 6B 小端 + XOR ---

        fun norPackFrame(cmd: Int, valueU32: Long): ByteArray {
            val out = ByteArray(6)
            out[0] = (cmd and 0xFF).toByte()
            out[1] = (valueU32 and 0xFF).toByte()
            out[2] = ((valueU32 ushr 8) and 0xFF).toByte()
            out[3] = ((valueU32 ushr 16) and 0xFF).toByte()
            out[4] = ((valueU32 ushr 24) and 0xFF).toByte()
            out[5] = xor8(out, 0, 5).toByte()
            return out
        }

        fun norSetBrightness(brightness: Int, deviceMode: Int = MODE_CCT): List<ByteArray> = listOf(
            norPackFrame(NOR_CMD_BRIGHTNESS, brightness.coerceIn(0, 100).toLong()),
            norPackFrame(NOR_CMD_MODE, (deviceMode - 1).coerceAtLeast(0).toLong())
        )

        fun norSetCct(cctKelvin: Int): List<ByteArray> = listOf(
            norPackFrame(NOR_CMD_SUB_SELECT, 1L),
            norPackFrame(NOR_CMD_SUB_VALUE, cctKelvin.coerceIn(2500, 9900).toLong())
        )

        fun norSetHue(hue: Int): List<ByteArray> = listOf(
            norPackFrame(NOR_CMD_SUB_SELECT, 1L),
            norPackFrame(NOR_CMD_SUB_VALUE, hue.coerceIn(0, 360).toLong())
        )

        fun norSetSaturation(sat: Int): List<ByteArray> = listOf(
            norPackFrame(NOR_CMD_SUB_SELECT, 2L),
            norPackFrame(NOR_CMD_SUB_VALUE, sat.coerceIn(0, 100).toLong())
        )
    }

    // =========================================================================
    // 7. 爱图仕 / Amaran Sidus Link Telink BLE SIG Mesh (Pano 60c 等全系)
    // =========================================================================

    object AmaranMesh {
        val UUID_PROXY_SERVICE: UUID = GodoxMesh.UUID_PROXY_SERVICE
        val UUID_PROXY_DATA_IN: UUID = GodoxMesh.UUID_PROXY_DATA_IN
        val UUID_PROXY_DATA_OUT: UUID = GodoxMesh.UUID_PROXY_DATA_OUT

        const val TELINK_OPCODE = 0x26
        const val LOCAL_SRC = 0x0001
        const val GROUP_ALL = 0xC000
        const val DEFAULT_TTL = 10

        const val CMD_STATUS_REQ = 0x0E
        const val CMD_HSI = 0x81
        const val CMD_CCT = 0x82
        const val CMD_ONOFF = 0x8C
        const val CMD_BRIGHTNESS = 0x8F

        val DEMO_NET_KEY = hexToBytes("7dd7364cd842ad18c17c2b820c84c3d6")
        val DEMO_APP_KEY = hexToBytes("63964771734fbd76e3b40519d1d94a48")

        private val NAME_HINTS = listOf(
            "pano", "amaran", "aputure", "slck", "sidus",
            "halo 60", "halo 100", "t2c", "t4c", "ace 25",
            "cob 60", "150c", "300c", "200x", "100x"
        )

        fun isAmaranName(name: String): Boolean {
            val low = name.trim().lowercase()
            return low.isNotEmpty() && NAME_HINTS.any { low.contains(it) }
        }

        fun checksum(p: ByteArray): Int {
            var s = 0
            for (i in 1 until 10) s += (p[i].toInt() and 0xFF)
            return s and 0xFF
        }

        private fun finalize10(p: ByteArray): ByteArray {
            p[0] = checksum(p).toByte()
            return p
        }

        fun cmdStatusRequest(): ByteArray = finalize10(ByteArray(10).apply { this[9] = CMD_STATUS_REQ.toByte() })

        fun cmdPower(on: Boolean): ByteArray = finalize10(ByteArray(10).apply {
            this[8] = if (on) 0x01 else 0x00
            this[9] = CMD_ONOFF.toByte()
        })

        fun cmdBrightness(pct: Double): ByteArray {
            val v = (pct * 10.0).roundToInt().coerceIn(0, 1000)
            return finalize10(ByteArray(10).apply {
                this[7] = ((v and 0x03) shl 6).toByte()
                this[8] = ((v ushr 2) and 0xFF).toByte()
                this[9] = CMD_BRIGHTNESS.toByte()
            })
        }

        fun cmdCct(pct: Double, kelvin: Int, gm: Int = 0): ByteArray {
            val v = (pct * 10.0).roundToInt().coerceIn(0, 1000)
            val tcct = ((kelvin + 5) / 10).coerceIn(80, 2000)
            val g = (gm + 10).coerceIn(0, 20)
            var low = (v.toLong() and 0x03L) shl 62
            var high = (CMD_CCT shl 8) or ((v ushr 2) and 0xFF)
            if (tcct < 1001) {
                low = low or ((tcct.toLong() and 0x3FFL) shl 52)
                high = high or ((tcct ushr 12) and 0xFF)
            } else {
                low = low or (((tcct + 0x18).toLong() and 0x3FFL) shl 52)
                low = low or (1L shl 42)
            }
            low = low or ((g.toLong() and 0x7FL) shl 45)
            val p = ByteArray(10)
            for (i in 0 until 8) p[i] = ((low ushr (i * 8)) and 0xFFL).toByte()
            p[8] = (high and 0xFF).toByte()
            p[9] = ((high ushr 8) and 0xFF).toByte()
            return finalize10(p)
        }

        fun cmdHsi(pct: Double, hueDeg: Int, satPct: Int): ByteArray {
            val v = (pct * 10.0).roundToInt().coerceIn(0, 1000)
            val h = hueDeg.coerceIn(0, 360) and 0x1FF
            val s = satPct.coerceIn(0, 100) and 0x7F
            return finalize10(ByteArray(10).apply {
                this[5] = ((s and 0x03) shl 6).toByte()
                this[6] = (((h and 0x07) shl 5) or ((s ushr 2) and 0x1F)).toByte()
                this[7] = (((h ushr 3) and 0x3F) or ((v and 0x03) shl 6)).toByte()
                this[8] = ((v ushr 2) and 0xFF).toByte()
                this[9] = CMD_HSI.toByte()
            })
        }

        fun wrapAccessPayload(telink10b: ByteArray): ByteArray {
            require(telink10b.size == 10) { "Amaran Telink payload must be 10 bytes" }
            return byteArrayOf(TELINK_OPCODE.toByte()) + telink10b
        }

        fun packProxyPdu(
            telink10b: ByteArray,
            netKey: ByteArray,
            appKey: ByteArray,
            ivIndex: Int,
            seq: Int,
            src: Int = LOCAL_SRC,
            dst: Int = GROUP_ALL,
            ttl: Int = DEFAULT_TTL
        ): ByteArray = GodoxMesh.meshPackProxyPdus(
            accessPayload = wrapAccessPayload(telink10b),
            netKey = netKey,
            appKey = appKey,
            ivIndex = ivIndex,
            seq = seq,
            src = src,
            dst = dst,
            ttl = ttl
        ).first()

        /** Telink 专用 4-byte MIC Proxy Configuration PDU (Set Filter Whitelist / Add Addresses) */
        fun packProxyConfigPdu(
            opcode: Int,
            params: ByteArray,
            netKey: ByteArray,
            ivIndex: Int,
            seq: Int,
            src: Int = LOCAL_SRC
        ): ByteArray {
            val k2 = GodoxMesh.meshK2(netKey)
            val nonce = ByteArray(13)
            nonce[0] = 0x03
            nonce[1] = 0x00
            nonce[2] = ((seq ushr 16) and 0xFF).toByte()
            nonce[3] = ((seq ushr 8) and 0xFF).toByte()
            nonce[4] = (seq and 0xFF).toByte()
            nonce[5] = ((src ushr 8) and 0xFF).toByte()
            nonce[6] = (src and 0xFF).toByte()
            nonce[9] = ((ivIndex ushr 24) and 0xFF).toByte()
            nonce[10] = ((ivIndex ushr 16) and 0xFF).toByte()
            nonce[11] = ((ivIndex ushr 8) and 0xFF).toByte()
            nonce[12] = (ivIndex and 0xFF).toByte()
            val plain = byteArrayOf(0x00, 0x00, (opcode and 0x7F).toByte()) + params
            val enc = GodoxMesh.aesCcmEncrypt(k2.encryptionKey, nonce, plain, 4)
            val raw = ByteArray(7 + enc.size)
            raw[0] = (((ivIndex and 1) shl 7) or k2.nid).toByte()
            raw[1] = 0x80.toByte()
            raw[2] = ((seq ushr 16) and 0xFF).toByte()
            raw[3] = ((seq ushr 8) and 0xFF).toByte()
            raw[4] = (seq and 0xFF).toByte()
            raw[5] = ((src ushr 8) and 0xFF).toByte()
            raw[6] = (src and 0xFF).toByte()
            System.arraycopy(enc, 0, raw, 7, enc.size)
            return byteArrayOf(0x02) + GodoxMesh.meshObfuscate(raw, k2.privacyKey, ivIndex)
        }

        fun buildProxyHandshakePdus(netKey: ByteArray, ivIndex: Int, seqStart: Int, src: Int = LOCAL_SRC): List<ByteArray> = listOf(
            packProxyConfigPdu(0x00, byteArrayOf(0x00), netKey, ivIndex, seqStart, src),
            packProxyConfigPdu(0x01, byteArrayOf(((src ushr 8) and 0xFF).toByte(), (src and 0xFF).toByte()), netKey, ivIndex, seqStart + 1, src)
        )

        fun parseIvIndexFromProxy(data: ByteArray): Int? {
            if (data.size < 23) return null
            if ((data[0].toInt() and 0x3F) != 0x01) return null
            if ((data[1].toInt() and 0xFF) != 0x01) return null
            return ((data[11].toInt() and 0xFF) shl 24) or
                ((data[12].toInt() and 0xFF) shl 16) or
                ((data[13].toInt() and 0xFF) shl 8) or
                (data[14].toInt() and 0xFF)
        }
    }

    // =========================================================================
    // 8. 影器 INKEE Gold Crow 金乌系列无连接 BLE 广播 (AD 0xFF, Company ID 0x004E)
    // =========================================================================
    object InkeeGc {
        const val COMPANY_ID = 0x004E
        const val DEV_TYPE_MFR = 0x05
        const val PAIR_GROUP = 0xFE
        const val CCT_MIN = 2700
        const val CCT_MAX = 6500

        const val CMD_PAIR = 0x10
        const val CMD_UNPAIR = 0x11
        const val CMD_LIGHT_ON = 0x41
        const val CMD_LIGHT_OFF = 0x42
        const val CMD_BRIGHTNESS = 0x43
        const val CMD_CCT = 0x46
        const val CMD_HSI = 0x4A
        const val CMD_FX_LOW = 0xA0
        const val CMD_FX_HIGH = 0xB0
        const val CMD_TURBO = 0xA1

        val DEFAULT_UUID = byteArrayOf(0x12, 0x34, 0x56)
        val PAIR_UUID = byteArrayOf(0xFF.toByte(), 0xFF.toByte(), 0xFF.toByte())

        fun buildManufacturerData(
            cmd: Int,
            data5: ByteArray,
            seq: Int = 0,
            uuid3: ByteArray = DEFAULT_UUID,
            groupId: Int = 1
        ): ByteArray {
            require(data5.size == 5 && uuid3.size == 3)
            return byteArrayOf(
                0x7F, 0x6D, 0x3F, 0x65,
                (seq and 0xFF).toByte(),
                DEV_TYPE_MFR.toByte(),
                uuid3[0], uuid3[1], uuid3[2],
                (groupId and 0xFF).toByte(),
                (cmd and 0xFF).toByte(),
                data5[0], data5[1], data5[2], data5[3], data5[4]
            )
        }

        fun encodePair(myUuid3: ByteArray = DEFAULT_UUID, groupId: Int = 1, seq: Int = 0): ByteArray =
            buildManufacturerData(CMD_PAIR, byteArrayOf(myUuid3[0], myUuid3[1], myUuid3[2], (groupId and 0xFF).toByte(), 0x00), seq, PAIR_UUID, PAIR_GROUP)

        fun encodePower(on: Boolean, uuid3: ByteArray = DEFAULT_UUID, groupId: Int = 1, seq: Int = 0): ByteArray =
            buildManufacturerData(if (on) CMD_LIGHT_ON else CMD_LIGHT_OFF, byteArrayOf(0x00, 0x01, 0x01, 0x00, 0x00), seq, uuid3, groupId)

        fun encodeBrightness(pct: Int, uuid3: ByteArray = DEFAULT_UUID, groupId: Int = 1, seq: Int = 0): ByteArray =
            buildManufacturerData(CMD_BRIGHTNESS, byteArrayOf(0x00, 0x01, 0x00, pct.coerceIn(0, 150).toByte(), 0x00), seq, uuid3, groupId)

        fun encodeCct(kelvin: Int, uuid3: ByteArray = DEFAULT_UUID, groupId: Int = 1, seq: Int = 0): ByteArray {
            val step = ((kelvin.coerceIn(CCT_MIN, CCT_MAX) - CCT_MIN) / 38).coerceIn(0, 100)
            return buildManufacturerData(CMD_CCT, byteArrayOf(0x00, 0x01, step.toByte(), 0x00, 0x00), seq, uuid3, groupId)
        }

        fun encodeHsi(hue: Int, sat: Int, intensity: Int, uuid3: ByteArray = DEFAULT_UUID, groupId: Int = 1, seq: Int = 0): ByteArray {
            val h = hue.coerceIn(0, 360)
            return buildManufacturerData(CMD_HSI, byteArrayOf(((h ushr 8) and 0xFF).toByte(), 0x01, (h and 0xFF).toByte(), sat.coerceIn(0, 100).toByte(), intensity.coerceIn(0, 100).toByte()), seq, uuid3, groupId)
        }
    }
}
