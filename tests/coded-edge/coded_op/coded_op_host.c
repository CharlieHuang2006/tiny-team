/* Host driver for edge/core/coded_op.c: one request line in, one reply out.
 * Compiled by test_coded_op.py with the system cc; it links the same file the
 * firmware compiles, so the tests prove the shipped code, not a twin. */
#include <stdio.h>
#include <string.h>

#include "coded_op.h"

int main(void)
{
    char line[512];
    char out[256];
    co_req_t req;

    if (fgets(line, sizeof(line), stdin) == NULL) {
        return 2;
    }
    size_t n = strlen(line);

    while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r')) {
        line[--n] = '\0';
    }

    memset(&req, 0, sizeof(req));
    (void)co_parse(line, &req);
    int len = co_run(&req, out, sizeof(out));

    if (len <= 0) {
        return 3;
    }
    fwrite(out, 1, (size_t)len, stdout);
    fputc('\n', stdout);
    return 0;
}
