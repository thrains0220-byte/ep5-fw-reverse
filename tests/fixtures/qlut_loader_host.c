/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host harness for firmware/core/qlut_loader.c pure parser and Q7 helpers.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "qlut_loader.h"

static int read_all(uint8_t *out, size_t cap)
{
    size_t n = fread(out, 1, cap, stdin);
    if (ferror(stdin)) return -1;
    return (int)n;
}

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    if (!strcmp(argv[1], "parse")) {
        uint8_t raw[EP5_QLUT_BYTES + 1];
        int n = read_all(raw, sizeof raw);
        if (n < 0) return 2;
        struct ep5_qlut_table table;
        memset(&table, 0, sizeof table);
        int rc = ep5_qlut_parse(raw, (uint32_t)n, &table);
        printf("rc=%d", rc);
        if (rc == 0) {
            printf(" slot=%u seq=%u", table.slot, table.sequence);
            printf(" name=");
            for (unsigned i = 0; i < EP5_QLUT_NAME_BYTES; ++i) printf("%02x", table.name[i]);
            printf(" matrix=");
            for (unsigned i = 0; i < 9; ++i) printf("%s%d", i ? "," : "", table.matrix[i]);
            printf(" tone=");
            for (unsigned i = 0; i < 256; ++i) printf("%s%u", i ? "," : "", table.tone[i]);
        }
        putchar('\n');
        return 0;
    }
    if (!strcmp(argv[1], "compose")) {
        if (argc != 20) return 2;
        int16_t base[9], table[9], composed[9], packed[9];
        for (unsigned i = 0; i < 9; ++i) base[i] = (int16_t)strtol(argv[2 + i], 0, 0);
        for (unsigned i = 0; i < 9; ++i) table[i] = (int16_t)strtol(argv[11 + i], 0, 0);
        int rc = ep5_qlut_compose_q8_q7(base, table, composed, packed);
        printf("rc=%d composed=", rc);
        for (unsigned i = 0; i < 9; ++i) printf("%s%d", i ? "," : "", composed[i]);
        printf(" packed=");
        for (unsigned i = 0; i < 9; ++i) printf("%s%d", i ? "," : "", packed[i]);
        putchar('\n');
        return 0;
    }
    return 2;
}
