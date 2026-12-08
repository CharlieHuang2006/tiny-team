/* s2_task -- the on-board MicroPython task runner (S2-09).
 *
 * One lane, four jobs, in this order (框架.md §2–§4):
 *
 *   1. MT* frames arrive from the mesh RX task and are assembled by
 *      s2_task_lib.c (platform-free, host-tested).
 *   2. The case payload is parsed and its *parse tree* is checked before
 *      anything runs: only int/str/bool/None, list and tuple literals (and a
 *      unary minus, which the parser already folded into an int) are accepted.
 *      Any name, call, attribute, subscript, operator, comprehension, lambda
 *      or dict is REJECTED.  This is the injection fix from S2-08's review:
 *      the payload comes from the same wire as the source, so it must not be
 *      evaluated with full builtins.
 *   3. The sandbox is locked down (builtins override dict, per 框架 §3.1), and
 *      only then is the payload evaluated.
 *   4. The task source is compiled with the locked-down builtins, called with
 *      a 200 ms esp_timer that raises KeyboardInterrupt, and answered with
 *      MTR + MTB shards.
 *
 * The interpreter is re-initialised for every case: same fixed 256 KiB PSRAM
 * heap, no garbage carried between cases (框架 §3.3).
 */
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "freertos/idf_additions.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "esp_system.h"

#include "py/runtime.h"
#include "py/parse.h"
#include "py/compile.h"
#include "py/lexer.h"
#include "py/obj.h"
#include "py/objlist.h"
#include "py/objtuple.h"
#include "py/objint.h"
#include "py/objmodule.h"
#include "py/mphal.h"
#include "py/gc.h"
#include "py/stackctrl.h"

#include "port/micropython_embed.h"

#include "s2_task_api.h"
#include "s2_task_lib.h"

static const char *TAG = "s2task";

#define S2_HEAP_BYTES   (256 * 1024)
#define S2_TASK_STACK   49152
#define S2_Q_DEPTH      24
#define S2_LINE_MAX     256
#define S2_LIMIT_MS     200
#define S2_TRIP_MS      600          /* three 200 ms trips: watchdog reset  */
#define S2_MAX_REPR     256
#define S2_LIM_STR      256
#define S2_LIM_ITEMS    64
#define S2_MAX_ARGS     8            /* task_check.MAX_ARGS == runner._MAX_ARGS */
#define S2_LIM_DEPTH    4
/* The parse-tree limit is a stack guard, not a value rule.  `S2_LIM_DEPTH`
 * above is the only gate on value shape (Mac side: task_check.MAX_DEPTH and
 * mpy_sandbox/runner.py _MAX_DEPTH, both 4).  This number has to be the tree
 * depth of the deepest payload those value rules allow, and nothing more:
 *
 *   S2-14 measured the old value 8 on the wire: payload depth 7 was accepted,
 *   8 was refused at `S3 tree check`, so this counter is payload depth + 1
 *   (the root `eval_input` sits at 0).  `s216_depth.payload_depth()` replays
 *   all 528 S2-14 rows with that rule and 0 disagreements.
 *
 *   Deepest legal payload (s220_boundary.py --calc, S2-27):
 *     mp_depth(v) <= 2 * value_depth(v) + 1   (bracket + testlist_comp per
 *     level, equality for a chain of two-item containers);
 *     expect  may be 4 containers deep          -> mp_depth <= 9;
 *     args    travels as a tuple, but S2-27 stopped counting it as a level,
 *             so each argument may be 4 containers deep -> 1 + 9 = 10;
 *     payload = 1 + max(args, expect)           -> 11 (a lower bound).
 *   The model under-counts (empty and one-item containers, and
 *   `testlist_star_expr`, cost nodes it does not model), so the number comes
 *   from the measurement, not the formula: sweeping every legal shape
 *   (`s220_tree_depth.py --legal`, 1128 payloads, S2-27) the deepest real
 *   tree is 13, on
 *   `(([[[[0,0],[0,0]],[[0,0],[0,0]]],[[[0,0],[0,0]],[[0,0],[0,0]]]],), 0)`
 *   -- a 4-deep argument.  So the limit is 13.  The payload one level past it
 *   (real tree 14, `(([[[[1,2],[1,2]],[[1,2],[1,2]]],),), 0)`) is
 *   value-illegal anyway and is stopped at `S3 tree check`, not at S6
 *   (S2-27 boundary case `tree14-one-more`: board stage S3).
 *
 *   Stack cost of the wider limit: tree_ok() is 14 frames of ~48 B (~0.7 KB),
 *   value_ok() 5 frames of ~32 B (~0.2 KB) plus args_ok() 2 frames, against
 *   mp_stack_set_limit(49152 - 4096); the compiler's own limit is unchanged. */
#define S2_TREE_DEPTH   13
#define S2_LIM_INT      2147483648LL /* |x| < 2**31                        */

/* The grammar's rule numbers are derived from py/grammar.h in exactly the
 * order py/parse.c builds them; the literal check below compares against
 * RULE_* names, never against raw numbers, so a future grammar change breaks
 * the build instead of silently widening the allowlist. */
enum {
#define DEF_RULE(rule, comp, kind, ...) RULE_##rule,
#define DEF_RULE_NC(rule, kind, ...)
#include "py/grammar.h"
#undef DEF_RULE
#undef DEF_RULE_NC
    RULE_const_object,
#define DEF_RULE(rule, comp, kind, ...)
#define DEF_RULE_NC(rule, kind, ...) RULE_##rule,
#include "py/grammar.h"
#undef DEF_RULE
#undef DEF_RULE_NC
};

typedef struct {
    uint16_t len;
    char     line[S2_LINE_MAX];
} st_item_t;

static QueueHandle_t      s_q;
static uint8_t           *s_heap;
static uint8_t           *s_src;
static uint8_t           *s_pay;
static st_asm_t           s_asm;
static s2_task_emit_fn    s_emit;
static char               s_banner[96];
static volatile int       s_trips;
static esp_timer_handle_t s_timer;
static volatile int       s_timed_out;


/* ---- outbound lines ------------------------------------------------------ */

static void emit(const char *line, int len)
{
    if (s_emit != NULL && len > 0) {
        s_emit(line, len);
    }
}

static int b64_enc(const uint8_t *in, int n, char *out, int cap)
{
    static const char A[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    int i, w = 0;

    for (i = 0; i + 2 < n; i += 3) {
        if (w + 4 >= cap) {
            return -1;
        }
        out[w++] = A[in[i] >> 2];
        out[w++] = A[((in[i] & 3) << 4) | (in[i + 1] >> 4)];
        out[w++] = A[((in[i + 1] & 15) << 2) | (in[i + 2] >> 6)];
        out[w++] = A[in[i + 2] & 63];
    }
    if (n - i == 1) {
        if (w + 4 >= cap) {
            return -1;
        }
        out[w++] = A[in[i] >> 2];
        out[w++] = A[(in[i] & 3) << 4];
        out[w++] = '=';
        out[w++] = '=';
    } else if (n - i == 2) {
        if (w + 4 >= cap) {
            return -1;
        }
        out[w++] = A[in[i] >> 2];
        out[w++] = A[((in[i] & 3) << 4) | (in[i + 1] >> 4)];
        out[w++] = A[(in[i + 1] & 15) << 2];
        out[w++] = '=';
    }
    out[w] = '\0';
    return w;
}

/* MTR + MTB, exactly as 框架.md §2 writes them.  got may be NULL (no repr). */
static void reply(int tid, int cid, const char *verdict, const char *exc,
                  int ms, const char *got, int got_len, int trunc)
{
    char   line[240];
    uint8_t h[32];
    char   hex[65];
    int    n, i, nf;

    if (got != NULL && got_len > 0) {
        st_sha256((const uint8_t *)got, (size_t)got_len, h);
        st_hex(h, 32, hex);
    } else {
        memcpy(hex, "-", 2);
    }
    n = snprintf(line, sizeof(line), "MTR|%d|%d|%s|%s|-|%d|%d|%d|%s",
                 tid, cid, verdict, (exc != NULL && exc[0]) ? exc : "-",
                 ms, got_len, trunc, hex);
    if (n > 0 && n < (int)sizeof(line)) {
        emit(line, n);
    }
    if (got == NULL || got_len <= 0) {
        return;
    }
    nf = (got_len + ST_CHUNK - 1) / ST_CHUNK;
    for (i = 0; i < nf; i++) {
        int off = i * ST_CHUNK;
        int take = got_len - off > ST_CHUNK ? ST_CHUNK : got_len - off;
        char b64[ST_CHUNK * 2 + 8];

        if (b64_enc((const uint8_t *)got + off, take, b64, (int)sizeof(b64)) < 0) {
            return;
        }
        n = snprintf(line, sizeof(line), "MTB|%d|%d|%d|%d|%s", tid, cid, i, nf,
                     b64);
        if (n > 0 && n < (int)sizeof(line)) {
            emit(line, n);
        }
    }
}

/* ---- value and tree checks ---------------------------------------------- */

/* A list and a tuple do NOT share a layout in 1.29: mp_obj_list_t has an
 * `alloc` field between `len` and `items`.  Casting a list to mp_obj_tuple_t
 * reads the element pointer out of the `alloc` slot -- measured on the board as
 * a LoadProhibited panic (A2=0) and then as a hang.  This is the one accessor
 * both value_ok() and strict_eq() go through. */
#include "py/objlist.h"

static int seq_len_items(mp_obj_t o, size_t *len, mp_obj_t **items)
{
    if (mp_obj_is_exact_type(o, &mp_type_tuple)) {
        mp_obj_tuple_t *t = (mp_obj_tuple_t *)MP_OBJ_TO_PTR(o);

        *len = t->len;
        *items = t->items;
        return 1;
    }
    if (mp_obj_is_exact_type(o, &mp_type_list)) {
        mp_obj_list_t *l = (mp_obj_list_t *)MP_OBJ_TO_PTR(o);

        *len = l->len;
        *items = l->items;
        return 1;
    }
    return 0;
}

static int value_ok(mp_obj_t o, int depth)
{
    if (o == MP_OBJ_NULL) {
        return 0;              /* a missing value is not a literal */
    }
    if (o == mp_const_none || o == mp_const_true || o == mp_const_false) {
        return 1;
    }
    if (mp_obj_is_int(o)) {
        mp_int_t  v;
        long long lv, lim = S2_LIM_INT;

        if (!mp_obj_get_int_maybe(o, &v)) {
            return 0;              /* does not fit mp_int_t: out of range */
        }
        lv = (long long)v;         /* compare wide: mp_int_t may be 32-bit */
        return lv > -lim && lv < lim;
    }
    if (mp_obj_is_str(o)) {
        size_t n = 0;

        (void)mp_obj_str_get_data(o, &n);
        return n <= S2_LIM_STR;
    }
    if (mp_obj_is_exact_type(o, &mp_type_list) ||
        mp_obj_is_exact_type(o, &mp_type_tuple)) {
        size_t   n = 0, i;
        mp_obj_t *items = NULL;

        if (!seq_len_items(o, &n, &items)) {
            return 0;
        }
        if (depth >= S2_LIM_DEPTH || n > S2_LIM_ITEMS) {
            return 0;
        }
        for (i = 0; i < n; i++) {
            if (!value_ok(items[i], depth + 1)) {
                return 0;
            }
        }
        return 1;
    }
    return 0;
}

/* Inspecting a value is not free of exceptions.  `mp_obj_get_int_maybe()`
 * raises OverflowError for an int that does not fit mp_int_t (py/obj.c:356-378,
 * py/objint_longlong.c:437-439) -- `2**62` on this 32-bit target -- and this
 * port's `nlr_jump_fail()` is `for (;;) {}` (port/embed_util.c:97).  An
 * exception escaping value_ok() therefore does not reset the board: the runner
 * task spins at priority 8 on core 0, no lane answers again, and the watchdog
 * never fires (S2-10 cases.md 失败 28, measured again in S2-11: the log shows
 * "S8 done rc=0" and then silence).
 *
 * "Could not be inspected" and "not a whitelisted literal" are the same
 * answer: refuse the value.  Every caller outside this recursion must use
 * value_ok_safe(). */
static volatile int s_value_raises;

static int value_ok_safe(mp_obj_t o)
{
    nlr_buf_t nlr;

    if (nlr_push(&nlr) == 0) {
        int r = value_ok(o, 0);

        nlr_pop();
        return r;
    }
    s_value_raises++;
    ESP_LOGW(TAG, "value inspection raised (OverflowError?); refusing it (%d)",
             s_value_raises);
    return 0;
}

/* The `args` tuple is packaging, not a value level (S2-27): the contract says
 * the args arm holds at most S2_MAX_ARGS values and each value gets its own
 * S2_LIM_DEPTH levels.  Counting the tuple as a level -- what calling
 * value_ok_safe(args) did -- makes every 4-deep argument 5 deep, so a payload
 * that task_check and the MicroPython model both accept was refused here at
 * `S6 src exec` (old-firmware boundary run: param-d4-first/eighth,
 * param-d4-expect-d4).  Nine arguments used to pass for the same reason there
 * was no item cap on this arm; both sides now agree on 8. */
static int args_ok(mp_obj_t args)
{
    size_t   n = 0, i;
    mp_obj_t *items = NULL;

    if (!seq_len_items(args, &n, &items)) {
        return 0;                  /* not a list/tuple: not a repr() of args */
    }
    if (n > S2_MAX_ARGS) {
        return 0;
    }
    for (i = 0; i < n; i++) {
        if (!value_ok(items[i], 0)) {
            return 0;
        }
    }
    return 1;
}

/* Same reason as value_ok_safe(): an argument can raise while inspected. */
static int args_ok_safe(mp_obj_t args)
{
    nlr_buf_t nlr;

    if (nlr_push(&nlr) == 0) {
        int r = args_ok(args);

        nlr_pop();
        return r;
    }
    s_value_raises++;
    ESP_LOGW(TAG, "args inspection raised (OverflowError?); refusing them (%d)",
             s_value_raises);
    return 0;
}

/* The allowlist the ticket asks for: a *literal* parse tree.  Everything the
 * parser can produce for `repr((args, expect))` is one of these nodes; anything
 * else means the payload was not produced by repr() of a bank value. */
static int tree_ok(mp_parse_node_t pn, int depth)
{
    mp_parse_node_struct_t *pns;
    unsigned                kind, i, n;

    if (depth > S2_TREE_DEPTH) {
        return 0;
    }
    if (MP_PARSE_NODE_IS_NULL(pn)) {
        return 1;                  /* () and [] carry a NULL child */
    }
    if (MP_PARSE_NODE_IS_SMALL_INT(pn)) {
        return 1;
    }
    if (MP_PARSE_NODE_IS_TOKEN(pn)) {
        mp_uint_t k = MP_PARSE_NODE_LEAF_ARG(pn);

        return k == MP_TOKEN_KW_TRUE || k == MP_TOKEN_KW_FALSE ||
               k == MP_TOKEN_KW_NONE;
    }
    if (MP_PARSE_NODE_LEAF_KIND(pn) == MP_PARSE_NODE_STRING) {
        return 1;
    }
    if (!MP_PARSE_NODE_IS_STRUCT(pn)) {
        return 0;                  /* ids and any other leaf kind */
    }
    pns = (mp_parse_node_struct_t *)pn;
    kind = MP_PARSE_NODE_STRUCT_KIND(pns);
    n = MP_PARSE_NODE_STRUCT_NUM_NODES(pns);

    if (kind == RULE_const_object) {
        /* The parser folds `(1,)`, `1, 2` and `(('a',1),None)` into a constant
         * object.  Those are literals all the way down, but the object still
         * has to pass the value whitelist, so a folded 2**40 cannot arrive as
         * a truncated int -- and a folded 2**62 must be refused instead of
         * raising out of the check (S2-11).
         *
         * A *fully constant* payload folds into one object, and then the
         * payload's own `(args, expect)` tuple would count as one value level:
         * checking the whole object refuses a legal depth-4 `expect` (S2-20
         * measured on the wire: value depth 3 passes, depth 4 is REJECTED at
         * S3).  The value rules are about `args` and `expect` themselves, and
         * S6 checks exactly those two, so check the same two arms here; an
         * object that is not (tuple, value) keeps the whole-object check. */
        mp_obj_t v = mp_parse_node_extract_const_object(pns);
        mp_obj_t *items = NULL;
        size_t   n = 0;

        if (mp_obj_is_exact_type(v, &mp_type_tuple) &&
            seq_len_items(v, &n, &items) && n == 2 &&
            mp_obj_is_exact_type(items[0], &mp_type_tuple)) {
            /* The args arm uses the args rule, not the value rule (S2-27):
             * a folded payload would otherwise count the args tuple as a
             * level and refuse a legal 4-deep argument. */
            return args_ok_safe(items[0]) && value_ok_safe(items[1]);
        }
        return value_ok_safe(v);
    }
    if (kind == RULE_eval_input || kind == RULE_eval_input_2 ||
        kind == RULE_atom_paren || kind == RULE_atom_bracket ||
        kind == RULE_testlist_comp || kind == RULE_testlist_star_expr) {
        for (i = 0; i < n; i++) {
            if (!tree_ok(pns->nodes[i], depth + 1)) {
                return 0;
            }
        }
        return 1;
    }
    return 0;                      /* names, calls, attrs, subscripts, ops... */
}


/* ---- source static check (same list as task_check.BANNED_NAMES) --------- */

static int name_banned(const char *s, int n)
{
    static const char *bad[] = {
        "open", "eval", "exec", "compile", "execfile", "globals", "locals",
        "vars", "dir", "getattr", "setattr", "delattr", "hasattr", "input",
        "help", "breakpoint", "memoryview", "__import__", "__build_class__",
        "__loader__", "__spec__",
    };
    size_t i;

    for (i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
        if ((int)strlen(bad[i]) == n && memcmp(bad[i], s, (size_t)n) == 0) {
            return 1;
        }
    }
    return 0;
}

/* The packer refuses a task whose source imports, opens files, introspects,
 * divides with '/', or writes a float literal -- those tasks never reach a
 * board.  When one is sent anyway (a hand-built frame), the board has to answer
 * the same REJECTED the Mac's dry-run shows, otherwise the two disagree on a
 * row that the Mac never ran.  This lexes with the same lexer the compiler
 * uses, so strings and comments cannot trigger it. */
static int source_ok(const char *src, int n, const char **why)
{
    nlr_buf_t nlr;

    if (nlr_push(&nlr) == 0) {
        mp_lexer_t *lex = mp_lexer_new_from_str_len(MP_QSTR__lt_stdin_gt_, src,
                                                    (size_t)n, 0);

        /* mp_lexer_new_from_str_len() already loads the first token, so the
         * loop inspects before advancing (the parser does the same). */
        while (lex->tok_kind != MP_TOKEN_END) {
            {
                static int dbg;
                if (dbg < 6) {
                    dbg++;
                    ESP_LOGI(TAG, "tok %d vstr=%.12s", (int)lex->tok_kind,
                             lex->vstr.buf);
                }
            }
            if (lex->tok_kind == MP_TOKEN_FLOAT_OR_IMAG) {
                *why = "float_literal";
                mp_lexer_free(lex);
                nlr_pop();
                return 0;
            }
            if (lex->tok_kind == MP_TOKEN_OP_SLASH) {
                *why = "float_division";
                mp_lexer_free(lex);
                nlr_pop();
                return 0;
            }
            if (lex->tok_kind == MP_TOKEN_KW_IMPORT ||
                lex->tok_kind == MP_TOKEN_KW_FROM ||
                lex->tok_kind == MP_TOKEN_KW_CLASS) {
                *why = "src_banned";
                mp_lexer_free(lex);
                nlr_pop();
                return 0;
            }
            if (lex->tok_kind == MP_TOKEN_NAME &&
                name_banned(lex->vstr.buf, (int)lex->vstr.len)) {
                *why = "src_banned";
                mp_lexer_free(lex);
                nlr_pop();
                return 0;
            }
            mp_lexer_to_next(lex);
        }
        mp_lexer_free(lex);
        nlr_pop();
        return 1;
    }
    *why = "src_syntax";
    return 0;
}

/* ---- lockdown ----------------------------------------------------------- */

static mp_obj_t blocked_fn(size_t n_args, const mp_obj_t *args)
{
    (void)args;
    (void)n_args;
    mp_raise_msg(&mp_type_ImportError, MP_ERROR_TEXT("sandbox: name is blocked"));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(blocked_obj, 0, 4, blocked_fn);

static void lockdown(void)
{
    static const char *names[] = {
        "__import__", "open", "eval", "exec", "compile", "globals", "locals",
        "getattr", "setattr", "delattr", "hasattr", "vars", "dir", "input",
        "help", "breakpoint", "memoryview", "__build_class__", "__loader__",
        "__spec__",
    };
    size_t i;

    /* Same mechanism objmodule.c uses for a fixed builtins map: storing into
     * the builtins module lands in mp_module_builtins_override_dict, and
     * mp_import_name() consults that dict before the real import
     * (py/runtime.c:1538).  Deleting the names instead would not stop
     * `import` -- its fallback path ignores deletions. */
    if (MP_STATE_VM(mp_module_builtins_override_dict) == NULL) {
        MP_STATE_VM(mp_module_builtins_override_dict) =
            MP_OBJ_TO_PTR(mp_obj_new_dict(1));
    }
    for (i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        qstr q = qstr_from_str(names[i]);

        mp_obj_dict_store(
            MP_OBJ_FROM_PTR(MP_STATE_VM(mp_module_builtins_override_dict)),
            MP_OBJ_NEW_QSTR(q), MP_OBJ_FROM_PTR(&blocked_obj));
    }
}

/* ---- strict compare and repr -------------------------------------------- */

static int strict_eq(mp_obj_t a, mp_obj_t b)
{
    if (mp_obj_get_type(a) != mp_obj_get_type(b)) {
        return 0;                  /* True != 1, [1] != (1,) */
    }
    if (mp_obj_is_exact_type(a, &mp_type_list) ||
        mp_obj_is_exact_type(a, &mp_type_tuple)) {
        size_t    na = 0, nb = 0, i;
        mp_obj_t *ia = NULL, *ib = NULL;

        if (!seq_len_items(a, &na, &ia) || !seq_len_items(b, &nb, &ib)) {
            return 0;
        }
        if (na != nb) {
            return 0;
        }
        for (i = 0; i < na; i++) {
            if (!strict_eq(ia[i], ib[i])) {
                return 0;
            }
        }
        return 1;
    }
    return mp_obj_equal(a, b);
}

typedef struct {
    char  *buf;
    int    cap;
    int    n;
    int    cut;                    /* bytes the printer wanted but lost */
} sink_t;

static void sink_strn(void *data, const char *str, size_t len)
{
    sink_t *s = (sink_t *)data;

    if (s->n + (int)len > s->cap) {
        int take = s->cap - s->n;

        if (take > 0) {
            memcpy(s->buf + s->n, str, (size_t)take);
            s->n += take;
        }
        s->cut += (int)len - (take > 0 ? take : 0);
        return;
    }
    memcpy(s->buf + s->n, str, len);
    s->n += (int)len;
}

/* ---- one case ----------------------------------------------------------- */

typedef struct {
    int            tid;
    int            cid;
    const uint8_t *src;
    int            slen;
    const uint8_t *pay;
    int            plen;
} job_t;

static void timer_cb(void *arg)
{
    (void)arg;
    s_trips++;
    if (s_trips >= 3) {
        /* Three 200 ms trips and the task is still running: it is swallowing
         * KeyboardInterrupt.  Reset the board rather than let one case hold
         * the whole lane (框架 §3.2; the bench has task WDT off). */
        ESP_LOGE(TAG, "case ate 3 interrupts; restarting");
        esp_restart();
    }
    s_timed_out = 1;
    mp_sched_keyboard_interrupt();
    esp_timer_start_once(s_timer, S2_LIMIT_MS * 1000);
}

/* first_def is defined with the lane at the bottom; declared here because the
 * source exec stage needs it. */
static int first_def(const char *src, int n, char *out, int cap);

/* defined with the lane; run_case_body() ends through it so a raising deinit
 * cannot end the lane either. */
static void deinit_safe(void);

/* ---- stages (each keeps its own nlr so one failure cannot skip cleanup) -- */

static int st_parse_payload(job_t *j, mp_parse_tree_t *pt)
{
    nlr_buf_t nlr;

    if (nlr_push(&nlr) == 0) {
        mp_lexer_t *lex = mp_lexer_new_from_str_len(
            MP_QSTR__lt_stdin_gt_, (const char *)j->pay, (size_t)j->plen, 0);
        *pt = mp_parse(lex, MP_PARSE_EVAL_INPUT);
        nlr_pop();
        return 0;
    }
    return -1;
}

/* Evaluates the already-validated payload with the sandbox locked down.  The
 * text is parsed a second time on purpose: the tree check needs a tree, and
 * the value needs the eval path (mp_parse_compile_execute with EVAL_INPUT) --
 * compiling the tree by hand produced a value the runner could not trust. */
static int st_eval_payload(job_t *j, mp_obj_t *out, char *why, int cap)
{
    nlr_buf_t nlr;

    if (nlr_push(&nlr) == 0) {
        mp_lexer_t *lex = mp_lexer_new_from_str_len(
            MP_QSTR__lt_stdin_gt_, (const char *)j->pay, (size_t)j->plen, 0);

        *out = mp_parse_compile_execute(lex, MP_PARSE_EVAL_INPUT,
                                        mp_globals_get(), mp_locals_get());
        nlr_pop();
        return 0;
    }
    snprintf(why, (size_t)cap, "payload_eval");
    return -1;
}

/* Runs the task source in its own globals dict and returns the entry function.
 * The dict is private to one case: nothing a task defines can reach the next
 * case, and nothing it defines can shadow a builtin for the runner. */
static int st_exec_src(job_t *j, mp_obj_t *fn_out, char *why, int cap)
{
    nlr_buf_t     nlr;
    mp_obj_dict_t *saved = mp_globals_get();
    char          entry[32];
    int           rc = -1;

    ESP_LOGI(TAG, "E0 globals %p", (void *)saved);
    if (first_def((const char *)j->src, j->slen, entry, sizeof(entry)) != 0) {
        snprintf(why, (size_t)cap, "no_entry");
        return -1;
    }
    if (nlr_push(&nlr) == 0) {
        mp_lexer_t *lex = mp_lexer_new_from_str_len(
            MP_QSTR__lt_stdin_gt_, (const char *)j->src, (size_t)j->slen, 0);
        ESP_LOGI(TAG, "E1 lexer up");

        /* The interpreter is fresh for every case, so its default globals are
         * already private to this case.  globals/locals must still be real
         * dicts: passing NULL makes mp_parse_compile_execute() install NULL and
         * the first name lookup faults at 0x4 (measured). */
        (void)mp_parse_compile_execute(lex, MP_PARSE_FILE_INPUT, saved,
                                       mp_locals_get());
        nlr_pop();
        ESP_LOGI(TAG, "E2 executed");
        /* Look the entry up in its own protected block: a dict miss raises
         * KeyError, and "the task did not define its entry" must read as
         * no_entry, not as an ERROR from the runner. */
        {
            nlr_buf_t nlr2;

            if (nlr_push(&nlr2) == 0) {
                *fn_out = mp_obj_dict_get(
                    MP_OBJ_FROM_PTR(saved),
                    MP_OBJ_NEW_QSTR(qstr_from_str(entry)));
                nlr_pop();
                rc = 0;
                ESP_LOGI(TAG, "E3 entry found");
            } else {
                snprintf(why, (size_t)cap, "no_entry");
            }
        }
    } else {
        snprintf(why, (size_t)cap, "%s",
                 mp_obj_get_type_str((mp_obj_t)nlr.ret_val));
    }
    return rc;
}

/* 0 = returned a value, -1 = raised (name in why), -2 = timed out. */
static int st_call(mp_obj_t fn, mp_obj_t args, mp_obj_t *got, int *ms,
                   char *why, int cap)
{
    nlr_buf_t       nlr;
    mp_obj_tuple_t *ta = (mp_obj_tuple_t *)MP_OBJ_TO_PTR(args);
    int64_t         t0;

    s_trips = 0;
    s_timed_out = 0;
    t0 = esp_timer_get_time();
    esp_timer_start_once(s_timer, S2_LIMIT_MS * 1000);
    if (nlr_push(&nlr) == 0) {
        *got = mp_call_function_n_kw(fn, ta->len, 0, ta->items);
        esp_timer_stop(s_timer);
        *ms = (int)((esp_timer_get_time() - t0) / 1000);
        nlr_pop();
        return s_timed_out ? -2 : 0;
    }
    esp_timer_stop(s_timer);
    *ms = (int)((esp_timer_get_time() - t0) / 1000);
    snprintf(why, (size_t)cap, "%s",
             mp_obj_get_type_str((mp_obj_t)nlr.ret_val));
    return s_timed_out ? -2 : -1;
}

static void run_case_body(job_t *j)
{
    mp_parse_tree_t pt;
    mp_obj_t        args = MP_OBJ_NULL, expect = MP_OBJ_NULL;
    mp_obj_t        fn = MP_OBJ_NULL, got = MP_OBJ_NULL;
    char            why[40];
    char            reprbuf[1024];
    char            gotbuf[S2_MAX_REPR + 1];
    int             glen = 0, trunc = 0, ms = 0, rc;
    const char     *verdict = "ERROR";
    const char     *exc = "internal";
    int             stack_marker = 0;

    why[0] = '\0';
    reprbuf[0] = '\0';
    gotbuf[0] = '\0';

    /* Fresh interpreter, same fixed PSRAM heap (框架 §3.3). */
    ESP_LOGI(TAG, "S1 init");
    mp_embed_init(s_heap, S2_HEAP_BYTES, &stack_marker);
    /* Without a limit the compiler would run off the end of this task's stack
     * and corrupt whatever sits below it (measured: a hang, not an error).
     * With it, a deep compile raises RuntimeError -> ERROR, which the Mac can
     * see and act on. */
    mp_stack_set_limit(S2_TASK_STACK - 4096);
    ESP_LOGI(TAG, "S2 payload parse");

    if (st_parse_payload(j, &pt) != 0) {
        verdict = "REJECTED";
        exc = "payload_syntax";
        goto out;
    }
    ESP_LOGI(TAG, "S3 tree check");
    if (!tree_ok(pt.root, 0)) {
        verdict = "REJECTED";
        exc = "payload_not_literal";
        goto out;
    }
    if (!source_ok((const char *)j->src, j->slen, &exc)) {
        verdict = "REJECTED";
        goto out;
    }

    /* Lockdown first, evaluation after (S2-08 review gap 1). */
    ESP_LOGI(TAG, "S4 lockdown");
    lockdown();

    ESP_LOGI(TAG, "S5 payload eval");
    {
        mp_obj_t v = MP_OBJ_NULL;

        if (st_eval_payload(j, &v, why, (int)sizeof(why)) != 0) {
            verdict = "REJECTED";
            exc = why;
            goto out;
        }
        if (mp_obj_is_exact_type(v, &mp_type_tuple)) {
            mp_obj_tuple_t *t = (mp_obj_tuple_t *)MP_OBJ_TO_PTR(v);

            if (t->len == 2 && mp_obj_is_exact_type(t->items[0],
                                                    &mp_type_tuple)) {
                args = t->items[0];
                expect = t->items[1];
            }
        }
        if (args == MP_OBJ_NULL) {
            verdict = "REJECTED";
            exc = "payload_shape";
            goto out;
        }
    }
    ESP_LOGI(TAG, "S6 src exec");
    if (!args_ok_safe(args)) {
        verdict = "REJECTED";
        exc = "bad_arg";
        goto out;
    }
    if (!value_ok_safe(expect)) {
        verdict = "REJECTED";
        exc = "bad_expect";
        goto out;
    }
    if (st_exec_src(j, &fn, why, (int)sizeof(why)) != 0) {
        verdict = (strcmp(why, "no_entry") == 0) ? "REJECTED" : "ERROR";
        exc = why;
        goto out;
    }

    ESP_LOGI(TAG, "S7 call");
    rc = st_call(fn, args, &got, &ms, why, (int)sizeof(why));
    ESP_LOGI(TAG, "S8 done rc=%d", rc);
    if (rc == -2) {
        verdict = "TIMEOUT";
        exc = NULL;
    } else if (rc == -1) {
        if (strcmp(why, "MemoryError") == 0) {
            verdict = "MEMORY";
            exc = "MemoryError";
        } else if (strcmp(why, "OverflowError") == 0) {
            /* The board's int64 is the trip: `2**63` and everything above it
             * raises inside the task, while the Mac model (MPZ) computes the
             * value and rejects it as outside the whitelist.  A value the
             * board cannot represent is exactly "not a value we accept", so it
             * answers the same REJECTED the model does (S2-11 item 2: the
             * 2^62..2^63 probe has to agree on all three sides). */
            verdict = "REJECTED";
            exc = "overflow";
        } else {
            verdict = "ERROR";
            exc = why;
        }
    } else if (!value_ok_safe(got)) {
        verdict = "REJECTED";
        exc = "bad_result";
    } else {
        sink_t    sink = { reprbuf, (int)sizeof(reprbuf) - 1, 0, 0 };
        mp_print_t pr = { &sink, sink_strn };

        mp_obj_print_helper(&pr, got, PRINT_REPR);
        glen = sink.n + sink.cut;
        if (sink.n > S2_MAX_REPR) {
            memcpy(gotbuf, reprbuf, S2_MAX_REPR);
            gotbuf[S2_MAX_REPR] = '\0';
            trunc = 1;
        } else {
            memcpy(gotbuf, reprbuf, (size_t)sink.n);
            gotbuf[sink.n] = '\0';
        }
        /* MTR.got_len is the number of bytes actually sent (task_pack.
         * pack_reply: glen = len(data)); the pre-truncation length is what
         * `trunc=1` tells the reader about.  Sending the longer number makes
         * the reply unparseable -- measured as "got_repr length mismatch". */
        glen = (int)strlen(gotbuf);
        verdict = strict_eq(got, expect) ? "PASS" : "FAIL";
        exc = NULL;
    }

out:
    reply(j->tid, j->cid, verdict, exc, ms,
          gotbuf[0] != '\0' ? gotbuf : NULL, glen, trunc);
    deinit_safe();
}

/* ---- the lane ----------------------------------------------------------- */

/* One case must never be able to end the lane.  The port turns an uncaught
 * exception into `for (;;) {}`, so this is the last line of defence: whatever
 * escapes the case body still gets a reply (ERROR, not a verdict), and the
 * lane keeps taking cases.  S2-10 lost the whole lane to one probe because
 * this did not exist. */
static volatile int s_guard_hits;

static void deinit_safe(void)
{
    nlr_buf_t nlr;

    if (nlr_push(&nlr) == 0) {
        mp_embed_deinit();
        nlr_pop();
    } else {
        ESP_LOGE(TAG, "embed deinit raised; the next case re-inits anyway");
    }
}

static void run_case(job_t *j)
{
    nlr_buf_t nlr;

    if (nlr_push(&nlr) == 0) {
        run_case_body(j);
        nlr_pop();
        return;
    }
    esp_timer_stop(s_timer);
    s_guard_hits++;
    ESP_LOGE(TAG, "case %d/%d raised out of the runner; ERROR, lane continues "
             "(%d)", j->tid, j->cid, s_guard_hits);
    reply(j->tid, j->cid, "ERROR", "internal", 0, NULL, 0, 0);
    deinit_safe();
}

static void task_main(void *arg)
{
    st_item_t it;

    (void)arg;
    ESP_LOGI(TAG, "runner task up (stack %d B, core 0)", S2_TASK_STACK);
    for (;;) {
        const char *why = NULL;
        st_event_t  ev;

        if (xQueueReceive(s_q, &it, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        ESP_LOGI(TAG, "line %d B: %.20s", it.len, it.line);
        ev = st_feed(&s_asm, it.line, it.len, &why);
        ESP_LOGI(TAG, "ev=%d why=%s", (int)ev, why);
        if (ev == ST_CASE_DONE) {
            job_t j;

            j.tid = s_asm.tid;
            j.cid = s_asm.cid;
            j.src = s_src;
            j.slen = s_asm.slen;
            j.pay = s_pay;
            j.plen = s_asm.clen;
            ESP_LOGI(TAG, "case %d/%d: %d B source, %d B payload", j.tid, j.cid,
                     j.slen, j.plen);
            run_case(&j);
            st_case_reset(&s_asm);
        } else if (ev == ST_SRC_DONE) {
            ESP_LOGI(TAG, "source ready: task %d, %d B", s_asm.tid, s_asm.slen);
        } else if (ev == ST_ERR) {
            ESP_LOGW(TAG, "refused: %s (%.40s)", why, it.line);
            reply(s_asm.tid, s_asm.cid, "REJECTED", why, 0, NULL, 0, 0);
        }
    }
}

void s2_task_set_emit(s2_task_emit_fn fn)
{
    s_emit = fn;
}

const char *s2_task_boot_banner(void)
{
    return s_banner;
}

int s2_task_start(void)
{
    const esp_timer_create_args_t ta = {
        .callback = timer_cb,
        .name = "s2to",
    };

    if (s_q != NULL) {
        return 0;
    }
    s_heap = heap_caps_malloc(S2_HEAP_BYTES, MALLOC_CAP_SPIRAM);
    s_src  = heap_caps_malloc(ST_SRC_MAX + 1, MALLOC_CAP_SPIRAM);
    s_pay  = heap_caps_malloc(ST_PAY_MAX + 1, MALLOC_CAP_SPIRAM);
    if (s_heap == NULL || s_src == NULL || s_pay == NULL) {
        ESP_LOGE(TAG, "no PSRAM for the task lane; runner unavailable");
        return -1;
    }
    st_init(&s_asm, s_src, ST_SRC_MAX, s_pay, ST_PAY_MAX);
    if (esp_timer_create(&ta, &s_timer) != ESP_OK) {
        ESP_LOGE(TAG, "no esp_timer for the 200 ms limit");
        return -1;
    }
    s_q = xQueueCreate(S2_Q_DEPTH, sizeof(st_item_t));
    if (s_q == NULL) {
        return -1;
    }
    /* Priority 8, core 0.  The engines spin at 6 on both cores and never
     * block, so a lower-priority runner would be created and then never
     * scheduled (measured: feed saw the frames, the queue filled, task_main
     * never ran).  At 8 the case runs at full speed -- which is what the
     * 200 ms limit has to mean -- and the engines/judge/bb tasks on core 0
     * pause for the duration of one case (<= 600 ms, after which the board
     * resets anyway).
     *
     * The stack comes from PSRAM when the board has it: 48 KiB of *contiguous*
     * internal RAM is not there on B (121 KB free but fragmented; creation
     * returned errCOULD_NOT_ALLOCATE_REQUIRED_MEMORY), while the parse/compile
     * path needs the room. */
    {
        TaskHandle_t h = NULL;
        BaseType_t   rc;

#if CONFIG_SPIRAM
        rc = xTaskCreatePinnedToCoreWithCaps(task_main, "s2task", S2_TASK_STACK,
                                             NULL, 8, &h, 0,
                                             MALLOC_CAP_SPIRAM);
#else
        rc = pdFAIL;
#endif
        if (rc != pdPASS) {
            rc = xTaskCreatePinnedToCore(task_main, "s2task", S2_TASK_STACK,
                                         NULL, 8, &h, 0);
        }
        ESP_LOGI(TAG, "create rc=%d handle=%p prio=%u heap_free=%u",
                 (int)rc, (void *)h, (unsigned)uxTaskPriorityGet(NULL),
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL));
        if (rc != pdPASS) {
            ESP_LOGE(TAG, "runner task did not start");
            return -1;
        }
    }
    snprintf(s_banner, sizeof(s_banner),
             "MPYBOOT|micropython|heap=%d|limit_ms=%d|ready=1",
             S2_HEAP_BYTES, S2_LIMIT_MS);
    ESP_LOGI(TAG, "%s", s_banner);
    emit(s_banner, (int)strlen(s_banner));
    return 0;
}

int s2_task_feed(const char *line, int len)
{
    st_item_t it;

    if (s_q == NULL || line == NULL || len <= 0 ||
        len >= (int)sizeof(it.line)) {
        return 0;
    }
    if (len < 2 || line[0] != 'M' ||
        (line[1] != 'T' && line[1] != 'C')) {
        return 0;
    }
    if (len >= 3 && line[2] == 'F') {
        return 0;                  /* MTF is the final-judgement lane's */
    }
    memcpy(it.line, line, (size_t)len);
    it.len = (uint16_t)len;
    {
        static int seen;
        if (seen < 40) {
            seen++;
            ESP_LOGI(TAG, "feed %d B: %.16s (q send)", len, line);
        }
    }
    if (xQueueSend(s_q, &it, 0) != pdTRUE) {
        ESP_LOGW(TAG, "queue full; %.24s dropped", line);
    }
    return 1;
}

/* entry = the first `def NAME(` in the source.  task_pack._entry_of() uses the
 * same rule on the Mac (the wire carries no entry field), and the packer
 * refuses a task whose entry differs from it. */
static int first_def(const char *src, int n, char *out, int cap)
{
    int i = 0, w = 0;

    while (i < n) {
        int ls = i, le, j;

        while (i < n && src[i] != '\n') {
            i++;
        }
        le = i;
        if (i < n) {
            i++;
        }
        j = ls;
        while (j < le && (src[j] == ' ' || src[j] == '\t')) {
            j++;
        }
        if (le - j > 4 && memcmp(src + j, "def ", 4) == 0) {
            j += 4;
            while (j < le && src[j] != '(' && w < cap - 1 &&
                   ((src[j] >= 'a' && src[j] <= 'z') ||
                    (src[j] >= 'A' && src[j] <= 'Z') ||
                    (src[j] >= '0' && src[j] <= '9') || src[j] == '_')) {
                out[w++] = src[j++];
            }
            out[w] = '\0';
            return w > 0 ? 0 : -1;
        }
    }
    return -1;
}

