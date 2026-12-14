package io.github.shengmojiaogexing.openflasher

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class FlasherProtocolsTest {

    private fun makeValidArmBin(size: Int): ByteArray {
        val buf = ByteArray(size) { (it and 0xFF).toByte() }
        val bb = ByteBuffer.wrap(buf).order(ByteOrder.LITTLE_ENDIAN)
        bb.putInt(0, 0x20010000) // valid SRAM SP
        bb.putInt(4, 0x08003001) // valid Thumb Reset_Handler
        return buf
    }

    private fun makeSampleDfu(addr: Long, payload: ByteArray): ByteArray {
        val targetElem = ByteBuffer.allocate(8 + payload.size).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(addr.toInt())
            .putInt(payload.size)
            .put(payload)
            .array()

        val targetHdr = ByteBuffer.allocate(274).order(ByteOrder.LITTLE_ENDIAN)
            .put("Target".toByteArray(Charsets.US_ASCII))
            .put(0.toByte()) // alt 0
            .putInt(1)       // named
            .put("ST...".toByteArray(Charsets.US_ASCII))
            .apply { position(11 + 255) }
            .putInt(targetElem.size)
            .putInt(1)
            .array()

        val imageSize = 11 + targetHdr.size + targetElem.size
        val prefix = ByteBuffer.allocate(11).order(ByteOrder.LITTLE_ENDIAN)
            .put("DfuSe".toByteArray(Charsets.US_ASCII))
            .put(1.toByte())
            .putInt(imageSize)
            .put(1.toByte())
            .array()

        val bodyNoCrc = ByteBuffer.allocate(imageSize + 12).order(ByteOrder.LITTLE_ENDIAN)
            .put(prefix)
            .put(targetHdr)
            .put(targetElem)
            .putShort(0x0000)
            .putShort(0xDF11.toShort())
            .putShort(0x0483)
            .putShort(0x011A)
            .put("UFD".toByteArray(Charsets.US_ASCII))
            .put(16.toByte())
            .array()

        val crc = FirmwareProbe.calcDfuCrc32(bodyNoCrc)
        return ByteBuffer.allocate(bodyNoCrc.size + 4).order(ByteOrder.LITTLE_ENDIAN)
            .put(bodyNoCrc)
            .putInt(crc.toInt())
            .array()
    }

    private fun makeSampleFri(model: String, archFlag: Int, payload: ByteArray): ByteArray {
        val ihex = StringBuilder()
        var off = 0
        while (off < payload.size) {
            val n = minOf(16, payload.size - off)
            var csum = n + ((off ushr 8) and 0xFF) + (off and 0xFF) + 0x00
            ihex.append(String.format(":%02X%04X00", n, off))
            for (i in 0 until n) {
                val b = payload[off + i].toInt() and 0xFF
                csum += b
                ihex.append(String.format("%02X", b))
            }
            ihex.append(String.format("%02X\r\n", (-csum) and 0xFF))
            off += n
        }
        ihex.append(":00000001FF\r\n")
        val ihexBytes = ihex.toString().toByteArray(Charsets.US_ASCII)
        val md5 = FirmwareProbe.md5Bytes(ihexBytes)
        val plain = ByteArray(32 + ihexBytes.size) { 0xFF.toByte() }
        val mBytes = model.toByteArray(Charsets.US_ASCII)
        System.arraycopy(mBytes, 0, plain, 0, mBytes.size)
        plain[mBytes.size] = 0
        plain[15] = archFlag.toByte()
        System.arraycopy(md5, 0, plain, 16, 16)
        System.arraycopy(ihexBytes, 0, plain, 32, ihexBytes.size)
        return FirmwareProbe.encodeFriBytes(plain)
    }

    @Test
    fun testFirmwareProbeAllFourFormatsAndZip() {
        // 1. G3 V2.0 container + ZIP
        val armBin = makeValidArmBin(2500)
        val g3Container = FirmwareProbe.packG3V2Container(armBin, "iT30ProS_V1.08.bin")
        val fwV2 = FirmwareProbe.inspect(g3Container, "iT30ProS_V1.08_key1234.bin")
        assertTrue(fwV2.valid)
        assertEquals("G3", fwV2.protocol)
        assertEquals("G3_CONTAINER", fwV2.formatId)
        assertTrue(fwV2.g3IsV2Container)
        assertEquals("iT30ProS_V1.08.bin", fwV2.g3ContainerName)
        assertArrayEquals(armBin, fwV2.payload)

        // Wrap in ZIP
        val zosBuf = ByteArrayOutputStream()
        ZipOutputStream(zosBuf).use { zos ->
            zos.putNextEntry(ZipEntry("iT30ProS_V1.08.bin"))
            zos.write(g3Container)
            zos.closeEntry()
        }
        val fwZip = FirmwareProbe.inspect(zosBuf.toByteArray(), "bundle.zip")
        assertTrue(fwZip.valid)
        assertTrue(fwZip.fromZip)
        assertEquals("G3_CONTAINER", fwZip.formatId)

        // Corrupted MD5 rejected
        val badContainer = g3Container.copyOf()
        badContainer[100] = (badContainer[100].toInt() xor 0xFF).toByte()
        assertFalse(FirmwareProbe.inspect(badContainer, "bad.bin").valid)

        // 2. G2 DFU
        val dfuBytes = makeSampleDfu(0x08004000L, armBin)
        val fwG2 = FirmwareProbe.inspect(dfuBytes, "AD200_V2.6.dfu")
        assertTrue(fwG2.valid)
        assertEquals("G2", fwG2.protocol)
        assertEquals(0x08004000L, fwG2.baseAddr)
        assertEquals(armBin.size, fwG2.payloadSize)

        // 3. G1 FRI
        val friPayload = ByteArray(512) { (it * 7).toByte() }
        val friBytes = makeSampleFri("AD600", 1, friPayload)
        val fwG1 = FirmwareProbe.inspect(friBytes, "AD600_V2.6.fri")
        assertTrue(fwG1.valid)
        assertEquals("G1", fwG1.protocol)
        assertEquals("AD600", fwG1.modelHint)
        assertEquals(0x2FEA, fwG1.expectedPid)
        assertArrayEquals(friPayload, fwG1.payload)
    }

    @Test
    fun testStrictG3DeviceIdBlocksSubstringCollisions() {
        assertTrue(FirmwareProbe.g3DeviceIdMatchesText("X3ProS", "X3pro_S_v1.11_app.bin"))
        assertTrue(FirmwareProbe.g3DeviceIdMatchesText("iT30ProS", "iT30ProSiT30SV480S_V1.07.bin"))
        assertTrue(FirmwareProbe.g3DeviceIdMatchesText("iT32", "iT32_V1.18_王者荣耀.bin"))

        assertFalse(FirmwareProbe.g3DeviceIdMatchesText("XR", "XRS_V1.04.bin"))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesText("X3Pro", "X3pro_S_v1.11_app.bin"))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesText("AD200", "AD200ProII_V1.05.bin"))
        assertFalse(FirmwareProbe.g3DeviceIdMatchesText("V480S", "iT30ProSiT30SV480S_V1.07.bin"))
    }

    @Test
    fun testG3FlasherV2AndLegacyAndDowngradeBlocked() {
        val payload = makeValidArmBin(2500) // 3 blocks
        val container = FirmwareProbe.packG3V2Container(payload, "iT30ProS_V1.08.bin")
        val fw = FirmwareProbe.inspect(container, "iT30ProS_V1.08.bin")

        // Fake G3 V2.0 HID device
        val rxQueue = ArrayDeque<ByteArray>()
        val writtenBlocks = mutableListOf<ByteArray>()
        var curBlock = ByteArrayOutputStream()
        var expectDataPackets = 0

        val mockHid = object : HidTransport {
            override fun writeReport(report65: ByteArray) {
                if (expectDataPackets > 0) {
                    curBlock.write(report65, 1, 64)
                    expectDataPackets--
                    if (expectDataPackets == 0) {
                        writtenBlocks.add(curBlock.toByteArray())
                        curBlock = ByteArrayOutputStream()
                        rxQueue.addLast(G3Flasher.buildFrame(0x09))
                    }
                    return
                }
                val parsed = G3Flasher.parseResponse(report65) ?: return
                when (parsed.first) {
                    G3Flasher.CMD_PROBE -> {
                        val idPayload = "iT30ProS".toByteArray(Charsets.UTF_8)
                        rxQueue.addLast(G3Flasher.buildFrame(G3Flasher.RESP_PROBE_V2, idPayload))
                    }
                    G3Flasher.CMD_PREPARE -> rxQueue.addLast(G3Flasher.buildFrame(0x01))
                    G3Flasher.CMD_START -> rxQueue.addLast(G3Flasher.buildFrame(0x03))
                    G3Flasher.CMD_BLOCK_V2 -> expectDataPackets = 16
                }
            }

            override fun readReport(timeoutMs: Int): ByteArray =
                if (rxQueue.isEmpty()) ByteArray(0) else rxQueue.removeFirst()

            override fun close() {}
        }

        G3Flasher(mockHid).flash(fw, expectedV2 = true, expectedDeviceId = "iT30ProS")
        assertEquals(3, writtenBlocks.size)
        val flat = ByteArray(3 * 1024)
        writtenBlocks.forEachIndexed { idx, blk -> System.arraycopy(blk, 0, flat, idx * 1024, 1024) }
        assertArrayEquals(payload, flat.copyOf(payload.size))

        // Verify downgrade blocked if device stops answering A0 when expectedV2=true
        val deadHid = object : HidTransport {
            override fun writeReport(report65: ByteArray) {}
            override fun readReport(timeoutMs: Int): ByteArray = ByteArray(0)
            override fun close() {}
        }
        try {
            G3Flasher(deadHid).flash(fw, expectedV2 = true, expectedDeviceId = "iT30ProS")
            fail("应拒绝 V2.0 降级为 Legacy")
        } catch (e: G3ProtocolError) {
            assertTrue(e.message!!.contains("拒绝降级"))
        }
    }

    @Test
    fun testG2MemoryLayoutAndBootloaderProtectionAndFlashVerify() {
        val sectors = G2Flasher.parseMemoryLayout("@Internal Flash  /0x08000000/04*016Ka,01*064Kg,07*128Kg")
        assertEquals(12, sectors.size)
        assertFalse(sectors[0].erasable)
        assertTrue(sectors[4].erasable && sectors[4].writable)

        // Touching read-only bootloader (0x08000000) MUST throw
        try {
            G2Flasher.validateRangeAgainstSectors(sectors, 0x08000000L, 4096)
            fail("应阻止擦除只读 Bootloader")
        } catch (e: G2ProtocolError) {
            assertTrue(e.message!!.contains("Bootloader"))
        }

        // Valid app region (0x08010000) succeeds
        val selected = G2Flasher.validateRangeAgainstSectors(sectors, 0x08010000L, 4096)
        assertEquals(listOf(0x08010000L), selected)

        // Full mock G2 flash + verify roundtrip
        val appPayload = makeValidArmBin(3000)
        val dfuBytes = makeSampleDfu(0x08010000L, appPayload)
        val fw = FirmwareProbe.inspect(dfuBytes, "AD200_V2.6.dfu")

        val flashMem = HashMap<Long, Byte>()
        var curAddr = 0x08010000L
        var state = G2Flasher.STATE_DFU_IDLE

        val mockDfu = object : DfuControlTransport {
            override fun controlOut(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, data: ByteArray, timeoutMs: Int): Int {
                when (bRequest) {
                    G2Flasher.DFU_ABORT, G2Flasher.DFU_CLRSTATUS -> state = G2Flasher.STATE_DFU_IDLE
                    G2Flasher.DFU_DNLOAD -> {
                        if (wValue == 0 && data.size == 5) {
                            val cmd = data[0].toInt() and 0xFF
                            val addr = ByteBuffer.wrap(data, 1, 4).order(ByteOrder.LITTLE_ENDIAN).int.toLong() and 0xFFFFFFFFL
                            if (cmd == G2Flasher.DFUSE_CMD_SET_ADDRESS) curAddr = addr
                            state = G2Flasher.STATE_DFU_DNLOAD_IDLE
                        } else if (wValue >= 2) {
                            val blk = wValue - 2
                            val base = curAddr + blk * 2048L
                            for (i in data.indices) flashMem[base + i] = data[i]
                            state = G2Flasher.STATE_DFU_DNLOAD_IDLE
                        }
                    }
                }
                return data.size
            }

            override fun controlIn(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, length: Int, timeoutMs: Int): ByteArray {
                return when (bRequest) {
                    G2Flasher.DFU_GETSTATUS -> byteArrayOf(0, 1, 0, 0, state.toByte(), 0)
                    G2Flasher.DFU_UPLOAD -> {
                        val blk = wValue - 2
                        val base = curAddr + blk * 2048L
                        ByteArray(length) { i -> flashMem[base + i] ?: 0xFF.toByte() }
                    }
                    else -> ByteArray(0)
                }
            }

            override fun getStringDescriptor(index: Int): String =
                if (index == 4) "@Internal Flash  /0x08000000/04*016Ka,01*064Kg,07*128Kg" else ""

            override fun getDfuTransferSize(): Int = 2048
            override fun getDfuInterfaceStringIndex(altSetting: Int): Int = 4
            override fun close() {}
        }

        G2Flasher(mockDfu).flash(fw, verify = true)
        for (i in appPayload.indices) {
            assertEquals(appPayload[i], flashMem[0x08010000L + i])
        }
    }

    @Test
    fun testG1XmegaPacketAndFlashVerify() {
        val pkt = G1Flasher.buildXmegaFlashPacket(0x0010, ByteArray(32) { 0x5A })
        assertEquals(0x40 + 0x10 + 32 + 16, pkt.size)
        assertEquals(0x01.toByte(), pkt[0])
        assertEquals(0x00.toByte(), pkt[1])
        assertEquals(0x00.toByte(), pkt[2])
        assertEquals(0x10.toByte(), pkt[3])
        assertEquals(0x00.toByte(), pkt[4])
        assertEquals(0x2F.toByte(), pkt[5])

        val payload = ByteArray(1500) { (it * 3).toByte() }
        val friBytes = makeSampleFri("AD600", 1, payload)
        val fw = FirmwareProbe.inspect(friBytes, "AD600_V2.6.fri")

        val flashMem = HashMap<Int, Byte>()
        var page = 0
        var readStart = 0
        var readLen = 0
        val mockDfu = object : DfuControlTransport {
            override fun controlOut(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, data: ByteArray, timeoutMs: Int): Int {
                if (bRequest == G1Flasher.DFU_DNLOAD && data.isNotEmpty()) {
                    when (data[0].toInt() and 0xFF) {
                        0x06 -> if (data.size >= 5 && data[2] == 0x01.toByte()) {
                            page = ((data[3].toInt() and 0xFF) shl 8) or (data[4].toInt() and 0xFF)
                        }
                        0x01 -> {
                            val start16 = ((data[2].toInt() and 0xFF) shl 8) or (data[3].toInt() and 0xFF)
                            val end16 = ((data[4].toInt() and 0xFF) shl 8) or (data[5].toInt() and 0xFF)
                            val hdrLen = 0x40 + (start16 and 0x3F)
                            val len = end16 - start16 + 1
                            for (i in 0 until len) {
                                flashMem[(page shl 16) + start16 + i] = data[hdrLen + i]
                            }
                        }
                        0x03 -> {
                            readStart = ((data[2].toInt() and 0xFF) shl 8) or (data[3].toInt() and 0xFF)
                            val end16 = ((data[4].toInt() and 0xFF) shl 8) or (data[5].toInt() and 0xFF)
                            readLen = end16 - readStart + 1
                        }
                    }
                }
                return data.size
            }

            override fun controlIn(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, length: Int, timeoutMs: Int): ByteArray =
                when (bRequest) {
                    G1Flasher.DFU_GETSTATUS -> byteArrayOf(0, 1, 0, 0, G1Flasher.STATE_DFU_IDLE.toByte(), 0)
                    G1Flasher.DFU_UPLOAD -> ByteArray(minOf(length, readLen)) { i ->
                        flashMem[(page shl 16) + readStart + i] ?: 0xFF.toByte()
                    }
                    else -> ByteArray(0)
                }

            override fun getStringDescriptor(index: Int): String = ""
            override fun getDfuTransferSize(): Int = 1024
            override fun getDfuInterfaceStringIndex(altSetting: Int): Int? = null
            override fun close() {}
        }

        G1Flasher(mockDfu).flash(fw, verify = true)
        for (i in payload.indices) {
            assertEquals(payload[i], flashMem[i])
        }
        assertNotNull(fw.md5)
    }
}
