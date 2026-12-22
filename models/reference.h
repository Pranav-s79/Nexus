#ifndef NEXUS_REFERENCE_H
#define NEXUS_REFERENCE_H
#include <stdbool.h>
#include <stdint.h>

enum action { MAC, READ_ACC, CLEAR_ACC };
enum design { FIXED4 = 2, FIXED8, EXPLICIT, AUTO, PARALLEL8, METADATA, HYBRID, DIRECT8 };
typedef struct {
    uint32_t a, b, op, sign, context, tag, width, offset;
} request;
typedef struct {
    uint32_t value, error, width, offset;
} response;
typedef struct {
    uint32_t acc[32], cycles, stalled, issued;
} machine;

bool fits(uint32_t x, unsigned bits, bool sign);
bool alu(uint32_t a, uint32_t b, unsigned op, uint32_t *out);
uint32_t product(uint32_t a, uint32_t b, bool sign);
unsigned issue(machine *m, const request *q, unsigned count, response *r,
               bool credit, bool is_mac, enum design mode);
#endif
