#include "reference.h"

unsigned issue(machine *m, const request *q, unsigned count, response *r,
               bool credit, bool is_mac, enum design mode) {
    unsigned used = 0, contexts = 0, i = 0;
    m->cycles++;
    for (; credit && i < count && i < 4; ++i) {
        request x = q[i];
        bool sign = !is_mac || x.sign;
        bool bad = x.context >= 32 || x.op > (is_mac ? 2u : 9u);
        for (unsigned j = 0; j < i; ++j) bad |= x.tag == q[j].tag;
        unsigned bit = x.context < 32 ? 1u << x.context : 0;
        if (contexts & bit) break;
        contexts |= bit;
        r[i] = (response){0};
        if (!bad && (!is_mac || x.op == MAC)) {
            unsigned width = is_mac ? 4 : (x.op >= 5 ? 32 : 8);
            unsigned max = is_mac ? 8 : 32;
            while (width < max && (!fits(x.a,width,sign) || !fits(x.b,width,sign)))
                width += is_mac ? 4 : 8;
            unsigned w = width;
            if (mode == EXPLICIT || mode == METADATA) w = x.width;
            if (mode == FIXED4) w = 4;
            if (mode == FIXED8 || mode == PARALLEL8) w = 8;
            if (is_mac && (mode == DIRECT8 || (mode == HYBRID && i == 0))) w = 8;
            bad = w < width || w > max || w % (is_mac ? 4 : 8) ||
                  !fits(x.a,w,sign) || !fits(x.b,w,sign);
            if (!bad && is_mac && (mode == HYBRID || mode == DIRECT8)) {
                if (mode == HYBRID && i != 0 && w > 4) break;
                r[i].width = w;
                r[i].offset = i;
            } else if (!bad) {
                unsigned n = is_mac ? (w == 8 && mode != PARALLEL8 ? 4 : 1) : w/8;
                unsigned start = mode == EXPLICIT ? x.offset : 0;
                unsigned mask = (1u << n) - 1;
                if (mode != EXPLICIT) {
                    while (start <= 4-n && (used & (mask << start))) ++start;
                    if (start > 4-n) break;
                }
                bad = start > 4-n || (used & (mask << start));
                if (!bad) {
                    used |= mask << start;
                    r[i].width = w;
                    r[i].offset = start;
                }
            }
        }
        r[i].error = bad;
        if (bad) continue;
        if (is_mac) {
            if (x.op == MAC) m->acc[x.context] += product(x.a,x.b,sign);
            if (x.op == CLEAR_ACC) m->acc[x.context] = 0;
            r[i].value = m->acc[x.context];
        } else {
            alu(x.a,x.b,x.op,&r[i].value);
        }
    }
    m->issued += i;
    m->stalled += i < count;
    return i;
}
