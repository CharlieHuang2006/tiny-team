/* coded_op — the mini-team's deterministic compute, deliberately free of IDF.
 *
 * Two capabilities, chosen because their algebra is what the coding scheme
 * needs:
 *   mv  : shard of an integer matrix times a vector, mod p = 65521.  Linear,
 *         so MDS / parity shards can be combined on the host.
 *   crc : CRC32 over a byte string.  Not linear, so only repetition coding
 *         can protect it.
 *
 * Anything not in the table is refused with E_CAP_MISSING; a malformed
 * request is refused with E_BAD_ARG.  The board never guesses an answer.
 *
 * The same file is compiled by the S3 firmware and, on the Mac, by `cc` for
 * the host tests: one implementation, two readers.
 */
#pragma once

#include <stddef.h>
#include <stdint.h>

#define CO_P 65521u          /* largest prime below 2^16: fits a u16 wire cell */
#define CO_MAX_CELLS 64      /* u16 values in M, values in v                */
#define CO_MAX_BYTES 64      /* bytes of crc payload                        */

#define CO_OK              0
#define CO_E_CAP_MISSING  (-1)
#define CO_E_BAD_ARG      (-2)

typedef struct {
    /* echoed back in the reply, so the host can match answer to task */
    int      id;
    int      shard;

    int      have_op;
    char     op[8];

    /* test-only fault injection; the firmware also honours d / y */
    int      fault;        /* f: 0 none, 1 flip value, 2 flip value + checksum */
    int      drop;         /* d: 1 = answer nothing at all                     */
    int      delay_ms;     /* y: sleep this long before answering              */

    unsigned w;            /* mv: rows in this shard                           */
    unsigned n;            /* mv: vector length                                */
    unsigned m[CO_MAX_CELLS];      /* mv: matrix slice, row-major, w*n values   */
    unsigned v[CO_MAX_CELLS];      /* mv: vector, n values                      */

    unsigned char payload[CO_MAX_BYTES];   /* crc: the bytes to hash           */
    unsigned plen;

    int      err;          /* CO_OK from a clean parse, else CO_E_*            */
} co_req_t;

/* Parse one request line into req.  Always fills id/shard/err, so a rejected
 * request can still be answered with the ids it carried. */
int co_parse(const char *line, co_req_t *req);

/* Run req and write one reply line into out (no trailing newline).
 * Returns the reply length, or -1 if out is too small. */
int co_run(const co_req_t *req, char *out, size_t outsz);

uint16_t co_crc16(const void *data, size_t n);   /* CCITT-FALSE, poly 0x1021 */
uint32_t co_crc32(const void *data, size_t n);   /* IEEE, reflected          */

const char *co_err_name(int err);
