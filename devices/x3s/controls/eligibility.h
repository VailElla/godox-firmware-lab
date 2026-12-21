#pragma once
/* Only the N image uses a three-address standard limit. Its optional
 * linear encoder has an established shared-A route for D/E. The native
 * three-group condition is still authoritative when asserted. */
static inline unsigned ttl_addresses(unsigned standard) {
    if (standard != 3) return standard;
    return *(const volatile unsigned *)0x080ed000u == 0x30015442u &&
           *(const volatile unsigned char *)0x20000defu == 1 &&
           *(const volatile unsigned char *)0x200000abu != 1 ? 5 : 3;
}
