#include "lcd.h"
#include "gfx.h"
#include "boot_anim.h"
#include "cosmos.h"
#include "speaker.h"
#include "json_ai.h"
#include "breath_led.h"
#include "mesh.h"
/* The same platform-free compute the S3 children run, compiled into the
 * coordinator so a task addressed to it is answered by a third physical
 * worker (T-02 item 6).  Same file as the host tests use. */
#include "coded_op.h"
#include "judge_lib.h"
/* S2-07: the final-judgement frame this coordinator sends to B after it paired
 * the two judges, and the receipt rule for what comes back. */
#include "judge_final.h"
/* S2-10: the A/B double-run result frame (MTF/MTX/MTFR).  This coordinator
 * pairs the two boards' replies with mt_check_final(), which is the same file
 * unit B and the Mac host test compile. */
#include "mt_final.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "driver/uart.h"
#include "driver/uart_vfs.h"
#include "sdkconfig.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"

static const char *TAG = "main";

/* One line, one write, one lock.
 *
 * S2-06 found the reason a dump arrived torn.  A BBD line used to be printed as
 * fwrite(body) followed by fputc('\n'), and every other producer on this UART
 * (the E_REJECT counter, the [ENOW] stats task, ESP_LOG) was free to print
 * between those two calls.  Measured on the S2-03 build: a request for 8
 * records (26 fragments) delivered 21 fragments, several of them with the head
 * of a line eaten by a log line.  So every line now goes through con_line():
 * body + '\n' in ONE fwrite, under one mutex, and ESP_LOG is routed through
 * esp_log_set_vprintf() so log lines queue behind the same mutex instead of
 * cutting into a fragment.  This changes no protocol byte -- only who is
 * allowed to write when. */
static SemaphoreHandle_t s_out_mtx;

/* S2-05 judge lane: the RX task uses these before their definitions further
 * down, and the corruption flag is one int shared by two tasks. */
static volatile int s_corrupt_next;
/* S2-09: which unit the MicroPython task frames go to.  'A' / 'B' keep the
 * single-board lane reproducible; S2-10's default is 'X' = both, because the
 * double run is the ticket.  Changed with a console line MTT|A / MTT|B / MTT|X
 * (answered, so the Mac never has to assume it took effect). */
static char s_mt_target = 'X';
static void pair_take(const char *line, int len);
static int  corrupt_fragment(char *line, int len);
static void route_judge_line(const char *line, int len);
/* S2-07: a receipt from B, and the table that turns "no receipt" into a line. */
static void final_take(const char *line, int len);

static void con_line(const char *buf, int len)
{
    char out[320];

    if (len < 0) {
        return;
    }
    if (len > (int)sizeof(out) - 2) {
        len = (int)sizeof(out) - 2;
    }
    if (len > 0 && buf[len - 1] == '\n') {
        len--;
    }
    memcpy(out, buf, (size_t)len);
    out[len] = '\n';
    if (s_out_mtx) {
        xSemaphoreTake(s_out_mtx, portMAX_DELAY);
    }
    fwrite(out, 1, (size_t)len + 1, stdout);
    fflush(stdout);
    if (s_out_mtx) {
        xSemaphoreGive(s_out_mtx);
    }
}

static void con_printf(const char *fmt, ...)
{
    char b[512];
    va_list ap;
    int n;

    va_start(ap, fmt);
    n = vsnprintf(b, sizeof(b), fmt, ap);
    va_end(ap);
    if (n > 0) {
        con_line(b, n < (int)sizeof(b) ? n : (int)sizeof(b) - 1);
    }
}

static int con_vprintf(const char *fmt, va_list ap)
{
    char b[512];
    int n = vsnprintf(b, sizeof(b), fmt, ap);

    if (n <= 0) {
        return 0;
    }
    con_line(b, n < (int)sizeof(b) ? n : (int)sizeof(b) - 1);
    return n;
}


/* Longest request line the console accepts.
 *
 * 10-07 F1 was not the 256-byte `line[]`: the default console reads the UART
 * *hardware* FIFO (128 B) one byte at a time, and this task sleeps 50 ms
 * between polls, so any burst over ~128 B overflowed and the head of the line
 * vanished (a 129 B request reached the parser without its '{').  T-02
 * measured it on the shipped build: every line >= 128 B arrived split or
 * truncated, every line <= 127 B arrived whole (raw/T-02-limsweep.log,
 * raw/T-02-limit-old.log).  app_main() therefore switches stdin to the
 * interrupt-driven driver with a 4 KB ring buffer, so the whole line is
 * captured and this cap is the only limit left.
 *
 * The cap is 240, not 254 (T-17a, Gary's ruling 2): ESP-MESH used to carry 254 B
 * and refuse 255 B (raw/T-02-long3.log, ids 700/701 answered, 702 silent), but
 * the ESP-NOW transport that replaced it has a hard 250 B frame and this
 * firmware caps its payload at 240 B (edge: espnow_link.h ENOW_MAX_PAYLOAD).
 * A 241-254 B line would be accepted here and then refused by the transport
 * with no reply to the sender -- which is exactly the silent-failure shape the
 * 254 cap was introduced to avoid.  Refusing 241 B with E_TOO_LONG is honest;
 * accepting a line that cannot come back is not. */
#define CONSOLE_LINE_MAX 240


/* Answer a `cc` request locally instead of broadcasting it. */
static void answer_cc_local(const char *line)
{
    co_req_t req;
    char     rep[192];
    int      rn;

    co_parse(line, &req);
    if (req.delay_ms > 0) {
        vTaskDelay(pdMS_TO_TICKS(req.delay_ms));
    }
    if (req.drop) {
        return;
    }
    rn = co_run(&req, rep, sizeof(rep));
    if (rn > 0) {
        con_printf("[local] %s", rep);
    }
}

/* mesh 收包任务。
 *
 * T-10 之前收包和下面 50 ms 一次的串口轮询挤在同一个循环里，一次只取一条，
 * 所以串行投递的任务按“每圈一条”排队：root 自己空闲时根本没有圈，回包就压在
 * 队列里出不来（T-10 改前 0/10 单发回包）。现在这条任务阻塞等消息，收到就
 * 打印，立刻回去等，与串口输入互不相干。
 *
 * 整行先拼进 buf 再一次写出：这条任务和 console 任务都会打印，逐段 printf 会
 * 让两行撞在一起，行拼好再交给 UART 驱动就不会。 */
/* ---- S2-10: A/B 双跑配对 -------------------------------------------------
 *
 * S2-09 ran one board at a time (MTT picked the target, that board's MTR was
 * the answer).  S2-10 sends the same task to **both** boards and the answer is
 * the pairing of their two replies:
 *
 *   MTU/MTS/MTC/MCS  -> 广播给 A、B（MTU 里的 source sha 让这里记住 run）
 *   A、B 的 MTR      -> 按 (task, case) 配对；两板 verdict 或 got_sha 不同
 *                       ⇒ RUN_MISMATCH；一板缺席（超时）⇒ ERROR，缺的一边 "-"
 *   配对结果         -> MTX 给 Mac；MTF 给 B 落链（source=5）；MTFR 回执透传
 *
 * 为什么必须有超时：一板死了就永远等不到第二票，而"永远不回答"正是最需要
 * 被记录的那种结果 —— 没有 MTX 的话 Mac 只能记一个空，链上也什么都没有。
 * 2.5 s 是从 MTC 起算（回包各刷新 1.2 s，最多 4.0 s），比 Mac 侧 8 s 的期限短。
 */
#define MT_PAIR_TIMEOUT_MS 2500
#define MT_PAIR_EXTEND_MS  1200
#define MT_PAIR_MAX_MS     4000

static SemaphoreHandle_t s_mt_mtx;
static char     s_mt_run[MT_RUN_HEX + 1];
static int      s_mt_wait;
static uint32_t s_mt_task;
static uint32_t s_mt_case;
static int      s_mt_have_a;
static int      s_mt_have_b;
static char     s_mt_va[16];
static char     s_mt_vb[16];
static char     s_mt_sha_a[65];
static char     s_mt_sha_b[65];
static int64_t  s_mt_deadline_us;
static int64_t  s_mt_started_us;
static char     s_mt_mutate_a;      /* 0 off, '1' bytes, '2' verdict */
static char     s_mt_mutate_b;
static void mt_pair_task(void *arg);
static void mt_note_reply(char uni, const char *line, int len);

static int mt_split(char *buf, char **f, int maxf)
{
    int n = 0;
    char *p = buf;

    f[n++] = p;
    while (*p != '\0') {
        if (*p == '|') {
            *p = '\0';
            if (n >= maxf) {
                return -1;
            }
            f[n++] = p + 1;
        }
        p++;
    }
    return n;
}

static int mt_u32(const char *s, uint32_t *out)
{
    uint32_t v = 0;
    const char *p;

    if (s == NULL || s[0] == '\0') {
        return -1;
    }
    for (p = s; *p; p++) {
        if (*p < '0' || *p > '9') {
            return -1;
        }
        v = v * 10u + (uint32_t)(*p - '0');
    }
    *out = v;
    return 0;
}

static int mt_hex64(const char *s)
{
    int i;

    if (s == NULL || strlen(s) != 64) {
        return 0;
    }
    for (i = 0; i < 64; i++) {
        if (!((s[i] >= '0' && s[i] <= '9') || (s[i] >= 'a' && s[i] <= 'f'))) {
            return 0;
        }
    }
    return 1;
}

/* caller holds s_mt_mtx */
static void mt_clear_locked(void)
{
    s_mt_have_a = 0;
    s_mt_have_b = 0;
    snprintf(s_mt_va, sizeof(s_mt_va), "%s", MT_ABSENT);
    snprintf(s_mt_vb, sizeof(s_mt_vb), "%s", MT_ABSENT);
    snprintf(s_mt_sha_a, sizeof(s_mt_sha_a), "%s", MT_ABSENT);
    snprintf(s_mt_sha_b, sizeof(s_mt_sha_b), "%s", MT_ABSENT);
}
/* MTU 到达：记下这一轮 run（source sha 的前 16 位），并把上一个 case 的配对
 * 清空。run 不在线上的话（例如手工敲 MTU 敲错），后面的 MTF 会被 builder 拒收，
 * 比默默用上一轮的 run 落一条错记录好。 */
static void mt_begin_source(const char *line, int len)
{
    char buf[MT_LINE_MAX + 1];
    char *f[6];
    char run[MT_RUN_HEX + 1];
    int  nf;

    if (len <= 0 || len > MT_LINE_MAX) {
        return;
    }
    memcpy(buf, line, (size_t)len);
    buf[len] = '\0';
    nf = mt_split(buf, f, 6);
    if (strcmp(f[0], "MTU") != 0 || !mt_hex64(f[3]) ||
        (nf != 4 && nf != 5)) {
        return;
    }
    if (nf == 5) {
        /* S2-11 item 4: the Mac names the *dispatch*.  Two dispatches of the
         * same source are two rows; a resend of one dispatch is one row.  The
         * source sha is only the fallback for a packer that does not name it
         * (older packs on the wire). */
        if (!mt_run_ok(f[4])) {
            return;
        }
        memcpy(run, f[4], MT_RUN_HEX);
        run[MT_RUN_HEX] = '\0';
    } else {
        memcpy(run, f[3], MT_RUN_HEX);
        run[MT_RUN_HEX] = '\0';
    }
    xSemaphoreTake(s_mt_mtx, portMAX_DELAY);
    memcpy(s_mt_run, run, sizeof(run));
    s_mt_wait = 0;
    mt_clear_locked();
    xSemaphoreGive(s_mt_mtx);
    con_printf("[mt] run %s", run);
}

/* MTC 到达：这个 (task, case) 就是现在要配的那一对。按 MTC 而不是按 MTR 定
 * "期望"，是因为晚到的回包属于上一轮 —— 它的 (task, case) 会和这一轮相同
 * （同一题的不同写法），只有"谁先宣布"能把它们分开（T-17 学到的：每跑唯一 id）。 */
static void mt_expect_case(const char *line, int len)
{
    char buf[MT_LINE_MAX + 1];
    char *f[7];
    uint32_t tid = 0, cid = 0;
    int64_t  now;
    int      nf;

    if (len <= 0 || len > MT_LINE_MAX) {
        return;
    }
    memcpy(buf, line, (size_t)len);
    buf[len] = '\0';
    nf = mt_split(buf, f, 7);
    if (nf != 5 || strcmp(f[0], "MTC") != 0 || mt_u32(f[1], &tid) != 0 ||
        mt_u32(f[2], &cid) != 0) {
        return;
    }
    now = esp_timer_get_time();
    xSemaphoreTake(s_mt_mtx, portMAX_DELAY);
    s_mt_task = tid;
    s_mt_case = cid;
    s_mt_started_us = now;
    s_mt_deadline_us = now + (int64_t)MT_PAIR_TIMEOUT_MS * 1000;
    s_mt_wait = 1;
    mt_clear_locked();
    xSemaphoreGive(s_mt_mtx);
}

/* MTM|<A|B>|<0|1|2>：测试开关，只动"中间人报给 Mac/链上的那一份"，不动任务内容、
 * 不动板子。1 改 got_sha 的一位（测"同 verdict、不同字节"），2 改 verdict
 * （测"verdict 不同"）。RUN_MISMATCH 注入靠它，回报里写明。 */
static void mt_set_mutate(const char *line, int len)
{
    char buf[MT_LINE_MAX + 1];
    char *f[5];
    int  nf;

    if (len <= 0 || len > MT_LINE_MAX) {
        return;
    }
    memcpy(buf, line, (size_t)len);
    buf[len] = '\0';
    nf = mt_split(buf, f, 5);
    if (nf != 3 || strcmp(f[0], "MTM") != 0 || f[1][0] == '\0' ||
        f[2][0] == '\0') {
        return;
    }
    if (f[1][0] == 'A') {
        s_mt_mutate_a = f[2][0];
    } else if (f[1][0] == 'B') {
        s_mt_mutate_b = f[2][0];
    } else {
        return;
    }
    con_printf("MTM|%c|%c", f[1][0], f[2][0]);
}

/* 1 = 这条 MTB 属于正在等的那个 case，收掉不打印（内容用不上：链上存的是
 * got_sha，Mac 自己算期望的 sha）。别的 MTB 原样打印，留着当证据。 */
static int mt_note_mtb(const char *line, int len)
{
    char buf[MT_LINE_MAX + 1];
    char *f[7];
    uint32_t tid = 0, cid = 0;
    int mine;

    if (len <= 0 || len > MT_LINE_MAX) {
        return 0;
    }
    memcpy(buf, line, (size_t)len);
    buf[len] = '\0';
    if (mt_split(buf, f, 7) != 6 || strcmp(f[0], "MTB") != 0 ||
        mt_u32(f[1], &tid) != 0 || mt_u32(f[2], &cid) != 0) {
        return 0;
    }
    xSemaphoreTake(s_mt_mtx, portMAX_DELAY);
    mine = (s_mt_wait && tid == s_mt_task && cid == s_mt_case);
    xSemaphoreGive(s_mt_mtx);
    return mine;
}




/* 配对完成（或超时）：一句话决胜负，然后发两份。
 * caller holds s_mt_mtx。 */
static void mt_emit_locked(void)
{
    char  final_v[16];
    char  sha[65];
    char  mtx[MT_LINE_MAX + 1];
    char  mtf[MT_LINE_MAX + 1];
    const char *va = s_mt_have_a ? s_mt_va : MT_ABSENT;
    const char *vb = s_mt_have_b ? s_mt_vb : MT_ABSENT;
    const char *ga = s_mt_have_a ? s_mt_sha_a : MT_ABSENT;
    const char *gb = s_mt_have_b ? s_mt_sha_b : MT_ABSENT;
    uint32_t tid = s_mt_task;
    uint32_t cid = s_mt_case;

    if (!s_mt_have_a && !s_mt_have_b) {
        /* 两板都没答：这不是一个结果（mt_check_final 也这么判），链上不留
         * 一条空话，Mac 侧记 no_reply。 */
        s_mt_wait = 0;
        con_printf("[mt] %lu/%lu both silent", (unsigned long)tid,
                   (unsigned long)cid);
        return;
    }
    if (!s_mt_have_a || !s_mt_have_b) {
        snprintf(final_v, sizeof(final_v), "ERROR");
        snprintf(sha, sizeof(sha), "%s", MT_ABSENT);
    } else if (strcmp(va, vb) != 0 || strcmp(ga, gb) != 0) {
        snprintf(final_v, sizeof(final_v), "RUN_MISMATCH");
        snprintf(sha, sizeof(sha), "%s", MT_ABSENT);
    } else {
        snprintf(final_v, sizeof(final_v), "%s", va);
        snprintf(sha, sizeof(sha), "%s", ga);
    }
    s_mt_wait = 0;
    if (mt_build_result(mtx, (int)sizeof(mtx), tid, cid, final_v, va, vb, sha,
                        s_mt_run) < 0 ||
        mt_build_final(mtf, (int)sizeof(mtf), tid, cid, final_v, va, vb, sha,
                       s_mt_run) < 0) {
        con_printf("[mt] %lu/%lu pair dropped: no valid run id (%s)",
                   (unsigned long)tid, (unsigned long)cid,
                   s_mt_run[0] ? s_mt_run : "none");
        return;
    }
    /* 先给 Mac，再给 B：即使 B 掉了，Mac 也已经有这一行的 final/va/vb，
     * 只会缺 bb_seq —— 这正是 unlogged 的含义。 */
    con_line(mtx, (int)strlen(mtx));
    mesh_send_unit('B', mtf, (int)strlen(mtf));
}

/* 一条 MTR：是谁的、是不是正在等的那一对。不是就原样打印（晚到的回包是证据，
 * 不能被当成这一轮的答案 —— T-17 的教训）。 */
static void mt_note_reply(char uni, const char *line, int len)
{
    char buf[MT_LINE_MAX + 1];
    char *f[11];
    uint32_t tid = 0, cid = 0;
    int  nf;

    if (len <= 0 || len > MT_LINE_MAX) {
        con_line(line, len);
        return;
    }
    memcpy(buf, line, (size_t)len);
    buf[len] = '\0';
    nf = mt_split(buf, f, 11);
    if (uni == 0 || nf != 10 || strcmp(f[0], "MTR") != 0 ||
        mt_u32(f[1], &tid) != 0 || mt_u32(f[2], &cid) != 0 ||
        !mt_verdict_ok(f[3]) ||
        (strcmp(f[9], MT_ABSENT) != 0 && !mt_hex64(f[9]))) {
        con_line(line, len);            /* 不是一条能用的回包：原样给出 */
        return;
    }
    xSemaphoreTake(s_mt_mtx, portMAX_DELAY);
    if (!s_mt_wait || tid != s_mt_task || cid != s_mt_case) {
        xSemaphoreGive(s_mt_mtx);
        con_line(line, len);
        return;
    }
    {
        char verdict[16];
        char digest[65];
        int64_t now = esp_timer_get_time();

        snprintf(verdict, sizeof(verdict), "%s", f[3]);
        snprintf(digest, sizeof(digest), "%s", f[9]);
        if ((uni == 'A' ? s_mt_mutate_a : s_mt_mutate_b) == '1' &&
            strcmp(digest, MT_ABSENT) != 0) {
            /* flip one nibble: same verdict, different bytes */
            digest[63] = (digest[63] == '0') ? '1' : '0';
        } else if ((uni == 'A' ? s_mt_mutate_a : s_mt_mutate_b) == '2') {
            snprintf(verdict, sizeof(verdict), "%s",
                     strcmp(verdict, "PASS") == 0 ? "FAIL" : "PASS");
        }
        if (uni == 'A') {
            s_mt_have_a = 1;
            snprintf(s_mt_va, sizeof(s_mt_va), "%s", verdict);
            snprintf(s_mt_sha_a, sizeof(s_mt_sha_a), "%s", digest);
        } else {
            s_mt_have_b = 1;
            snprintf(s_mt_vb, sizeof(s_mt_vb), "%s", verdict);
            snprintf(s_mt_sha_b, sizeof(s_mt_sha_b), "%s", digest);
        }
        if (s_mt_have_a && s_mt_have_b) {
            mt_emit_locked();
        } else {
            int64_t cap = s_mt_started_us + (int64_t)MT_PAIR_MAX_MS * 1000;

            s_mt_deadline_us = now + (int64_t)MT_PAIR_EXTEND_MS * 1000;
            if (s_mt_deadline_us > cap) {
                s_mt_deadline_us = cap;
            }
        }
    }
    xSemaphoreGive(s_mt_mtx);
}

/* 一板缺席的出口：等到期就按"一条回包 + 一条 -"结账，而不是永远等下去。 */
static void mt_pair_task(void *arg)
{
    (void)arg;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(100));
        if (s_mt_mtx == NULL) {
            continue;
        }
        xSemaphoreTake(s_mt_mtx, portMAX_DELAY);
        if (s_mt_wait && esp_timer_get_time() >= s_mt_deadline_us) {
            mt_emit_locked();
        }
        xSemaphoreGive(s_mt_mtx);
    }
}

static void mesh_rx_task(void *arg)
{
    (void)arg;
    char rbuf[256];
    char out[300];
    char uni;


    for (;;) {
        int n = mesh_wait_rx_from(rbuf, sizeof(rbuf) - 1, 100, &uni);
        if (n <= 0) {
            continue;
        }
        rbuf[n] = '\0';
        /* 只打印 S3 回传的 result/feedback，忽略自己广播的 task 回环。
         * S2-03 黑盒车道：BBD/BBA/BBX 是给 Mac 的协议行，必须原样透传 ——
         * 加 "[mesh] " 前缀会让 Mac 的解析器认不出来（S2-03 踩过）。 */
        if (strncmp(rbuf, "BBD|", 4) == 0 || strncmp(rbuf, "BBA|", 4) == 0 ||
            strncmp(rbuf, "BBX|", 4) == 0 || strncmp(rbuf, "BBS|", 4) == 0 ||
            strncmp(rbuf, "E_DUP_CONFLICT|", 15) == 0) {
            /* S2-11: E_DUP_CONFLICT is the Mac's answer for a reused msg_id
             * with other content; it is a protocol line, not a log line, and
             * the Mac must see it or the refusal is silent again. */
            con_line(rbuf, n);      /* one fwrite per line, see con_line() */
        } else if (strncmp(rbuf, "ASS|", 4) == 0) {
            /* Index sync starts at B.  A only has this coordinator as a peer,
             * so the frame has to be re-sent here -- and this is the only path
             * an ASS| can take, because the console refuses them (E_SPOOF). */
            con_line(rbuf, n);
            mesh_send_unit('A', rbuf, n);
        } else if (strncmp(rbuf, "AS2|", 4) == 0) {
            /* The rest of a sync, and only a sync: an upload's AS2 came in on
             * the serial side and went to B.  Relay it to A, applying the
             * one-shot corruption if it is armed. */
            char copy[300];

            if (n < (int)sizeof(copy)) {
                memcpy(copy, rbuf, (size_t)n);
                if (s_corrupt_next) {
                    s_corrupt_next = 0;
                    if (corrupt_fragment(copy, n) > 0) {
                        con_printf("ASC|fired|%d", n);
                    } else {
                        con_printf("ASC|no_payload");
                    }
                }
                mesh_send_unit('A', copy, n);
            }
        } else if (strncmp(rbuf, "ASFR|", 5) == 0) {
            /* S2-07: B's receipt for one final judgement.  Forwarded verbatim:
             * the seq in it is the card's own numbering, so the Mac stores a
             * fact instead of inferring one. */
            final_take(rbuf, n);
        } else if (strncmp(rbuf, "ASR|", 4) == 0) {
            /* A judge's own verdict.  It is not the answer until the other one
             * is in; pair_take() emits the paired line (or an ERROR). */
            pair_take(rbuf, n);
        } else if (strncmp(rbuf, "ASUOK|", 6) == 0 ||
                   strncmp(rbuf, "ASYOK|", 6) == 0 ||
                   strncmp(rbuf, "ASYS|", 5) == 0 ||
                   strncmp(rbuf, "ASL|", 4) == 0 ||
                   strncmp(rbuf, "ASV|", 4) == 0 ||
                   strncmp(rbuf, "ASE|", 4) == 0) {
            con_line(rbuf, n);
        } else if (strncmp(rbuf, "MTR|", 4) == 0) {
            /* S2-10: one board's verdict for one case.  It is not the answer
             * until the other board's is in; mt_note_reply() pairs them. */
            mt_note_reply(uni, rbuf, n);
        } else if (strncmp(rbuf, "MTB|", 4) == 0) {
            /* The got_repr content shards.  Nothing downstream needs the bytes
             * (the chain keeps got_sha, and the Mac hashes its own model's
             * repr), so the case that is being paired is swallowed and any
             * other shard is printed as evidence. */
            if (!mt_note_mtb(rbuf, n)) {
                con_line(rbuf, n);
            }
        } else if (strncmp(rbuf, "MTFR|", 5) == 0) {
            /* S2-10: B's receipt for one recorded result.  Forwarded verbatim:
             * the seq is the card's own numbering, so the Mac stores a fact
             * (S2-07's rule for ASFR, unchanged). */
            con_line(rbuf, n);
        } else if (strncmp(rbuf, "MTT|", 4) == 0) {
            con_line(rbuf, n);
        } else if (strstr(rbuf, "result") || strstr(rbuf, "\"k\":\"r\"")) {
            /* A 对每一帧 BB1 都会回 E_UNKNOWN_TYPE。灌帧时这是 TX 上最大的
             * 放大器（一行进、两行出），所以这类拒收只统计不逐条打印。 */
            if (strstr(rbuf, "E_UNKNOWN_TYPE") != NULL) {
                static int64_t last_us;
                static uint32_t count;
                int64_t now = esp_timer_get_time();

                count++;
                if (now - last_us > 500000) {
                    last_us = now;
                    con_printf("E_REJECT|edge|count=%lu", (unsigned long)count);
                }
            } else {
                int on = snprintf(out, sizeof(out), "[mesh] %s", rbuf);
                if (on > 0 && on < (int)sizeof(out)) {
                    con_line(out, on);
                }
            }
        }
    }
}

/* 串口→mesh 的转发预算。
 *
 * 一条 console 任务同时读串口和打印。灌帧时如果它卡在"发不出去/打印不出"
 * 上，它就不再读串口，Mac 的写也跟着堵死——02:52 与 03:52 两次死机都是这个
 * 签名（板子还在打印 tick，却一个字节都不收）。所以过载时**明确拒收**：
 * 超出预算的帧直接丢，回一行 E_BUSY（每 500 ms 最多一行），由 Mac 重发。
 * 宁可丢一帧，也不能让读串口的那条任务停下来。 */
#define FWD_TOKENS_PER_SEC 8
#define FWD_BURST          12

static int     s_fwd_tokens = FWD_BURST;
static int64_t s_fwd_last_us;
static uint32_t s_fwd_dropped;
static int64_t  s_fwd_busy_log_us;

static int fwd_take(void)
{
    int64_t now = esp_timer_get_time();

    if (s_fwd_last_us == 0) {
        s_fwd_last_us = now;
    }
    int64_t add = (now - s_fwd_last_us) * FWD_TOKENS_PER_SEC / 1000000;

    if (add > 0) {
        s_fwd_tokens += (int)add;
        if (s_fwd_tokens > FWD_BURST) {
            s_fwd_tokens = FWD_BURST;
        }
        s_fwd_last_us = now;
    }
    if (s_fwd_tokens > 0) {
        s_fwd_tokens--;
        return 1;
    }
    s_fwd_dropped++;
    if (now - s_fwd_busy_log_us > 500000) {
        s_fwd_busy_log_us = now;
        con_printf("E_BUSY|serial|dropped=%lu", (unsigned long)s_fwd_dropped);
    }
    return 0;
}

/* ---- S2-05: two judges, one reply --------------------------------------
 *
 * The Mac sends one ASQ + AS1 set; both S3s judge it; two ASR lines come back.
 * Neither of them is a reply the Mac should see: a single judge's PASS is not
 * the answer when the other judge is missing or disagrees.  So the coordinator
 * holds them per request and runs jl_pair(), the same function the host vector
 * test replays, which emits
 *   ASR  when both judges said the same thing,
 *   ASM  when they did not (never a PASS, and with no verdict field at all),
 *   ASR ERROR when one is missing -- a judge that stopped answering is an
 *   error, not a reason to trust the one that did. */
#define PAIR_SLOTS       4
#define PAIR_TIMEOUT_US  2000000

typedef struct {
    int      used;
    uint32_t req, task, case_id;
    int64_t  deadline;
    int      have_a, have_b;
    char     va[8], vb[8];
    uint8_t  sa[32], sb[32];
} pair_t;

static pair_t            s_pair[PAIR_SLOTS];
static SemaphoreHandle_t s_pair_mtx;

/* ---- S2-07: waiting for the card's receipt -----------------------------
 *
 * B answers every ASF with ASFR|<req>|<seq> (or |-) once it has written the
 * record.  The coordinator's job here is narrow and must not grow:
 *   - one slot per request it has sent, so a receipt can be matched by req;
 *   - a deadline, because "no receipt" has to become an answer the Mac can act
 *     on (bb_seq=null, unlogged).  A silence that nobody turns into a line is
 *     exactly the failure this lane exists to remove;
 *   - forward the receipt as it arrived, so the seq the Mac stores is the seq
 *     the card used, not a number the Mac inferred. */
#define FINAL_SLOTS       8
#define FINAL_TIMEOUT_US  3000000
/* ESP-NOW unicast has an 802.11 ACK but no application-level one, and the S2-07
 * smoke run lost one ASF in three: the reply arrived, the receipt did not, and
 * the Mac was told "unlogged" about a judgement the pair had actually made.
 * So the frame is resent while the slot waits.  A repeat is harmless by
 * construction: B records at most one judgement per req and answers a repeat
 * with the seq that already exists -- that is what the dedup table is for. */
#define FINAL_RESEND_US   400000

typedef struct {
    int      used;
    uint32_t req;
    int64_t  deadline;
    int64_t  next_send;
    int      len;
    char     frame[JF_LINE_MAX + 1];
} final_t;

static final_t s_final[FINAL_SLOTS];

/* Arm one request and send its frame the first time.  Re-arming the same req
 * (a retried submission) refreshes the deadline instead of adding a slot. */
static int final_arm(uint32_t req, const char *frame, int len)
{
    int i, spare = -1;

    if (frame == NULL || len <= 0 || len > JF_LINE_MAX) {
        return 0;
    }
    for (i = 0; i < FINAL_SLOTS; i++) {
        if (!s_final[i].used && spare < 0) {
            spare = i;
        }
        if (s_final[i].used && s_final[i].req == req) {
            spare = i;
            break;
        }
    }
    if (spare < 0) {
        return 0;
    }
    {
        final_t *f = &s_final[spare];

        f->used      = 1;
        f->req       = req;
        f->len       = len;
        f->deadline  = esp_timer_get_time() + FINAL_TIMEOUT_US;
        f->next_send = esp_timer_get_time() + FINAL_RESEND_US;
        memcpy(f->frame, frame, (size_t)len);
        f->frame[len] = '\0';
        mesh_send_unit('B', f->frame, f->len);
    }
    return 1;
}

static void final_take(const char *line, int len)
{
    uint32_t req = 0;
    long     seq = -1;
    int      i;

    if (jf_parse_receipt(line, len, &req, &seq) != 0) {
        /* A receipt nobody can read is not a receipt; say so and let the slot
         * time out rather than invent a seq. */
        con_printf("E_FINAL|bad_receipt|%.60s", line);
        return;
    }
    con_line(line, len);
    /* Same lock pair_emit()/pair_task() hold while they touch the tables: this
     * runs on the mesh rx task, and a half-cleared slot is a request that times
     * out after it was answered. */
    if (s_pair_mtx) {
        xSemaphoreTake(s_pair_mtx, portMAX_DELAY);
    }
    for (i = 0; i < FINAL_SLOTS; i++) {
        if (s_final[i].used && s_final[i].req == req) {
            s_final[i].used = 0;
            break;
        }
    }
    if (s_pair_mtx) {
        xSemaphoreGive(s_pair_mtx);
    }
}

static void pair_emit(pair_t *p)
{
    char out[JUDGE_LINE_MAX + 1];
    char fin[JL_FINAL_LEN];
    char f[JF_LINE_MAX + 1];
    int  n = jl_pair(out, (int)sizeof(out), p->req, p->task, p->case_id,
                     p->va, p->sa, p->have_a, p->vb, p->sb, p->have_b);

    if (n > 0) {
        con_line(out, n);
    }
    /* S2-07: the same ruling, on its way to the card.  jl_final_verdict() is
     * what jl_pair() itself is written in terms of, so the ASR/ASM line the
     * Mac sees and the record B writes cannot disagree about the answer. */
    jl_final_verdict(p->va, p->sa, p->have_a, p->vb, p->sb, p->have_b, fin);
    {
        int fn = jf_build_final(f, (int)sizeof(f), p->req, p->task, p->case_id,
                                p->have_a ? p->va : "-",
                                p->have_b ? p->vb : "-", fin,
                                p->have_a ? p->sa : p->sb);

        if (fn > 0 && final_arm(p->req, f, fn)) {
            /* final_arm() put it on the wire and keeps resending until the
             * receipt arrives or the deadline passes. */
        } else {
            /* Nothing was sent, so no record can arrive.  Answer now instead
             * of leaving the Mac to wait out a deadline it cannot see. */
            con_printf("E_FINAL|%lu|%s", (unsigned long)p->req,
                       fn > 0 ? "no_slot" : "build");
            con_printf("ASFR|%lu|-", (unsigned long)p->req);
        }
    }
    p->used = 0;
}

static void pair_take(const char *line, int len)
{
    uint32_t req = 0, task = 0, cid = 0;
    char     v[8];
    uint8_t  sha[32];
    char     judge = 0;
    int      i, idx = -1, spare = -1;
    pair_t  *p;

    if (jl_parse_asr(line, len, &req, &task, &cid, v, sha, &judge) != 0) {
        /* Not an ASR: nothing here may guess what it was.  Say so once -- a
         * dropped reply that nobody mentions is the silent failure this whole
         * lane is supposed to make impossible. */
        con_printf("E_PAIR|bad_asr|%.80s", line);
        return;
    }
    if (s_pair_mtx) {
        xSemaphoreTake(s_pair_mtx, portMAX_DELAY);
    }
    for (i = 0; i < PAIR_SLOTS; i++) {
        if (s_pair[i].used && s_pair[i].req == req &&
            s_pair[i].task == task && s_pair[i].case_id == cid) {
            idx = i;
            break;
        }
        if (!s_pair[i].used && spare < 0) {
            spare = i;
        }
    }
    if (idx < 0) {
        idx = spare;
    }
    if (idx < 0) {
        /* Every slot is waiting for its partner.  This request gets an ERROR
         * rather than a silently dropped reply. */
        char out[JUDGE_LINE_MAX + 1];
        int  n = jl_error_reply(out, (int)sizeof(out), req, task, cid, judge);

        if (n > 0) {
            con_line(out, n);
        }
        if (s_pair_mtx) {
            xSemaphoreGive(s_pair_mtx);
        }
        return;
    }

    p = &s_pair[idx];
    if (!p->used) {
        memset(p, 0, sizeof(*p));
        p->used     = 1;
        p->req      = req;
        p->task     = task;
        p->case_id  = cid;
        p->deadline = esp_timer_get_time() + PAIR_TIMEOUT_US;
    }
    if (judge == 'A') {
        p->have_a = 1;
        memcpy(p->sa, sha, 32);
        snprintf(p->va, sizeof(p->va), "%s", v);
    } else {
        p->have_b = 1;
        memcpy(p->sb, sha, 32);
        snprintf(p->vb, sizeof(p->vb), "%s", v);
    }
    if (p->have_a && p->have_b) {
        pair_emit(p);
    }
    if (s_pair_mtx) {
        xSemaphoreGive(s_pair_mtx);
    }
}

static void pair_task(void *arg)
{
    (void)arg;
    for (;;) {
        int64_t now;
        int     i;

        vTaskDelay(pdMS_TO_TICKS(100));
        now = esp_timer_get_time();
        if (s_pair_mtx) {
            xSemaphoreTake(s_pair_mtx, portMAX_DELAY);
        }
        for (i = 0; i < PAIR_SLOTS; i++) {
            pair_t *p = &s_pair[i];

            if (p->used && now >= p->deadline) {
                con_printf("[pair] req %lu timed out (A=%d B=%d)",
                           (unsigned long)p->req, p->have_a, p->have_b);
                pair_emit(p);
            }
        }
        /* S2-07: a record that never got a receipt stops waiting here.  The Mac
         * gets ASFR|<req>|- and must label that judgement unlogged -- an absent
         * seq is not a seq of 0 (L02).  Until then, the frame is resent every
         * FINAL_RESEND_US: a lost unicast is repaired by a repeat, and B's
         * dedup table makes the repeat cost nothing but the write it already
         * did. */
        for (i = 0; i < FINAL_SLOTS; i++) {
            final_t *f = &s_final[i];

            if (!f->used) {
                continue;
            }
            if (now >= f->deadline) {
                con_printf("ASFR|%lu|-", (unsigned long)f->req);
                f->used = 0;
            } else if (now >= f->next_send) {
                f->next_send = now + FINAL_RESEND_US;
                mesh_send_unit('B', f->frame, f->len);
            }
        }
        if (s_pair_mtx) {
            xSemaphoreGive(s_pair_mtx);
        }
    }
}

/* Flip one base64 character in an AS2 line's payload.
 *
 * This is the S2-05 test hook for "A must refuse a sync whose bytes do not
 * match the digest".  It is applied only to a fragment B originated and only
 * on the coordinator's way to A, so neither board's library is touched and the
 * Mac's upload path is unchanged.  Returns the new length, or -1. */
static int corrupt_fragment(char *line, int len)
{
    int i, bar = 0, payload = -1;

    for (i = 0; i < len; i++) {
        if (line[i] == '|') {
            if (++bar == 4) {
                payload = i + 1;
                break;
            }
        }
    }
    if (payload < 0 || payload >= len) {
        return -1;
    }
    for (i = payload; i < len; i++) {
        char c = line[i];

        if (c == '\n') {
            break;
        }
        if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
            (c >= '0' && c <= '9') || c == '+' || c == '/') {
            line[i] = (c == 'A') ? 'B' : 'A';
            return len;
        }
    }
    return -1;
}

/* Serial side of the judge lane.  Each frame goes to exactly the board that
 * may act on it: uploads to B, judging to both, sync commands to B. */
static void route_judge_line(const char *line, int len)
{
    if (strncmp(line, "ASU|", 4) == 0 || strncmp(line, "AS2|", 4) == 0) {
        if (fwd_take()) {
            mesh_send_unit('B', line, len);
        }
    } else if (strncmp(line, "ASQ|", 4) == 0 || strncmp(line, "AS1|", 4) == 0) {
        if (fwd_take()) {
            mesh_send_unit('A', line, len);
            mesh_send_unit('B', line, len);
        }
    } else if (strncmp(line, "ASL|", 4) == 0 || strncmp(line, "ASJ|", 4) == 0) {
        mesh_send_unit('A', line, len);
        mesh_send_unit('B', line, len);
    } else if (strncmp(line, "ASY|", 4) == 0 || strncmp(line, "ASV|", 4) == 0) {
        if (fwd_take()) {
            mesh_send_unit('B', line, len);
        }
    } else if (strncmp(line, "ASC|", 4) == 0) {
        if (strncmp(line, "ASC|corrupt", 11) == 0) {
            s_corrupt_next = 1;
            con_printf("ASC|armed");
        } else {
            con_printf("E_ROUTE|%s", line);
        }
    } else {
        con_printf("E_ROUTE|%s", line);
    }
}

/* 串口 JSON 问答控制台：读一行 JSON 问题，AI 回答。 */

/* S2-06 hang triage: is the console still reading?
 *
 * Both hangs (02:52, 03:52) looked the same from the Mac: the board kept
 * printing, but not one byte it received was ever read, and a reset pulse did
 * not help.  This counter separates the two explanations without asking the
 * user to unplug anything:
 *   bytes climbs                     -> the firmware reads; the fault is not here
 *   pend pinned at its cap, bytes flat -> data arrives, nobody drains it (task stuck)
 *   pend 0 and bytes flat while the Mac's writes succeed
 *                                    -> nothing reaches the chip: USB-UART bridge
 *                                       or macOS driver, not the firmware */
static volatile uint32_t s_rx_bytes;
static volatile uint32_t s_rx_pend_max;

static void rx_watch_task(void *arg)
{
    (void)arg;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(5000));
        size_t pend = 0;

        uart_get_buffered_data_len(UART_NUM_0, &pend);
        if ((uint32_t)pend > s_rx_pend_max) {
            s_rx_pend_max = (uint32_t)pend;
        }
        con_printf("[RX] bytes=%lu pend=%u pend_max=%lu up=%llus",
                   (unsigned long)s_rx_bytes, (unsigned)pend,
                   (unsigned long)s_rx_pend_max,
                   (unsigned long long)(esp_timer_get_time() / 1000000));
    }
}

static void ai_console_task(void *arg)
{
    char line[256];
    int len = 0;
    int overflow = 0;   /* this line ran past CONSOLE_LINE_MAX */
    char answer[256];

    con_printf("\n[AI console ready] 输入 JSON 问题回车提交。例: {\"tone\":0.9,\"noise\":0.1,\"energy\":0.5}\n\n");

    while (1) {
        /* mesh 收包已由 mesh_rx_task 负责（它阻塞等消息）；这里只读串口。 */
        int c = getchar();
        if (c == EOF) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }
        s_rx_bytes++;   /* S2-06 triage counter: see rx_watch_task() */
        char ch = (char)c;
        if (ch == '\n' || ch == '\r') {
            if (overflow) {
                /* 10-07 F1: a 129 B line lost its '{' and ran anyway, and a
                 * 151 B line had its tail answered as an AI question.  A line
                 * that does not fit is refused whole and nothing is executed:
                 * half a request is not a request (schema P2). */
                con_printf("{\"kind\":\"result\",\"status\":\"rejected\","
                       "\"error\":{\"code\":\"E_TOO_LONG\"},\"from\":\"coordinator\","
                       "\"to\":\"sender\",\"limit\":%d}", CONSOLE_LINE_MAX);
                overflow = 0;
                len = 0;
            } else if (len > 0) {
                line[len] = '\0';
                if (jf_console_spoof(line, len)) {
                    /* S2-07 (ruling 5): a final judgement may only come from
                     * this board's own pairing logic.  Accepting one from the
                     * Mac would put a record in the chain that no pair of
                     * judges ever produced -- and the chain is the evidence.
                     * Same treatment as a console ASS| in S2-05. */
                    con_printf("E_SPOOF|serial|ASF|%s", line);
                } else if (strncmp(line, "ASS|", 4) == 0) {
                    /* Index-sync frames may only come from B over ESP-NOW.
                     * A has exactly one peer (this coordinator), so a line
                     * arriving on the console and forwarded onwards would let
                     * the Mac pose as B and feed A a fake index -- ruling ⑤
                     * would then be a promise with nothing behind it.
                     * Drop it, say so, and keep the existing index intact. */
                    con_printf("E_SPOOF|serial|ASS|%s", line);
                } else if (strncmp(line, "MTT|", 4) == 0 && len == 5 &&
                           (line[4] == 'A' || line[4] == 'B' ||
                            line[4] == 'X')) {
                    /* S2-09/S2-10: pick the unit the MT* frames go to.  'X' is
                     * both boards (S2-10's double run) and is the default.
                     * Answered so the Mac never has to assume it took effect
                     * (L02: a missing answer is not "it worked"). */
                    s_mt_target = line[4];
                    con_printf("MTT|%c", s_mt_target);
                } else if (mt_console_spoof(line, len)) {
                    /* S2-10: MTF/MTFR/MTR/MTB/MTX can only come from this
                     * board's own pairing logic or from a board that ran the
                     * case.  A copy arriving on the Mac's serial port would put
                     * a result on the card that no pair of boards produced --
                     * the same reasoning S2-05 used for ASS and S2-07 for ASF. */
                    con_printf("E_SPOOF|serial|MT|%s", line);
                } else if (strncmp(line, "MTM|", 4) == 0) {
                    /* Test switch for the RUN_MISMATCH injection; it changes
                     * only what the coordinator reports, never the task. */
                    mt_set_mutate(line, len);
                } else if (strncmp(line, "MTU|", 4) == 0) {
                    /* The source header also carries the run id (source sha),
                     * which is what the chain record is keyed by. */
                    mt_begin_source(line, len);
                    if (fwd_take()) {
                        if (s_mt_target == 'X') {
                            mesh_broadcast(line, len);
                        } else {
                            mesh_send_unit(s_mt_target, line, len);
                        }
                    }
                } else if (strncmp(line, "MTC|", 4) == 0) {
                    /* The case header starts the pairing window: from here the
                     * next MTR from each board is this case's answer. */
                    mt_expect_case(line, len);
                    if (fwd_take()) {
                        if (s_mt_target == 'X') {
                            mesh_broadcast(line, len);
                        } else {
                            mesh_send_unit(s_mt_target, line, len);
                        }
                    }
                } else if (strncmp(line, "MTS|", 4) == 0 ||
                           strncmp(line, "MCS|", 4) == 0) {
                    /* Shards.  MCS is not "MT*" -- a filter on "MT" alone
                     * dropped every case shard and let it fall into the AI
                     * branch (S2-09 observed exactly that). */
                    if (fwd_take()) {
                        if (s_mt_target == 'X') {
                            mesh_broadcast(line, len);
                        } else {
                            mesh_send_unit(s_mt_target, line, len);
                        }
                    }
                } else if (strncmp(line, "MT", 2) == 0) {
                    /* An MT* frame nobody here understands is refused rather
                     * than forwarded: a frame with no meaning is not a frame. */
                    con_printf("E_REJECT|serial|MT|%s", line);
                } else if (strncmp(line, "BB1|", 4) == 0 || strncmp(line, "BBQ|", 4) == 0) {
                    /* Only B has the black-box lane; sending these to both
                     * boards made A answer each frame with E_UNKNOWN_TYPE. */
                    if (fwd_take()) {
                        mesh_send_unit('B', line, len);
                    }
                } else if (strncmp(line, "AS", 2) == 0) {
                    /* S2-05 judge lane: see route_judge_line().  The console
                     * has already eaten the LF that ended the line, and the
                     * judge protocol defines a frame as ending with LF, so it
                     * goes back on here.  Without this every ASU/ASQ frame
                     * reached the board with no terminator and was refused --
                     * while ASL/ASY still worked, because those handlers only
                     * compare a prefix. */
                    line[len] = '\n';
                    line[len + 1] = '\0';
                    route_judge_line(line, len + 1);
                } else if (strstr(line, "\"t\":\"cc\"")) {
                    if (strstr(line, "\"to\":\"coordinator\"")) {
                        answer_cc_local(line);
                    } else {
                        con_printf("[route] cc -> mesh broadcast: %s", line);
                        mesh_broadcast(line, len);
                    }
                } else if (strstr(line, "task_type")) {
                    /* harness task：带 task_type 的一行，转发给两块 S3 执行 */
                    con_printf("[route] task -> mesh broadcast: %s", line);
                    mesh_broadcast(line, len);
                } else {
                    con_printf("Q: %s", line);
                    con_printf("A: %s\n", json_ai_ask(line, answer, sizeof(answer)));
                }
                len = 0;
            }
        } else if (ch == 0x08 || ch == 0x7f) {
            if (len > 0) {
                len--;
            }
        } else if (len < CONSOLE_LINE_MAX) {
            line[len++] = ch;
        } else {
            overflow = 1;   /* keep draining to the newline, but run nothing */
        }
    }
}

void app_main(void)
{
    /* Serialise every producer on this UART before the first line is printed:
     * see con_line().  esp_log_set_vprintf() covers ESP_LOG; plain printf()
     * goes straight to stdout, so the console task calls con_printf().  Line
     * buffering is what makes one printf() == one write: with the default
     * buffering the C library flushes mid-line, and a dump fragment then gets
     * cut in half by an unrelated REC line (S2-06 measured exactly that). */
    s_out_mtx = xSemaphoreCreateMutex();
    setvbuf(stdout, NULL, _IOLBF, 0);
    esp_log_set_vprintf(con_vprintf);
    /* S2-05: the two judges' replies arrive on different tasks; the table
     * that pairs them needs one lock, taken before the first frame can land. */
    s_pair_mtx = xSemaphoreCreateMutex();
    /* S2-10: the pairing table is written by the RX task (MTR/MTB), declared by
     * the console task (MTU/MTC) and timed out by mt_pair_task, so it needs its
     * own lock -- taken before the first board can answer. */
    s_mt_mtx = xSemaphoreCreateMutex();
    if (s_mt_mtx != NULL) {
        xTaskCreatePinnedToCore(mt_pair_task, "mt_pair", 3072, NULL, 5, NULL, 1);
    }

    ESP_LOGI(TAG, "ternary-hud: 三进制 Lorenz 混沌计算单元启动");

    esp_err_t err = lcd_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "LCD 初始化失败: %s", esp_err_to_name(err));
        return;
    }

    gfx_init(lcd_fb(), LCD_W, LCD_H);
    speaker_init();
    breath_led_init();
    mesh_init(true);   /* 中间人 = mesh root */

    /* Capture whole request lines (10-07 F1).  The default console polls the
     * 128-byte UART FIFO from a task that sleeps 50 ms, so a burst lost its
     * head; the driver buffers 4 KB and hands out every byte in order. */
    esp_err_t uerr = uart_driver_install(CONFIG_ESP_CONSOLE_UART_NUM, 4096, 0, 0, NULL, 0);
    if (uerr == ESP_OK) {
        uart_vfs_dev_use_driver(CONFIG_ESP_CONSOLE_UART_NUM);
        ESP_LOGI(TAG, "console rx: 4096 B ring buffer");
    } else {
        ESP_LOGW(TAG, "console rx driver not installed (%s); long lines may lose bytes",
                 esp_err_to_name(uerr));
    }

    xTaskCreatePinnedToCore(ai_console_task, "ai_console", 4096, NULL, 5, NULL, 1);

    /* 收包任务独立于 console：console 只在有人打字时才有圈，回包不能等它。
     * 放在 console 之后只是为了不改变启动顺序里已有的打印次序。 */
    xTaskCreatePinnedToCore(mesh_rx_task, "mesh_rx", 4096, NULL, 5, NULL, 0);

    /* S2-05: a reply with only one judge must not wait forever.  One line of
     * code per 100 ms turns the missing half into an ERROR. */
    xTaskCreatePinnedToCore(pair_task, "pair", 4096, NULL, 4, NULL, 1);

    /* S2-06: one [RX] line every 5 s, so the next hang can be split into
     * "firmware stopped reading" vs "no bytes reached the chip". */
    xTaskCreatePinnedToCore(rx_watch_task, "rx_watch", 4096, NULL, 4, NULL, 0);

    boot_anim_run();
    cosmos_run();
}
