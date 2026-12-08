/*
 * watch_esp -- the M1 lane: feed the watcher from the engine loop.
 *
 * The engines are pinned at priority 6 and never block, so anything that is to
 * run at all must sit above them.  The watcher is pinned to core 0 at priority
 * 7, like the USB lane; unlike the USB lane it never touches the file system or
 * a driver, so it can drain a ring and go back to sleep.
 *
 * Two rings, one per engine, each single-producer/single-consumer: engine L and
 * engine R are separate tasks and must not share a head index.
 */
#pragma once

#ifdef __cplusplus
extern "C" {
#endif

/* Allocate the rings and start the watcher task.  Must be called before the
 * engine tasks are created, or the engines will starve it. */
int watch_esp_start(void);

/* Which unit this board is ('A'/'B'), set once at boot.  The ledger records
 * carry it so a stick that has seen both boards can still tell their events
 * apart; nothing in the watcher itself reads it back. */
void watch_esp_set_unit(char u);

/* Called from the engine loop, once per symbol.  Lock-free and non-blocking:
 * if the ring is full the sample is dropped and counted, never waited on. */
void watch_esp_push(int eng, float x, float y, float z);

long watch_esp_ring_drops(int eng);

#ifdef __cplusplus
}
#endif
