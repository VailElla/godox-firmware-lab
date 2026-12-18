package io.github.shengmojiaogexing.openflashtrigger

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class FlashStudioTest {

    private fun makeValidArmBin(size: Int): ByteArray {
        val buf = ByteArray(size) { (it and 0xFF).toByte() }
        val bb = ByteBuffer.wrap(buf).order(ByteOrder.LITTLE_ENDIAN)
        bb.putInt(0, 0x20010000)
        bb.putInt(4, 0x08003001)
        return buf
    }

    @Test
    fun testKey16ValidationAndAr128DerivationMatchesPythonGoldenVectors() {
        // Forbidden & public sync rejected
        assertNotNull(FirmwarePatcher.validateKey16(0x0000))
        assertNotNull(FirmwarePatcher.validateKey16(0xFFFF))
        assertNotNull(FirmwarePatcher.validateKey16(0xAAAA))
        assertNotNull(FirmwarePatcher.validateKey16(50024)) // ID=0 public sync
        assertNull(FirmwarePatcher.validateKey16(0x25FB))
        assertNull(FirmwarePatcher.validateKey16(0xD798))

        // Exact golden vectors from Python keypatch/antireplay.py:
        // derive_master_key_128(0x1357, secret="0102030405060708090A0B0C0D0E0F10")
        val k128 = FirmwarePatcher.deriveMasterKey128Bytes(0x1357, "0102030405060708090A0B0C0D0E0F10")
        assertEquals("4b763bb240b66824091ef208843df0d3", k128.toHexLower())

        // derive_master_key_128(0xD798, secret="0102030405060708090A0B0C0D0E0F10")
        val k128b = FirmwarePatcher.deriveMasterKey128Bytes(0xD798, "0102030405060708090A0B0C0D0E0F10")
        assertEquals("1606a66b740d11e26fa8218c0d7c282a", k128b.toHexLower())

        // derive_freq_offset_steps golden check:
        // step * 504 == +1512 (0x05E8) => step == +3 for (0x1357, 0102..10)
        assertEquals(3, FirmwarePatcher.deriveFreqOffsetSteps(0x1357, "0102030405060708090A0B0C0D0E0F10"))
        // step * 504 == -2520 (0xFFFFF628) => step == -5 for (0xD798, 0102..10)
        assertEquals(-5, FirmwarePatcher.deriveFreqOffsetSteps(0xD798, "0102030405060708090A0B0C0D0E0F10"))

        // 文件哈希派生 AR 密钥：与 Python/Studio 同一规则，SHA-256(b"123456") 前 16 字节
        val derived = FirmwarePatcher.deriveArSecretFromFileBytes("123456".toByteArray(Charsets.UTF_8))
        assertEquals("8D969EEF6ECAD3C29A3A629280E686CF", derived)
        assertEquals("128-bit 独立加密", FirmwarePatcher.arSecurityLabel(derived).substringBefore(" ·"))
        // 换行/字节变化必须改变结果，不做换行规范化
        val derivedNl = FirmwarePatcher.deriveArSecretFromFileBytes("123456\n".toByteArray(Charsets.UTF_8))
        assertEquals(32, derivedNl.length)
        assertNotNull(derivedNl)
        assertFalse(derivedNl == derived)
        // 空文件拒绝
        try {
            FirmwarePatcher.deriveArSecretFromFileBytes(ByteArray(0))
            fail("空文件应被拒绝")
        } catch (e: IllegalArgumentException) {
            assertTrue(e.message.orEmpty().contains("空"))
        }
    }

    @Test
    fun testBlueprintApplyWithAllSlotTypesAndG3V2Repack() {
        val stockPayload = makeValidArmBin(2048)
        val stockRaw = FirmwareProbe.packG3V2Container(stockPayload, "AD100pro_V1.2.bin")
        val stockSha = FirmwareProbe.sha256Hex(stockRaw)

        val freqTable = (-6..6).filter { it != 0 }.associateWith { step ->
            ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(step * 504).array()
        }
        val bp = FirmwarePatcher.DeviceBlueprint(
            id = "ad100_test",
            model = "AD100Pro Test",
            role = "flash",
            protocol = "G3",
            wrap = "g3_v2",
            ext = ".bin",
            stockSha256 = stockSha,
            stockSize = stockRaw.size,
            outPayloadLen = 2048,
            outPattern = "AD100pro_V1.2_key{key:04X}.bin",
            containerName = "AD100pro_V1.2.bin",
            chunks = listOf(0x20 to byteArrayOf(0xDE.toByte(), 0xAD.toByte(), 0xBE.toByte(), 0xEF.toByte())),
            keySlots = listOf(
                FirmwarePatcher.KeySlot("u16le", 0x40),
                FirmwarePatcher.KeySlot("u16le_xor80", 0x44),
                FirmwarePatcher.KeySlot("ascii4", 0x48),
                FirmwarePatcher.KeySlot("movw", 0x50, rd = 0)
            ),
            arKeyOffsets = listOf(0x60),
            freqSlots = listOf(FirmwarePatcher.FreqSlot(0x80, freqTable))
        )

        val gen = FirmwarePatcher.applyBlueprint(stockRaw, bp, 0x25FB, "B80ACE449A2A5E42D406B46A41927B22")
        assertTrue(gen.info.valid)
        assertTrue(gen.info.g3IsV2Container)
        assertEquals("AD100pro_V1.2.bin", gen.info.g3ContainerName)
        assertTrue(gen.filename.startsWith("AD100pro_V1.2_key25FB_s"))

        val out = gen.info.payload
        // Static chunk
        assertArrayEquals(byteArrayOf(0xDE.toByte(), 0xAD.toByte(), 0xBE.toByte(), 0xEF.toByte()), out.copyOfRange(0x20, 0x24))
        // u16le 0x25FB -> FB 25
        assertArrayEquals(byteArrayOf(0xFB.toByte(), 0x25), out.copyOfRange(0x40, 0x42))
        // u16le_xor80 (0x25FB ^ 0x80 = 0x257B -> 7B 25)
        assertArrayEquals(byteArrayOf(0x7B, 0x25), out.copyOfRange(0x44, 0x46))
        // ascii4 "25FB"
        assertEquals("25FB", String(out, 0x48, 4, Charsets.US_ASCII))
        // 16B AR key
        val expK128 = FirmwarePatcher.deriveMasterKey128Bytes(0x25FB, "B80ACE449A2A5E42D406B46A41927B22")
        assertArrayEquals(expK128, out.copyOfRange(0x60, 0x70))
        // freq delta
        val expStep = FirmwarePatcher.deriveFreqOffsetSteps(0x25FB, "B80ACE449A2A5E42D406B46A41927B22")
        assertArrayEquals(freqTable[expStep], out.copyOfRange(0x80, 0x84))
    }

    @Test
    fun testG3DeviceIdStrictMatchingAndMockFlashers() {
        assertTrue(FirmwareProbe.g3DeviceIdMatchesText("X3ProS", "X3pro_S_v1.11_app.bin"))
        assertTrue(FirmwareProbe.g3DeviceIdMatchesText("iT30ProS", "iT30ProSiT30SV480S_V1.07.bin"))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesText("XR", "XRS_V1.04.bin"))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesText("X3Pro", "X3pro_S_v1.11_app.bin"))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesText("AD200", "AD200ProII_V1.05.bin"))

        // G2 Bootloader protection
        val sectors = G2Flasher.parseMemoryLayout("@Internal Flash  /0x08000000/04*016Ka,01*064Kg,07*128Kg")
        try {
            G2Flasher.validateRangeAgainstSectors(sectors, 0x08000000L, 4096)
            fail("应拦截只读 Bootloader 分区擦除")
        } catch (e: G2ProtocolError) {
            assertTrue(e.message!!.contains("Bootloader"))
        }

        // G3 V2.0 mock flash
        val payload = makeValidArmBin(2500)
        val container = FirmwareProbe.packG3V2Container(payload, "iT30ProS_V1.08.bin")
        val fw = FirmwareProbe.inspect(container, "iT30ProS_V1.08.bin")
        val rxQueue = ArrayDeque<ByteArray>()
        var expectPkts = 0
        var writtenBlocks = 0
        val mockHid = object : FlashHidTransport {
            override fun writeReport(report65: ByteArray) {
                if (expectPkts > 0) {
                    expectPkts--
                    if (expectPkts == 0) {
                        writtenBlocks++
                        rxQueue.addLast(G3Flasher.buildFrame(0x09))
                    }
                    return
                }
                val parsed = G3Flasher.parseResponse(report65) ?: return
                when (parsed.first) {
                    G3Flasher.CMD_PROBE -> rxQueue.addLast(G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, "iT30ProS".toByteArray()))
                    G3Flasher.CMD_PREPARE -> rxQueue.addLast(G3Flasher.buildFrame(0x01))
                    G3Flasher.CMD_START -> rxQueue.addLast(G3Flasher.buildFrame(0x03))
                    G3Flasher.CMD_BLOCK_V2 -> expectPkts = 16
                }
            }
            override fun readReport(timeoutMs: Int): ByteArray = if (rxQueue.isEmpty()) ByteArray(0) else rxQueue.removeFirst()
            override fun close() {}
        }
        G3Flasher(mockHid).flash(fw, expectedV2 = true, expectedDeviceId = "iT30ProS")
        assertEquals(3, writtenBlocks)

        // ZIP extraction
        val zBuf = ByteArrayOutputStream()
        ZipOutputStream(zBuf).use { zos ->
            zos.putNextEntry(ZipEntry("iT30ProS_V1.08.bin"))
            zos.write(container)
            zos.closeEntry()
        }
        val zFw = FirmwareProbe.inspect(zBuf.toByteArray(), "bundle.zip")
        assertTrue(zFw.valid && zFw.fromZip)

        // INKEE Gold Crow 0x004E BLE Adv exact byte vectors
        val inkOn = BleLightProtocols.InkeeGc.encodePower(true, seq = 1)
        assertEquals("7f6d3f65010512345601410001010000", inkOn.toHexLower())
        val inkCct = BleLightProtocols.InkeeGc.encodeCct(5600, seq = 2)
        assertEquals(76, inkCct[13].toInt() and 0xFF)
        val inkHsi = BleLightProtocols.InkeeGc.encodeHsi(300, 85, 90, seq = 3)
        assertEquals("01012c555a", inkHsi.copyOfRange(11, 16).toHexLower())
    }
}
