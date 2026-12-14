/**
 * @file brand_ble_encoders.c
 * @brief 三品牌蓝牙常亮灯原生协议编码器 + 纯 C99 FIPS-197 AES-128/CMAC/CCM/SIG Mesh 实现
 */

#include "brand_ble_encoders.h"

#include <string.h>

/* ========================================================================= */
/* 内部字节序辅助                                                             */
/* ========================================================================= */

static inline void put_u16_le(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xFFU);
    p[1] = (uint8_t)((v >> 8) & 0xFFU);
}

static inline void put_u16_be(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)((v >> 8) & 0xFFU);
    p[1] = (uint8_t)(v & 0xFFU);
}

static inline void put_u24_be(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)((v >> 16) & 0xFFU);
    p[1] = (uint8_t)((v >> 8) & 0xFFU);
    p[2] = (uint8_t)(v & 0xFFU);
}

static inline void put_u32_be(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)((v >> 24) & 0xFFU);
    p[1] = (uint8_t)((v >> 16) & 0xFFU);
    p[2] = (uint8_t)((v >> 8) & 0xFFU);
    p[3] = (uint8_t)(v & 0xFFU);
}

static inline void put_u32_le(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFU);
    p[1] = (uint8_t)((v >> 8) & 0xFFU);
    p[2] = (uint8_t)((v >> 16) & 0xFFU);
    p[3] = (uint8_t)((v >> 24) & 0xFFU);
}

static inline void put_f32_le(uint8_t *p, float f) {
    uint32_t bits = 0;
    memcpy(&bits, &f, sizeof(bits));
    put_u32_le(p, bits);
}

/* ========================================================================= */
/* 纯 C99 FIPS-197 AES-128 / RFC-4493 CMAC / RFC-3610 CCM                    */
/* ========================================================================= */

static const uint8_t k_aes_sbox[256] = {
    0x63,0x7C,0x77,0x7B,0xF2,0x6B,0x6F,0xC5,0x30,0x01,0x67,0x2B,0xFE,0xD7,0xAB,0x76,
    0xCA,0x82,0xC9,0x7D,0xFA,0x59,0x47,0xF0,0xAD,0xD4,0xA2,0xAF,0x9C,0xA4,0x72,0xC0,
    0xB7,0xFD,0x93,0x26,0x36,0x3F,0xF7,0xCC,0x34,0xA5,0xE5,0xF1,0x71,0xD8,0x31,0x15,
    0x04,0xC7,0x23,0xC3,0x18,0x96,0x05,0x9A,0x07,0x12,0x80,0xE2,0xEB,0x27,0xB2,0x75,
    0x09,0x83,0x2C,0x1A,0x1B,0x6E,0x5A,0xA0,0x52,0x3B,0xD6,0xB3,0x29,0xE3,0x2F,0x84,
    0x53,0xD1,0x00,0xED,0x20,0xFC,0xB1,0x5B,0x6A,0xCB,0xBE,0x39,0x4A,0x4C,0x58,0xCF,
    0xD0,0xEF,0xAA,0xFB,0x43,0x4D,0x33,0x85,0x45,0xF9,0x02,0x7F,0x50,0x3C,0x9F,0xA8,
    0x51,0xA3,0x40,0x8F,0x92,0x9D,0x38,0xF5,0xBC,0xB6,0xDA,0x21,0x10,0xFF,0xF3,0xD2,
    0xCD,0x0C,0x13,0xEC,0x5F,0x97,0x44,0x17,0xC4,0xA7,0x7E,0x3D,0x64,0x5D,0x19,0x73,
    0x60,0x81,0x4F,0xDC,0x22,0x2A,0x90,0x88,0x46,0xEE,0xB8,0x14,0xDE,0x5E,0x0B,0xDB,
    0xE0,0x32,0x3A,0x0A,0x49,0x06,0x24,0x5C,0xC2,0xD3,0xAC,0x62,0x91,0x95,0xE4,0x79,
    0xE7,0xC8,0x37,0x6D,0x8D,0xD5,0x4E,0xA9,0x6C,0x56,0xF4,0xEA,0x65,0x7A,0xAE,0x08,
    0xBA,0x78,0x25,0x2E,0x1C,0xA6,0xB4,0xC6,0xE8,0xDD,0x74,0x1F,0x4B,0xBD,0x8B,0x8A,
    0x70,0x3E,0xB5,0x66,0x48,0x03,0xF6,0x0E,0x61,0x35,0x57,0xB9,0x86,0xC1,0x1D,0x9E,
    0xE1,0xF8,0x98,0x11,0x69,0xD9,0x8E,0x94,0x9B,0x1E,0x87,0xE9,0xCE,0x55,0x28,0xDF,
    0x8C,0xA1,0x89,0x0D,0xBF,0xE6,0x42,0x68,0x41,0x99,0x2D,0x0F,0xB0,0x54,0xBB,0x16
};

static const uint8_t k_aes_rcon[10] = {
    0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36
};

static inline uint8_t aes_xtime(uint8_t a) {
    return (a & 0x80U) ? (uint8_t)((a << 1) ^ 0x1BU) : (uint8_t)(a << 1);
}

static void aes128_ecb_encrypt(const uint8_t key[16], const uint8_t in[16], uint8_t out[16]) {
    uint8_t rk[176];
    memcpy(rk, key, 16);
    for (int i = 4; i < 44; ++i) {
        uint8_t t[4];
        memcpy(t, &rk[(i - 1) * 4], 4);
        if ((i % 4) == 0) {
            uint8_t tmp = t[0];
            t[0] = k_aes_sbox[t[1]] ^ k_aes_rcon[i / 4 - 1];
            t[1] = k_aes_sbox[t[2]];
            t[2] = k_aes_sbox[t[3]];
            t[3] = k_aes_sbox[tmp];
        }
        for (int j = 0; j < 4; ++j) {
            rk[i * 4 + j] = rk[(i - 4) * 4 + j] ^ t[j];
        }
    }

    uint8_t s[16];
    for (int i = 0; i < 16; ++i) {
        s[i] = in[i] ^ rk[i];
    }

    for (int rnd = 1; rnd <= 10; ++rnd) {
        uint8_t t[16] = {
            k_aes_sbox[s[0]],  k_aes_sbox[s[5]],  k_aes_sbox[s[10]], k_aes_sbox[s[15]],
            k_aes_sbox[s[4]],  k_aes_sbox[s[9]],  k_aes_sbox[s[14]], k_aes_sbox[s[3]],
            k_aes_sbox[s[8]],  k_aes_sbox[s[13]], k_aes_sbox[s[2]],  k_aes_sbox[s[7]],
            k_aes_sbox[s[12]], k_aes_sbox[s[1]],  k_aes_sbox[s[6]],  k_aes_sbox[s[11]]
        };
        if (rnd < 10) {
            uint8_t m[16];
            for (int c = 0; c < 4; ++c) {
                int i = c * 4;
                uint8_t a0 = t[i], a1 = t[i + 1], a2 = t[i + 2], a3 = t[i + 3];
                uint8_t u = a0 ^ a1 ^ a2 ^ a3;
                m[i]     = a0 ^ u ^ aes_xtime(a0 ^ a1);
                m[i + 1] = a1 ^ u ^ aes_xtime(a1 ^ a2);
                m[i + 2] = a2 ^ u ^ aes_xtime(a2 ^ a3);
                m[i + 3] = a3 ^ u ^ aes_xtime(a3 ^ a0);
            }
            memcpy(t, m, 16);
        }
        for (int i = 0; i < 16; ++i) {
            s[i] = t[i] ^ rk[rnd * 16 + i];
        }
    }
    memcpy(out, s, 16);
}

static void xor16(uint8_t out[16], const uint8_t a[16], const uint8_t b[16]) {
    for (int i = 0; i < 16; ++i) {
        out[i] = a[i] ^ b[i];
    }
}

static void lshift1_128(uint8_t out[16], const uint8_t in[16]) {
    uint8_t carry = 0;
    for (int i = 15; i >= 0; --i) {
        uint8_t next_carry = (in[i] & 0x80U) ? 1U : 0U;
        out[i] = (uint8_t)((in[i] << 1) | carry);
        carry = next_carry;
    }
}

static void aes_cmac(const uint8_t key[16], const uint8_t *data, size_t len, uint8_t mac[16]) {
    uint8_t zero[16] = {0};
    uint8_t L[16], k1[16], k2[16];
    aes128_ecb_encrypt(key, zero, L);
    lshift1_128(k1, L);
    if (L[0] & 0x80U) {
        k1[15] ^= 0x87U;
    }
    lshift1_128(k2, k1);
    if (k1[0] & 0x80U) {
        k2[15] ^= 0x87U;
    }

    size_t n = (len + 15U) / 16U;
    bool complete = false;
    if (n == 0U) {
        n = 1U;
        complete = false;
    } else {
        complete = ((len % 16U) == 0U);
    }

    uint8_t m_last[16];
    size_t last_off = (n - 1U) * 16U;
    if (complete) {
        xor16(m_last, &data[last_off], k1);
    } else {
        uint8_t padded[16] = {0};
        size_t rem = len - last_off;
        if (rem > 0U && data) {
            memcpy(padded, &data[last_off], rem);
        }
        padded[rem] = 0x80U;
        xor16(m_last, padded, k2);
    }

    uint8_t x[16] = {0};
    uint8_t y[16];
    for (size_t i = 0; i + 1U < n; ++i) {
        xor16(y, x, &data[i * 16U]);
        aes128_ecb_encrypt(key, y, x);
    }
    xor16(y, x, m_last);
    aes128_ecb_encrypt(key, y, mac);
}

static void aes_ccm_encrypt_mesh(
    const uint8_t key[16],
    const uint8_t nonce[13],
    const uint8_t *pt,
    size_t pt_len,
    uint8_t mic_len,
    uint8_t *ct_and_mic
) {
    /* CBC-MAC (AAD=empty, L=2) */
    uint8_t b0[16];
    b0[0] = (uint8_t)((((mic_len - 2U) / 2U) << 3) | 1U);
    memcpy(&b0[1], nonce, 13);
    put_u16_be(&b0[14], (uint16_t)pt_len);

    uint8_t x[16];
    aes128_ecb_encrypt(key, b0, x);

    for (size_t off = 0; off < pt_len; off += 16U) {
        uint8_t blk[16] = {0};
        size_t chunk = (pt_len - off < 16U) ? (pt_len - off) : 16U;
        memcpy(blk, &pt[off], chunk);
        uint8_t y[16];
        xor16(y, x, blk);
        aes128_ecb_encrypt(key, y, x);
    }

    /* CTR encryption */
    uint8_t a0[16];
    a0[0] = 0x01U;
    memcpy(&a0[1], nonce, 13);
    a0[14] = 0x00U;
    a0[15] = 0x00U;
    uint8_t s0[16];
    aes128_ecb_encrypt(key, a0, s0);

    uint16_t ctr = 1U;
    for (size_t off = 0; off < pt_len; off += 16U) {
        uint8_t ai[16];
        ai[0] = 0x01U;
        memcpy(&ai[1], nonce, 13);
        put_u16_be(&ai[14], ctr++);
        uint8_t si[16];
        aes128_ecb_encrypt(key, ai, si);
        size_t chunk = (pt_len - off < 16U) ? (pt_len - off) : 16U;
        for (size_t j = 0; j < chunk; ++j) {
            ct_and_mic[off + j] = pt[off + j] ^ si[j];
        }
    }
    for (uint8_t j = 0; j < mic_len; ++j) {
        ct_and_mic[pt_len + j] = x[j] ^ s0[j];
    }
}

static void mesh_s1(const uint8_t *m, size_t mlen, uint8_t out[16]) {
    uint8_t zero[16] = {0};
    aes_cmac(zero, m, mlen, out);
}

X3P_API void godox_mesh_ctx_init(
    godox_mesh_ctx_t *ctx,
    const uint8_t net_key[16],
    const uint8_t app_key[16],
    uint32_t iv_index,
    uint16_t src_addr,
    uint16_t dst_addr,
    uint8_t ttl
) {
    if (!ctx || !net_key || !app_key) {
        return;
    }
    memcpy(ctx->net_key, net_key, 16);
    memcpy(ctx->app_key, app_key, 16);
    ctx->iv_index = iv_index;
    ctx->src_addr = src_addr;
    ctx->dst_addr = dst_addr;
    ctx->ttl = ttl & 0x7FU;

    /* k2(NetKey, P=0x00) -> NID, EncKey, PrivKey */
    uint8_t salt2[16], t[16], t1[16], buf[18];
    mesh_s1((const uint8_t *)"smk2", 4, salt2);
    aes_cmac(salt2, net_key, 16, t);

    buf[0] = 0x00U;
    buf[1] = 0x01U;
    aes_cmac(t, buf, 2, t1);
    ctx->nid = t1[15] & 0x7FU;

    memcpy(buf, t1, 16);
    buf[16] = 0x00U;
    buf[17] = 0x02U;
    aes_cmac(t, buf, 18, ctx->enc_key);

    memcpy(buf, ctx->enc_key, 16);
    buf[16] = 0x00U;
    buf[17] = 0x03U;
    aes_cmac(t, buf, 18, ctx->priv_key);

    /* k4(AppKey) -> AID */
    uint8_t salt4[16], t4[16], k4out[16];
    const uint8_t id6[4] = {'i', 'd', '6', 0x01U};
    mesh_s1((const uint8_t *)"smk4", 4, salt4);
    aes_cmac(salt4, app_key, 16, t4);
    aes_cmac(t4, id6, 4, k4out);
    ctx->aid = k4out[15] & 0x3FU;
}

/* ========================================================================= */
/* 1. 神牛 V2 / V3 帧与 Mesh PDU 编码                                        */
/* ========================================================================= */

static size_t godox_build_v2(
    uint8_t sub_cmd,
    uint8_t end_byte,
    const uint8_t *data,
    size_t data_len,
    uint8_t *out,
    size_t cap
) {
    if (!out || cap < 8U || data_len > 5U) {
        return 0;
    }
    out[0] = sub_cmd;
    for (size_t i = 0; i < 5U; ++i) {
        out[1U + i] = (i < data_len && data) ? data[i] : 0xFFU;
    }
    out[6] = end_byte;
    out[7] = x3p_crc8_maxim(out, 7U);
    return 8U;
}

static size_t godox_build_v3(
    uint8_t sub_cmd,
    const uint8_t *body,
    size_t body_len,
    uint8_t *out,
    size_t cap
) {
    size_t total = body_len + 3U;
    if (!out || cap < total || total > 255U || (body_len > 0U && !body)) {
        return 0;
    }
    out[0] = sub_cmd;
    out[1] = (uint8_t)total;
    if (body_len > 0U) {
        memcpy(&out[2], body, body_len);
    }
    out[total - 1U] = x3p_crc8_maxim(out, total - 1U);
    return total;
}

X3P_API size_t godox_encode_power(bool on, uint8_t *out, size_t cap) {
    /* 极性反转：0x00=开灯, 0x01=关灯 */
    uint8_t d = on ? 0x00U : 0x01U;
    return godox_build_v2(0xFEU, 0xFFU, &d, 1U, out, cap);
}

X3P_API size_t godox_encode_cct(
    uint8_t pct,
    uint8_t tenths,
    uint16_t kelvin,
    int8_t gm,
    bool supports_gm,
    uint8_t curve,
    uint8_t *out,
    size_t cap
) {
    if (pct > 100U || tenths > 9U || kelvin < 100U || kelvin > 25500U || gm < -100 || gm > 100) {
        return 0;
    }
    uint8_t d[5];
    d[0] = pct;
    d[1] = (uint8_t)(kelvin / 100U);
    d[2] = (uint8_t)((int)gm + 50);
    d[3] = (curve <= 3U) ? curve : 0xFFU;
    d[4] = supports_gm ? (uint8_t)gm : 0x00U;
    return godox_build_v2(0xF0U, tenths, d, 5U, out, cap);
}

X3P_API size_t godox_encode_hsi(
    uint8_t pct,
    uint8_t tenths,
    uint16_t hue,
    uint8_t sat,
    uint8_t mode,
    uint8_t *out,
    size_t cap
) {
    if (pct > 100U || tenths > 9U || hue > 360U || sat > 100U) {
        return 0;
    }
    uint8_t d[5];
    d[0] = pct;
    d[1] = (uint8_t)(hue & 0xFFU);       /* Hue 小端 LE */
    d[2] = (uint8_t)((hue >> 8) & 0xFFU);
    d[3] = sat;
    d[4] = mode;
    return godox_build_v2(0xF1U, tenths, d, 5U, out, cap);
}

X3P_API size_t godox_encode_fx_v2(
    uint8_t pct,
    uint8_t symbol,
    uint8_t speed,
    uint8_t *out,
    size_t cap
) {
    if (pct > 100U) {
        return 0;
    }
    uint8_t d[3] = {pct, symbol, speed};
    return godox_build_v2(0xF3U, 0xFFU, d, 3U, out, cap);
}

X3P_API size_t godox_encode_fx_v3_flash(
    uint8_t pct,
    uint8_t tenths,
    uint8_t speed,
    uint8_t trigger,
    uint8_t mode,
    uint8_t option,
    uint16_t option_value,
    uint8_t gm_wire,
    uint8_t *out,
    size_t cap
) {
    if (pct > 100U || tenths > 9U) {
        return 0;
    }
    uint8_t body[10];
    body[0] = pct;
    body[1] = tenths;
    body[2] = 0x00U; /* selector 0 = Flash */
    body[3] = speed;
    body[4] = trigger;
    body[5] = mode;
    body[6] = option;
    if (option == 1U) {
        put_u16_be(&body[7], option_value);
    } else {
        body[7] = (uint8_t)(option_value & 0xFFU);
        body[8] = 0xFFU;
    }
    body[9] = gm_wire;
    return godox_build_v3(0xF7U, body, sizeof(body), out, cap);
}

X3P_API size_t godox_encode_smoothness(uint8_t mode, uint8_t *out, size_t cap) {
    uint8_t body[5] = {0x03U, 0x04U, 0x01U, 0x01U, mode};
    return godox_build_v3(0xFCU, body, sizeof(body), out, cap);
}

static size_t pack_single_net_pdu(
    const godox_mesh_ctx_t *ctx,
    const uint8_t *lower,
    size_t lower_len,
    uint32_t seq,
    uint8_t out_net[29]
) {
    /* Network Nonce: 00 | CTL|TTL | SEQ(3B BE) | SRC(2B BE) | 00 00 | IVIndex(4B BE) */
    uint8_t ctl_ttl = ctx->ttl & 0x7FU;
    uint8_t nonce[13];
    nonce[0] = 0x00U;
    nonce[1] = ctl_ttl;
    put_u24_be(&nonce[2], seq);
    put_u16_be(&nonce[5], ctx->src_addr);
    nonce[7] = 0x00U;
    nonce[8] = 0x00U;
    put_u32_be(&nonce[9], ctx->iv_index);

    uint8_t plain_net[18];
    if (lower_len > 16U) {
        return 0;
    }
    put_u16_be(&plain_net[0], ctx->dst_addr);
    memcpy(&plain_net[2], lower, lower_len);

    out_net[0] = (uint8_t)(((ctx->iv_index & 1U) << 7) | (ctx->nid & 0x7FU));
    out_net[1] = ctl_ttl;
    put_u24_be(&out_net[2], seq);
    put_u16_be(&out_net[5], ctx->src_addr);

    aes_ccm_encrypt_mesh(ctx->enc_key, nonce, plain_net, 2U + lower_len, 4U, &out_net[7]);
    size_t net_len = 7U + 2U + lower_len + 4U;

    /* Header Obfuscation: PECB = AES-ECB(PrivKey, 00*5 || IVIndex || EncData[0..6]) */
    uint8_t priv_in[16] = {0};
    put_u32_be(&priv_in[5], ctx->iv_index);
    memcpy(&priv_in[9], &out_net[7], 7);
    uint8_t pecb[16];
    aes128_ecb_encrypt(ctx->priv_key, priv_in, pecb);
    for (int i = 0; i < 6; ++i) {
        out_net[1 + i] ^= pecb[i];
    }
    return net_len;
}

X3P_API size_t godox_mesh_pack_proxy_pdus(
    const godox_mesh_ctx_t *ctx,
    const uint8_t *app_frame,
    size_t app_len,
    uint32_t seq,
    uint8_t out_pdus[][30],
    uint8_t out_lens[],
    size_t max_pdus
) {
    if (!ctx || !app_frame || app_len == 0U || app_len > 40U || !out_pdus || !out_lens || max_pdus == 0U) {
        return 0;
    }

    uint8_t access[48];
    access[0] = GODOX_OPCODE_REQ_B0;
    access[1] = GODOX_OPCODE_REQ_B1;
    access[2] = GODOX_OPCODE_REQ_B2;
    memcpy(&access[3], app_frame, app_len);
    size_t access_len = app_len + 3U;

    /* Upper Transport AES-CCM (Application Nonce Type = 0x01) */
    uint8_t app_nonce[13];
    app_nonce[0] = 0x01U;
    app_nonce[1] = 0x00U;
    put_u24_be(&app_nonce[2], seq);
    put_u16_be(&app_nonce[5], ctx->src_addr);
    put_u16_be(&app_nonce[7], ctx->dst_addr);
    put_u32_be(&app_nonce[9], ctx->iv_index);

    uint8_t upper[52];
    aes_ccm_encrypt_mesh(ctx->app_key, app_nonce, access, access_len, 4U, upper);
    size_t upper_len = access_len + 4U;
    uint8_t akf_aid = (uint8_t)(0x40U | (ctx->aid & 0x3FU));

    if (access_len <= 11U) {
        /* 单包非分片 Lower Transport PDU */
        uint8_t lower[16];
        lower[0] = akf_aid;
        memcpy(&lower[1], upper, upper_len);
        out_pdus[0][0] = 0x00U; /* Proxy SAR=Complete, Type=Network PDU */
        size_t nlen = pack_single_net_pdu(ctx, lower, 1U + upper_len, seq, &out_pdus[0][1]);
        if (nlen == 0U) {
            return 0;
        }
        out_lens[0] = (uint8_t)(1U + nlen);
        return 1U;
    }

    /* 标准 SIG Mesh Segmented Access PDU (12 字节/片) */
    size_t count = (upper_len + 11U) / 12U;
    if (count > max_pdus || count > 32U) {
        return 0;
    }
    uint16_t seq_zero = (uint16_t)(seq & 0x1FFFU);
    uint8_t seg_n = (uint8_t)(count - 1U);

    for (size_t seg_o = 0; seg_o < count; ++seg_o) {
        size_t off = seg_o * 12U;
        size_t chunk = (upper_len - off < 12U) ? (upper_len - off) : 12U;
        uint8_t lower[16];
        lower[0] = (uint8_t)(0x80U | (akf_aid & 0x7FU));
        lower[1] = (uint8_t)((seq_zero >> 6) & 0x7FU);
        lower[2] = (uint8_t)(((seq_zero & 0x3FU) << 2) | ((seg_o >> 3) & 0x03U));
        lower[3] = (uint8_t)(((seg_o & 0x07U) << 5) | (seg_n & 0x1FU));
        memcpy(&lower[4], &upper[off], chunk);

        out_pdus[seg_o][0] = 0x00U;
        size_t nlen = pack_single_net_pdu(ctx, lower, 4U + chunk, seq + (uint32_t)seg_o, &out_pdus[seg_o][1]);
        if (nlen == 0U) {
            return 0;
        }
        out_lens[seg_o] = (uint8_t)(1U + nlen);
    }
    return count;
}

X3P_API size_t godox_mesh_proxy_to_adv_bearer(
    const uint8_t *proxy_pdu,
    size_t proxy_len,
    uint8_t *out_adv,
    size_t out_cap
) {
    if (!proxy_pdu || !out_adv || proxy_len < 2U || proxy_pdu[0] != 0x00U) {
        return 0;
    }
    size_t net_len = proxy_len - 1U;
    size_t total = net_len + 2U;
    if (total > 31U || out_cap < total) {
        return 0;
    }
    out_adv[0] = (uint8_t)(net_len + 1U);
    out_adv[1] = 0x2AU; /* AD Type 0x2A = Mesh Message */
    memcpy(&out_adv[2], &proxy_pdu[1], net_len);
    return total;
}

/* ========================================================================= */
/* 2. 智云 Zhiyun ZYBL 编码器实现                                             */
/* ========================================================================= */

X3P_API size_t zybl_encode_frame(
    uint16_t cmd,
    uint16_t seq,
    const uint8_t *payload,
    size_t payload_len,
    uint8_t *out,
    size_t cap
) {
    size_t body_len = 6U + payload_len;
    size_t total = body_len + 6U;
    if (!out || cap < total || (payload_len > 0U && !payload) || body_len > 1024U) {
        return 0;
    }
    out[0] = 0x24U; /* '$' */
    out[1] = 0x3CU; /* '<' */
    put_u16_le(&out[2], (uint16_t)body_len);
    put_u16_le(&out[4], 0x0100U); /* MsgType: Request (00 01 on wire) */
    put_u16_le(&out[6], seq);
    put_u16_le(&out[8], cmd);
    if (payload_len > 0U) {
        memcpy(&out[10], payload, payload_len);
    }
    uint16_t crc = x3p_crc16_xmodem(&out[4], body_len);
    put_u16_le(&out[4U + body_len], crc);
    return total;
}

X3P_API size_t zybl_encode_brightness(
    float brightness,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
) {
    if (brightness < 0.0f || brightness > 100.0f) {
        return 0;
    }
    uint8_t p[7];
    put_u16_le(&p[0], target);
    p[2] = op_write;
    put_f32_le(&p[3], brightness);
    return zybl_encode_frame(ZYBL_CMD_BRIGHTNESS, seq, p, sizeof(p), out, cap);
}

X3P_API size_t zybl_encode_cct(
    uint16_t kelvin,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
) {
    if (kelvin < 2500U || kelvin > 10000U) {
        return 0;
    }
    uint8_t p[5];
    put_u16_le(&p[0], target);
    p[2] = op_write;
    put_u16_le(&p[3], kelvin);
    return zybl_encode_frame(ZYBL_CMD_CCT, seq, p, sizeof(p), out, cap);
}

X3P_API size_t zybl_encode_hue(
    float hue,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
) {
    if (hue < 0.0f || hue > 360.0f) {
        return 0;
    }
    uint8_t p[7];
    put_u16_le(&p[0], target);
    p[2] = op_write;
    put_f32_le(&p[3], hue);
    return zybl_encode_frame(ZYBL_CMD_HUE, seq, p, sizeof(p), out, cap);
}

X3P_API size_t zybl_encode_saturation(
    float sat,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
) {
    if (sat < 0.0f || sat > 100.0f) {
        return 0;
    }
    uint8_t p[7];
    put_u16_le(&p[0], target);
    p[2] = op_write;
    put_f32_le(&p[3], sat);
    return zybl_encode_frame(ZYBL_CMD_SATURATION, seq, p, sizeof(p), out, cap);
}

X3P_API size_t zybl_encode_hsi(
    float hue,
    float sat,
    uint16_t intensity,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
) {
    if (hue < 0.0f || hue > 360.0f || sat < 0.0f || sat > 100.0f || intensity > 100U) {
        return 0;
    }
    uint8_t p[13];
    put_u16_le(&p[0], target);
    p[2] = op_write;
    put_f32_le(&p[3], hue);
    put_f32_le(&p[7], sat);
    put_u16_le(&p[11], intensity);
    return zybl_encode_frame(ZYBL_CMD_HSI, seq, p, sizeof(p), out, cap);
}

X3P_API size_t zybl_encode_sleep_power(
    uint8_t value,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
) {
    uint8_t p[4];
    put_u16_le(&p[0], target);
    p[2] = op_write;
    p[3] = value;
    return zybl_encode_frame(ZYBL_CMD_SLEEP_POWER, seq, p, sizeof(p), out, cap);
}

/* ========================================================================= */
/* 3. 斯丹德 Sidande SIS & Nor_Photo 编码器实现                               */
/* ========================================================================= */

X3P_API size_t sis_encode_frame(
    uint8_t cmd_type,
    const uint8_t *payload,
    uint16_t payload_len,
    uint8_t target_addr,
    uint8_t *out,
    size_t cap
) {
    size_t total = (size_t)payload_len + 8U;
    if (!out || cap < total || (payload_len > 0U && !payload)) {
        return 0;
    }
    out[0] = 0x55U;
    out[1] = 0xAAU;
    out[2] = target_addr;
    out[3] = cmd_type;
    put_u16_be(&out[4], payload_len);
    if (payload_len > 0U) {
        memcpy(&out[6], payload, payload_len);
    }
    /* CRC-16/MODBUS 严格不含帧头 55 AA，以小端序附于帧尾 */
    uint16_t crc = x3p_crc16_modbus(&out[2], (size_t)payload_len + 4U);
    put_u16_le(&out[6U + payload_len], crc);
    return total;
}

X3P_API size_t sis_encode_cct(
    uint8_t brightness,
    uint16_t kelvin,
    uint8_t color_scale,
    bool is_lcp,
    uint8_t *out,
    size_t cap
) {
    if (color_scale > 100U) {
        return 0;
    }
    uint8_t p[13] = {0};
    p[0] = 0x01U; /* MODE_CCT */
    p[1] = brightness;
    put_u16_be(&p[2], kelvin);
    p[4] = color_scale;
    return sis_encode_frame(SIS_CMD_LIGHT_CTRL, p, is_lcp ? 13U : 5U, SIS_DEFAULT_TARGET_ADDR, out, cap);
}

X3P_API size_t sis_encode_hsi(
    uint8_t brightness,
    uint16_t hue,
    uint8_t saturation,
    bool is_lcp,
    uint8_t *out,
    size_t cap
) {
    if (hue > 360U || saturation > 100U) {
        return 0;
    }
    uint8_t p[13] = {0};
    p[0] = 0x02U; /* MODE_HSI */
    p[1] = brightness;
    put_u16_be(&p[2], hue); /* 修复官方 JS hue=256 边界 Bug: 256 -> 0x01 0x00 */
    p[4] = saturation;
    return sis_encode_frame(SIS_CMD_LIGHT_CTRL, p, is_lcp ? 13U : 5U, SIS_DEFAULT_TARGET_ADDR, out, cap);
}

X3P_API size_t sis_encode_fx(
    uint8_t brightness,
    uint8_t group_num,
    uint8_t item_num,
    bool is_lcp,
    uint8_t *out,
    size_t cap
) {
    if (group_num < 1U || group_num > 9U || item_num < 1U || item_num > 4U) {
        return 0;
    }
    uint8_t p[13] = {0};
    p[0] = 0x03U; /* MODE_FX */
    p[1] = brightness;
    p[2] = group_num;
    p[3] = item_num;
    p[4] = 0x00U;
    return sis_encode_frame(SIS_CMD_LIGHT_CTRL, p, is_lcp ? 13U : 5U, SIS_DEFAULT_TARGET_ADDR, out, cap);
}

X3P_API size_t sis_encode_custom_rainbow(
    uint8_t brightness,
    uint8_t speed,
    uint8_t direction,
    uint8_t strobe_freq,
    uint8_t *out,
    size_t cap
) {
    if (speed > 7U || direction > 1U || strobe_freq > 10U) {
        return 0;
    }
    uint8_t p[13] = {0};
    p[0] = 0x03U;
    p[1] = brightness;
    p[2] = 8U;
    p[3] = 4U;
    p[4] = 0U;
    p[5] = speed;
    p[6] = direction;
    p[7] = strobe_freq;
    return sis_encode_frame(SIS_CMD_LIGHT_CTRL, p, 13U, SIS_DEFAULT_TARGET_ADDR, out, cap);
}

X3P_API size_t sis_encode_custom_flow(
    uint8_t brightness,
    const uint8_t *colors,
    uint8_t color_cnt,
    uint8_t flow_mode,
    uint8_t param1,
    uint8_t param2,
    uint8_t *out,
    size_t cap
) {
    if (!colors || color_cnt < 2U || color_cnt > 4U || flow_mode > 3U) {
        return 0;
    }
    uint8_t p[13] = {0};
    p[0] = 0x03U;
    p[1] = brightness;
    p[2] = 9U;
    p[3] = 4U;
    p[4] = 0U;
    p[5] = color_cnt;
    for (uint8_t i = 0; i < color_cnt; ++i) {
        if (colors[i] > 7U) {
            return 0;
        }
        p[6U + i] = colors[i];
    }
    p[10] = flow_mode;
    p[11] = param1;
    p[12] = param2;
    return sis_encode_frame(SIS_CMD_LIGHT_CTRL, p, 13U, SIS_DEFAULT_TARGET_ADDR, out, cap);
}

X3P_API size_t nor_encode_frame(
    uint8_t cmd,
    uint32_t value_u32,
    uint8_t *out,
    size_t cap
) {
    if (!out || cap < 6U) {
        return 0;
    }
    out[0] = cmd;
    put_u32_le(&out[1], value_u32);
    out[5] = x3p_xor8(out, 5U);
    return 6U;
}

/* ========================================================================= */
/* 4. 爱图仕 / Amaran (Pano 60c 等全系) Telink BLE SIG Mesh 0x26 实现        */
/* ========================================================================= */

static size_t amaran_finalize_10b(uint8_t p[10], uint8_t *out, size_t cap) {
    if (!out || cap < 10U) {
        return 0;
    }
    uint32_t s = 0U;
    for (size_t i = 1U; i < 10U; ++i) {
        s += p[i];
    }
    p[0] = (uint8_t)(s & 0xFFU);
    memcpy(out, p, 10U);
    return 10U;
}

X3P_API size_t amaran_encode_status_req(uint8_t *out, size_t cap) {
    uint8_t p[10] = {0};
    p[9] = AMARAN_CMD_STATUS_REQ;
    return amaran_finalize_10b(p, out, cap);
}

X3P_API size_t amaran_encode_power(bool on, uint8_t *out, size_t cap) {
    uint8_t p[10] = {0};
    p[8] = on ? 0x01U : 0x00U;
    p[9] = AMARAN_CMD_ONOFF;
    return amaran_finalize_10b(p, out, cap);
}

X3P_API size_t amaran_encode_brightness(
    uint16_t intensity_0_1000,
    uint8_t *out,
    size_t cap
) {
    uint16_t v = (intensity_0_1000 > 1000U) ? 1000U : intensity_0_1000;
    uint8_t p[10] = {0};
    p[7] = (uint8_t)((v & 0x03U) << 6);
    p[8] = (uint8_t)((v >> 2) & 0xFFU);
    p[9] = AMARAN_CMD_BRIGHTNESS;
    return amaran_finalize_10b(p, out, cap);
}

X3P_API size_t amaran_encode_cct(
    uint16_t intensity_0_1000,
    uint16_t kelvin,
    int8_t gm,
    uint8_t *out,
    size_t cap
) {
    uint16_t v = (intensity_0_1000 > 1000U) ? 1000U : intensity_0_1000;
    uint16_t tcct = (uint16_t)(((uint32_t)kelvin + 5U) / 10U);
    if (tcct < 80U) {
        tcct = 80U;
    }
    if (tcct > 2000U) {
        tcct = 2000U;
    }
    int g_int = (int)gm + 10;
    if (g_int < 0) {
        g_int = 0;
    }
    if (g_int > 20) {
        g_int = 20;
    }
    uint8_t g = (uint8_t)g_int;

    uint64_t low = ((uint64_t)(v & 0x03U)) << 62;
    uint16_t high = (uint16_t)(((uint16_t)AMARAN_CMD_CCT << 8) | ((v >> 2) & 0xFFU));
    if (tcct < 1001U) {
        low |= ((uint64_t)(tcct & 0x3FFU)) << 52;
        high |= (uint16_t)((tcct >> 12) & 0xFFU);
    } else {
        low |= ((uint64_t)((tcct + 0x18U) & 0x3FFU)) << 52;
        low |= ((uint64_t)1U) << 42;
    }
    low |= ((uint64_t)(g & 0x7FU)) << 45;

    uint8_t p[10];
    for (size_t i = 0U; i < 8U; ++i) {
        p[i] = (uint8_t)((low >> (i * 8U)) & 0xFFU);
    }
    p[8] = (uint8_t)(high & 0xFFU);
    p[9] = (uint8_t)((high >> 8) & 0xFFU);
    return amaran_finalize_10b(p, out, cap);
}

X3P_API size_t amaran_encode_hsi(
    uint16_t intensity_0_1000,
    uint16_t hue,
    uint8_t sat,
    uint8_t *out,
    size_t cap
) {
    uint16_t v = (intensity_0_1000 > 1000U) ? 1000U : intensity_0_1000;
    uint16_t h = (hue > 360U) ? 360U : hue;
    uint8_t s = (sat > 100U) ? 100U : sat;

    uint8_t p[10] = {0};
    p[5] = (uint8_t)((s & 0x03U) << 6);
    p[6] = (uint8_t)(((h & 0x07U) << 5) | ((s >> 2) & 0x1FU));
    p[7] = (uint8_t)(((h >> 3) & 0x3FU) | ((v & 0x03U) << 6));
    p[8] = (uint8_t)((v >> 2) & 0xFFU);
    p[9] = AMARAN_CMD_HSI;
    return amaran_finalize_10b(p, out, cap);
}

X3P_API size_t amaran_mesh_pack_proxy_pdu(
    const godox_mesh_ctx_t *ctx,
    const uint8_t telink_10b[10],
    uint32_t seq,
    uint8_t *out_pdu,
    size_t cap
) {
    if (!ctx || !telink_10b || !out_pdu || cap < 30U) {
        return 0;
    }
    uint8_t access[11];
    access[0] = AMARAN_TELINK_OPCODE;
    memcpy(&access[1], telink_10b, 10U);

    uint8_t app_nonce[13];
    app_nonce[0] = 0x01U; /* Application Nonce */
    app_nonce[1] = 0x00U;
    put_u24_be(&app_nonce[2], seq);
    put_u16_be(&app_nonce[5], ctx->src_addr);
    put_u16_be(&app_nonce[7], ctx->dst_addr);
    put_u32_be(&app_nonce[9], ctx->iv_index);

    uint8_t upper[15];
    aes_ccm_encrypt_mesh(ctx->app_key, app_nonce, access, 11U, 4U, upper);

    uint8_t lower[16];
    lower[0] = (uint8_t)(0x40U | (ctx->aid & 0x3FU));
    memcpy(&lower[1], upper, 15U);

    out_pdu[0] = 0x00U; /* Proxy SAR=Complete, Type=Network PDU */
    size_t nlen = pack_single_net_pdu(ctx, lower, 16U, seq, &out_pdu[1]);
    return (nlen == 0U) ? 0U : (1U + nlen);
}

X3P_API size_t amaran_mesh_pack_proxy_config_pdu(
    const godox_mesh_ctx_t *ctx,
    uint8_t opcode,
    const uint8_t *params,
    size_t params_len,
    uint32_t seq,
    uint8_t *out_pdu,
    size_t cap
) {
    if (!ctx || !out_pdu || (params_len > 0U && !params) || params_len > 12U) {
        return 0;
    }
    size_t plain_len = 3U + params_len; /* DST=0x0000 (2B) + opcode (1B) + params */
    size_t enc_len = plain_len + 4U;    /* Telink 4-byte MIC */
    size_t net_len = 7U + enc_len;
    size_t total_len = 1U + net_len;
    if (cap < total_len) {
        return 0;
    }

    uint8_t nonce[13];
    nonce[0] = 0x03U; /* Proxy Nonce */
    nonce[1] = 0x00U;
    put_u24_be(&nonce[2], seq);
    put_u16_be(&nonce[5], ctx->src_addr);
    nonce[7] = 0x00U;
    nonce[8] = 0x00U;
    put_u32_be(&nonce[9], ctx->iv_index);

    uint8_t plain[16];
    plain[0] = 0x00U;
    plain[1] = 0x00U;
    plain[2] = (uint8_t)(opcode & 0x7FU);
    if (params_len > 0U) {
        memcpy(&plain[3], params, params_len);
    }

    uint8_t raw[32];
    raw[0] = (uint8_t)(((ctx->iv_index & 1U) << 7) | (ctx->nid & 0x7FU));
    raw[1] = 0x80U; /* CTL=1, TTL=0 */
    put_u24_be(&raw[2], seq);
    put_u16_be(&raw[5], ctx->src_addr);

    aes_ccm_encrypt_mesh(ctx->enc_key, nonce, plain, plain_len, 4U, &raw[7]);

    uint8_t priv_in[16] = {0};
    put_u32_be(&priv_in[5], ctx->iv_index);
    memcpy(&priv_in[9], &raw[7], 7U);
    uint8_t pecb[16];
    aes128_ecb_encrypt(ctx->priv_key, priv_in, pecb);
    for (int i = 0; i < 6; ++i) {
        raw[1 + i] ^= pecb[i];
    }

    out_pdu[0] = 0x02U; /* Proxy SAR=Complete, Type=Mesh Proxy Configuration */
    memcpy(&out_pdu[1], raw, net_len);
    return total_len;
}

/* ========================================================================= */
/* 5. 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA 无连接 BLE 广播 0x004E)      */
/* ========================================================================= */

static const uint8_t INKEE_DEFAULT_UUID3[3] = { 0x12U, 0x34U, 0x56U };
static const uint8_t INKEE_PAIR_UUID3[3]    = { 0xFFU, 0xFFU, 0xFFU };

X3P_API size_t inkee_encode_ad_pdu(
    uint8_t cmd,
    const uint8_t data5[5],
    uint8_t seq,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t *out_ad,
    size_t cap
) {
    if (!data5 || !out_ad || cap < INKEE_AD_PDU_LEN) {
        return 0;
    }
    const uint8_t *u = uuid3 ? uuid3 : INKEE_DEFAULT_UUID3;
    out_ad[0]  = 0x13U;                          /* AD Len = 19 */
    out_ad[1]  = 0xFFU;                          /* AD Type = Manufacturer Specific */
    out_ad[2]  = (uint8_t)(INKEE_COMPANY_ID & 0xFFU);
    out_ad[3]  = (uint8_t)((INKEE_COMPANY_ID >> 8) & 0xFFU);
    out_ad[4]  = 0x7FU;
    out_ad[5]  = 0x6DU;
    out_ad[6]  = 0x3FU;
    out_ad[7]  = 0x65U;
    out_ad[8]  = seq;
    out_ad[9]  = INKEE_DEV_TYPE_MFR;
    out_ad[10] = u[0];
    out_ad[11] = u[1];
    out_ad[12] = u[2];
    out_ad[13] = group_id;
    out_ad[14] = cmd;
    memcpy(&out_ad[15], data5, 5U);
    return INKEE_AD_PDU_LEN;
}

X3P_API size_t inkee_encode_pair(
    const uint8_t my_uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    const uint8_t *u = my_uuid3 ? my_uuid3 : INKEE_DEFAULT_UUID3;
    uint8_t d[5] = { u[0], u[1], u[2], group_id, 0x00U };
    return inkee_encode_ad_pdu(INKEE_CMD_PAIR, d, seq, INKEE_PAIR_UUID3, INKEE_PAIR_GROUP, out_ad, cap);
}

X3P_API size_t inkee_encode_unpair(
    const uint8_t my_uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    const uint8_t *u = my_uuid3 ? my_uuid3 : INKEE_DEFAULT_UUID3;
    uint8_t d[5] = { u[0], u[1], u[2], group_id, 0x00U };
    return inkee_encode_ad_pdu(INKEE_CMD_UNPAIR, d, seq, INKEE_PAIR_UUID3, INKEE_PAIR_GROUP, out_ad, cap);
}

X3P_API size_t inkee_encode_power(
    bool on,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    uint8_t d[5] = { 0x00U, 0x01U, 0x01U, 0x00U, 0x00U };
    return inkee_encode_ad_pdu(on ? INKEE_CMD_LIGHT_ON : INKEE_CMD_LIGHT_OFF, d, seq, uuid3, group_id, out_ad, cap);
}

X3P_API size_t inkee_encode_brightness(
    uint8_t brightness_0_150,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    uint8_t b = (brightness_0_150 > 150U) ? 150U : brightness_0_150;
    uint8_t d[5] = { 0x00U, 0x01U, 0x00U, b, 0x00U };
    return inkee_encode_ad_pdu(INKEE_CMD_BRIGHTNESS, d, seq, uuid3, group_id, out_ad, cap);
}

X3P_API size_t inkee_encode_cct(
    uint16_t kelvin,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    uint16_t k = kelvin;
    if (k < INKEE_CCT_MIN) k = INKEE_CCT_MIN;
    if (k > INKEE_CCT_MAX) k = INKEE_CCT_MAX;
    uint8_t step = (uint8_t)((k - INKEE_CCT_MIN) / 38U);
    if (step > 100U) step = 100U;
    uint8_t d[5] = { 0x00U, 0x01U, step, 0x00U, 0x00U };
    return inkee_encode_ad_pdu(INKEE_CMD_CCT, d, seq, uuid3, group_id, out_ad, cap);
}

X3P_API size_t inkee_encode_hsi(
    uint16_t hue,
    uint8_t sat,
    uint8_t intensity,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    uint16_t h = (hue > 360U) ? 360U : hue;
    uint8_t s = (sat > 100U) ? 100U : sat;
    uint8_t v = (intensity > 100U) ? 100U : intensity;
    uint8_t d[5] = { (uint8_t)((h >> 8) & 0xFFU), 0x01U, (uint8_t)(h & 0xFFU), s, v };
    return inkee_encode_ad_pdu(INKEE_CMD_HSI, d, seq, uuid3, group_id, out_ad, cap);
}

X3P_API size_t inkee_encode_fx(
    uint8_t fx_id,
    uint8_t speed,
    uint8_t brightness,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    uint8_t spd = (speed > 100U) ? 100U : speed;
    uint8_t bri = (brightness > 100U) ? 100U : brightness;
    uint8_t cmd = (fx_id <= 12U) ? INKEE_CMD_FX_LOW : INKEE_CMD_FX_HIGH;
    uint8_t d[5] = { 0x00U, 0x03U, fx_id, spd, bri };
    return inkee_encode_ad_pdu(cmd, d, seq, uuid3, group_id, out_ad, cap);
}

X3P_API size_t inkee_encode_turbo(
    bool on,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
) {
    uint8_t d[5] = { 0x00U, 0x01U, on ? 0x01U : 0x00U, 0x00U, 0x00U };
    return inkee_encode_ad_pdu(INKEE_CMD_TURBO, d, seq, uuid3, group_id, out_ad, cap);
}
