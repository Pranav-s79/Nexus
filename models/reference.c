#include "reference.h"

static int64_t integer(uint32_t x, bool sign) {
    return sign && x >= 0x80000000u ? (int64_t)x - INT64_C(4294967296) : x;
}

bool fits(uint32_t x, unsigned bits, bool sign) {
    if (!bits || bits > 32) return false;
    int64_t limit = INT64_C(1) << (bits - sign);
    int64_t v = integer(x, sign);
    return v >= (sign ? -limit : 0) && v < limit;
}

uint32_t product(uint32_t a, uint32_t b, bool sign) {
    return sign ? (uint32_t)(integer(a, true) * integer(b, true)) : a * b;
}

bool alu(uint32_t a, uint32_t b, unsigned op, uint32_t *out) {
    unsigned shift = b & 31;
    switch (op) {
    case 0: *out = a + b; break;
    case 1: *out = a - b; break;
    case 2: *out = a & b; break;
    case 3: *out = a | b; break;
    case 4: *out = a ^ b; break;
    case 5: *out = integer(a, true) < integer(b, true); break;
    case 6: *out = a < b; break;
    case 7: *out = a << shift; break;
    case 8: *out = a >> shift; break;
    case 9: *out = a >> 31 ? ~(~a >> shift) : a >> shift; break;
    default: *out = 0; return false;
    }
    return true;
}
