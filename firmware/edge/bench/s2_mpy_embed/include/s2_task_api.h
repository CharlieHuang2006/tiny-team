#ifndef S2_TASK_API_H
#define S2_TASK_API_H

/* Public surface of the S2-09 on-board runner (MicroPython task lane).
 *
 * Only the mpy builds have this component, so bench_main.c declares these as
 * weak symbols and calls them only when they are non-NULL: the other builds
 * (matrix, judge-only, coordinator) link unchanged.
 *
 * Wire and verdicts: 框架.md §2–§4.  The black-box and judge lanes keep
 * running untouched; this lane owns no card, no radio, and no flash.
 */

typedef void (*s2_task_emit_fn)(const char *line, int len);

/* Where MTR/MTB lines go.  bench_main passes a mesh_broadcast wrapper. */
void s2_task_set_emit(s2_task_emit_fn fn);

/* Allocate the PSRAM buffers and start the runner task.  0 = ok.
 * Emits one "MPYBOOT|..." line so a boot log proves the lane is alive. */
int s2_task_start(void);

/* Feed one console/mesh line.  Returns 1 if it was an MT* frame (handled or
 * refused), 0 if it belongs to another lane. */
int s2_task_feed(const char *line, int len);

/* The banner (empty until s2_task_start runs). */
const char *s2_task_boot_banner(void);

#endif /* S2_TASK_API_H */
