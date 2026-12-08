"""bb_forward -- turn new heartbeat lines into wire frames (dry run only).

The one thing this has to get right is *not sending the same line twice* and
*not skipping one*, across restarts.  So the state is a byte offset plus the
SHA-256 of the bytes before it:

  * if the file is shorter than the offset, or the prefix hash no longer
    matches, the file was rotated, edited or replaced.  That is an error, not
    something to paper over: restarting from 0 would duplicate history, and
    starting from the end would silently drop it.
  * the offset only ever moves past complete lines.  A line half-written by
    the writer at the moment we read is left for the next pass and forwarded
    exactly once.

It writes frames to a local file (``--out``) plus a shadow entry per message
(``--shadow``).  It never opens a serial port: this ticket is the Mac half
only.  ``--live`` therefore exits with a message instead of pretending.
"""
import argparse
import hashlib
import json
import os
import sys
import time

import bb_model as M

DEFAULT_STATE = "bb_forward.state.json"

SRC_FOR_PREFIX = (
    ("[", M.SRC_HEARTBEAT),          # heartbeat lines start with [time][role]
)


class RotationError(RuntimeError):
    """The source file is not the one the state refers to."""


def load_state(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            st = json.load(f)
    except FileNotFoundError:
        return dict(offset=0, prefix_sha256=hashlib.sha256(b"").hexdigest(),
                    next_msg_id=1)
    for k in ("offset", "prefix_sha256", "next_msg_id"):
        if k not in st:
            raise ValueError("state file %s has no %r" % (path, k))
    return st


def save_state(path: str, st: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def check_prefix(data: bytes, st: dict) -> None:
    off = int(st["offset"])
    if off > len(data):
        raise RotationError("file is %d bytes, state says %d: truncated or replaced"
                            % (len(data), off))
    got = hashlib.sha256(data[:off]).hexdigest()
    if got != st["prefix_sha256"]:
        raise RotationError("the first %d bytes changed since the last run "
                            "(prefix hash %s, state says %s)"
                            % (off, got[:16], st["prefix_sha256"][:16]))


def complete_lines(data: bytes, st: dict):
    """-> (lines, new_offset).  Only whole lines; a partial tail waits."""
    off = int(st["offset"])
    chunk = data[off:]
    cut = chunk.rfind(b"\n")
    if cut < 0:
        return [], off
    body = chunk[:cut + 1]
    lines = [ln for ln in body.split(b"\n")[:-1]]
    return lines, off + len(body)


def source_for(line: bytes) -> int:
    for prefix, src in SRC_FOR_PREFIX:
        if line.startswith(prefix.encode()):
            return src
    return M.SRC_HEARTBEAT


def forward_once(heartbeat: str, state_path: str, out_path: str,
                 shadow_path: str, now_ms=None, limit=None) -> dict:
    """One pass.  Returns a summary; writes frames/shadow/state as side effects."""
    st = load_state(state_path)
    with open(heartbeat, "rb") as f:
        data = f.read()
    check_prefix(data, st)

    lines, new_off = complete_lines(data, st)
    if limit is not None:
        lines = lines[:limit]

    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    nframes = 0
    nmsgs = 0
    skipped = 0
    consumed = 0
    with open(out_path, "ab") as fo, open(shadow_path, "a", encoding="utf-8") as fs:
        for line in lines:
            consumed += len(line) + 1      # the newline that terminated it
            if not line.strip():
                skipped += 1
                continue
            msg_id = int(st["next_msg_id"])
            src = source_for(line)
            frames = M.frames_for_payload(msg_id, now_ms, src, M.KIND_LINE, line)
            fo.write(b"".join(frames))
            fo.flush()
            fs.write(json.dumps(dict(msg_id=msg_id, src=src, kind=M.KIND_LINE,
                                     t_host=now_ms,
                                     sha256=hashlib.sha256(line).hexdigest()),
                                sort_keys=True) + "\n")
            fs.flush()
            st["next_msg_id"] = msg_id + 1
            nframes += len(frames)
            nmsgs += 1

    # The offset moves by exactly the bytes that were handled -- including the
    # empty lines, which are consumed but not sent -- so a --limit pass cannot
    # skip anything on the next run.
    new_off = int(st["offset"]) + consumed
    st["offset"] = new_off
    st["prefix_sha256"] = hashlib.sha256(data[:new_off]).hexdigest()
    save_state(state_path, st)
    return dict(lines=len(lines), messages=nmsgs, frames=nframes,
                skipped=skipped, offset=new_off, next_msg_id=st["next_msg_id"],
                bytes_pending=len(data) - new_off)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="heartbeat -> wire frames (dry run)")
    ap.add_argument("--heartbeat", required=True, help="00-状态/心跳.md")
    ap.add_argument("--state", default=DEFAULT_STATE)
    ap.add_argument("--out", default="bb_frames.bin",
                    help="where the frames go (binary, one line per fragment)")
    ap.add_argument("--shadow", default="bb_shadow.jsonl")
    ap.add_argument("--dry-run", action="store_true",
                    help="required: this ticket has no serial port")
    ap.add_argument("--limit", type=int, default=None,
                    help="handle at most N complete lines this pass")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if not args.dry_run:
        # Not implemented on purpose: opening a port here would be the first
        # thing on this Mac writing to the harness that the firmware tests use.
        print("live mode is not part of this ticket; pass --dry-run", file=sys.stderr)
        return 2

    try:
        s = forward_once(args.heartbeat, args.state, args.out, args.shadow,
                         limit=args.limit)
    except RotationError as e:
        print("REFUSING: %s" % e, file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(s, sort_keys=True))
    else:
        print("lines %d  messages %d  frames %d  skipped %d  offset %d  "
              "pending %d B" % (s["lines"], s["messages"], s["frames"],
                                s["skipped"], s["offset"], s["bytes_pending"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


