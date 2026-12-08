#!/usr/bin/env python3
"""make_report_figs -- the three figures that go in the PDF report.

Dependency-free on purpose: matplotlib is not installed in the IDF python env and
this box has no TeX.  Everything is emitted as plain SVG, which Chrome renders
exactly and which stays diffable in git (a PNG would not).

    fig1_timing.svg   where the 455 us comes from -- one exchange period, drawn
    fig2_resid.svg    the run, with the capture holes shaded at their real widths
    fig3_sweep.svg    board vs host threshold, log scale

Usage:
    python3 make_report_figs.py [outdir]
"""

import os
import sys

ACCENT = "#b03030"
INK = "#1a1a1a"
GREY = "#8a8a8a"
FAINT = "#d8d8d8"
BAND = "#f2f2f2"
FG = 'font-family="Helvetica, Arial, sans-serif"'

# Laid out at 980 px, printed at ~200 mm (≈756 px): everything is scaled to ~0.77 on
# paper.  Rather than re-tune every coordinate, all label sizes are lifted once here
# so annotations land at ~6-7 pt in the PDF instead of ~5 pt.
PRINT_SCALE = 1.10


def hdr(w, h):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}">\n'
        f'<rect width="{w}" height="{h}" fill="#ffffff"/>\n'
    )


def txt(x, y, s, size=11, fill=INK, anchor="start", weight="normal"):
    # '<' in body text ("resid < 1e-3") is legal prose but illegal XML; escape here
    # so no caller has to remember.
    s = str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    size = size * PRINT_SCALE
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" {FG} font-size="{size}" fill="{fill}" '
        f'text-anchor="{anchor}" font-weight="{weight}">{s}</text>\n'
    )


def line(x1, y1, x2, y2, stroke=INK, w=1.0, dash=None, cap="butt"):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
        f'stroke="{stroke}" stroke-width="{w}" stroke-linecap="{cap}"{d}/>\n'
    )


def rect(x, y, w, h, fill="none", stroke="none", sw=1.0, rx=0, dash=None, op=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    o = f' opacity="{op}"' if op else ""
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
        f'rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}{o}/>\n'
    )


def circ(x, y, r, fill=INK, stroke="none", sw=1.0):
    return (
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.2f}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{sw}"/>\n'
    )


# ---------------------------------------------------------------- figure 1

def fig_timing():
    """One exchange period, to scale in microseconds.

    The point of the drawing: 80 us of the 455 us period is wire, the other 375 us
    is integration time.  The peer is therefore always ~455 us (83 steps) old -- a
    number every run must publish, not optimise away.
    """
    W, H = 980, 514
    x0, x1 = 168.0, 944.0
    tmax = 1200.0          # us shown
    P = 455.0              # measured mean inter-frame interval, us
    FW = 80.0              # frame on the wire, us (16 B = 160 bits @ 2 Mbaud)

    def X(t):
        return x0 + t / tmax * (x1 - x0)

    s = hdr(W, H)
    s += txt(x0, 28, "One exchange period, to scale", 15, INK, weight="bold")
    s += txt(x0, 46, "one 16-byte frame every 455 µs, measured; the peer is held "
                     "constant between frames (zero-order hold)", 11.5, GREY)

    lanes = [(78, "board A · engine L"), (140, "wire  A.TX → B.RX"),
             (202, "board B · engine L"), (264, "wire  B.TX → A.RX")]
    for y, lab in lanes:
        s += rect(x0, y - 17, x1 - x0, 34, fill=BAND)
        s += txt(x0 - 10, y + 4, lab, 11.5, INK, anchor="end")

    for lane_y in (78, 202):
        t = 0.0
        while t <= tmax:
            s += line(X(t), lane_y + 8, X(t), lane_y + 14, GREY, 1.0)
            t += 27.25
        s += txt(x0 + 4, lane_y - 6, "dt = 0.01 t.u. ≈ 5.45 µs/step", 9.5, GREY)

    for t in (0.0, P, 2 * P):
        if t + FW <= tmax:
            s += rect(X(t), 140 - 13, X(t + FW) - X(t), 26, fill=INK, rx=3, op="0.82")
    for t in (110.0, 110.0 + P, 110.0 + 2 * P):
        if t + FW <= tmax:
            s += rect(X(t), 264 - 13, X(t + FW) - X(t), 26, fill=INK, rx=3, op="0.82")
    s += txt(X(4), 163, "80 µs", 9.5, INK)

    for t in (0.0, P, 2 * P):
        s += line(X(t), 95, X(t), 126, INK, 1.2, dash="3,2", cap="round")
    s += txt(X(0) + 5, 110, "publish()", 9.5, INK)
    s += txt(X(P) + 5, 110, "publish()", 9.5, INK)

    # zero-order hold at B: the peer value steps at the END of each A->B frame
    base = 356.0
    s += line(x0, base, x1, base, FAINT, 1.0)
    s += txt(x0 - 10, base - 26, "peer value held by B", 11.5, INK, anchor="end")
    ys = [base, base - 12, base - 24, base - 12, base]
    seg = [0.0, FW, FW + P, FW + 2 * P, min(FW + 3 * P, tmax)]
    pts = []
    for i in range(4):
        pts.append((X(seg[i]), ys[i]))
        pts.append((X(seg[i + 1]), ys[i]))
    d = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    s += f'<path d="{d}" fill="none" stroke="{ACCENT}" stroke-width="1.6"/>\n'
    for i, seg_t in enumerate(seg[1:4]):
        if seg_t < tmax:
            s += line(X(seg_t), base - 24, X(seg_t), base + 6, ACCENT, 0.7, dash="2,3")

    yb = 400
    s += line(X(0), yb, X(P), yb, INK, 1.0)
    s += line(X(0), yb - 5, X(0), yb + 5, INK, 1.0)
    s += line(X(P), yb - 5, X(P), yb + 5, INK, 1.0)
    s += txt((X(0) + X(P)) / 2, yb - 9,
             "455 µs measured mean inter-frame  =  83 engine steps  =  0.83 model time units",
             10.5, ACCENT, anchor="middle")

    ay = 440
    s += line(x0, ay, x1, ay, INK, 1.0)
    for t in range(0, 1200, 200):
        s += line(X(t), ay, X(t), ay + 5, INK, 1.0)
        s += txt(X(t), ay + 18, str(t), 9.5, GREY, anchor="middle")
    s += txt(x1, ay + 18, "µs", 9.5, GREY, anchor="end")

    for i, t in enumerate([
        "Wire time is 18 % of the period; the other 82 % is integration time between frames.",
        "That gap — not the baud rate — sets the peer's age. Doubling the baud would shrink",
        "80 µs and leave the 375 µs untouched.",
    ]):
        s += txt(x0, 478 + 13 * i, t, 10.5, GREY)

    s += "</svg>\n"
    return s


# ---------------------------------------------------------------- figure 2

def fig_resid(csv_path):
    """resid against on-board time, with the capture holes at their real width.

    The holes are the point.  Drawn as white gaps they cannot be mistaken for
    'we were watching all along' -- which is the whole reason this figure exists.
    """
    import csv as _csv

    rows = []
    with open(csv_path) as f:
        for r in _csv.DictReader(f):
            if r["kind"] == "pair" and r["resid"]:
                rows.append((float(r["t_s"]), float(r["resid"])))

    W, H = 980, 430
    x0, x1 = 84.0, 944.0
    y0, y1 = 64.0, 358.0
    tmin, tmax = 0.0, 3600.0
    lo, hi = 1e-6, 1e-1

    def X(t):
        return x0 + (t - tmin) / (tmax - tmin) * (x1 - x0)

    def Y(v):
        import math
        v = max(v, lo * 1.001)
        f = (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))
        return y1 - f * (y1 - y0)

    s = hdr(W, H)
    s += txt(x0, 26, "resid = |L_A − L_B| over one hour, g = 0.50", 15, INK, weight="bold")
    s += txt(x0, 44, "222 samples, 100 % of them locked. Shaded regions are time the "
                     "capture did not observe — the boards kept running.", 11, GREY)

    # y grid
    import math
    for e in range(-6, 0):
        v = 10.0 ** e
        y = Y(v)
        s += line(x0, y, x1, y, FAINT, 0.8)
        s += txt(x0 - 8, y + 4, f"1e{e}", 9.5, GREY, anchor="end")

    # capture holes: consecutive samples more than 60 s apart
    holes = [(rows[i][0], rows[i + 1][0]) for i in range(len(rows) - 1)
             if rows[i + 1][0] - rows[i][0] > 60]
    for a, b in holes:
        s += rect(X(a), y0, X(b) - X(a), y1 - y0, fill="#fbf3f3", stroke=ACCENT,
                  sw=0.7, dash="3,3")
    for i, (a, b) in enumerate(holes):
        mins = (b - a) / 60.0
        # stagger: three holes in one hour would otherwise overprint each other
        s += txt((X(a) + X(b)) / 2, y1 - 10 - (i % 2) * 14, f"{mins:.1f} min",
                 9.5, ACCENT, anchor="middle")

    # lock threshold
    yt = Y(1e-3)
    s += line(x0, yt, x1, yt, GREY, 1.0, dash="5,3")
    s += txt(x1 - 4, yt - 6, "lock threshold: resid < 1e−3", 9.5, GREY, anchor="end")

    # median, by the same convention as long_report.py (lower median), and the
    # number is quoted in the caption instead of on the line -- at this level the
    # data sits on top of the median, so an in-plot label would be unreadable.
    vals = sorted(r[1] for r in rows)
    med = vals[len(vals) // 2]
    ym = Y(med)
    s += line(x0, ym, x1, ym, ACCENT, 0.9, dash="1,3")

    # the series -- broken at every hole.  A single unbroken polyline would draw a
    # line through time nobody observed, which is the exact mistake this report
    # spends a section on.
    runs, cur = [], [rows[0]]
    for prev, nxt in zip(rows, rows[1:]):
        if nxt[0] - prev[0] > 60:
            runs.append(cur)
            cur = [nxt]
        else:
            cur.append(nxt)
    runs.append(cur)
    for run in runs:
        if len(run) > 1:
            d = "M " + " L ".join(f"{X(t):.1f},{Y(v):.1f}" for t, v in run)
            s += (f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="0.8" '
                  f'opacity="0.45"/>\n')
    for t, v in rows:
        s += circ(X(t), Y(v), 1.5, INK)

    # axes
    s += line(x0, y0, x0, y1, INK, 1.0)
    s += line(x0, y1, x1, y1, INK, 1.0)
    for t in range(0, 3601, 600):
        s += line(X(t), y1, X(t), y1 + 5, INK, 1.0)
        s += txt(X(t), y1 + 18, f"{t//60} min", 9.5, GREY, anchor="middle")
    s += txt(x0 - 44, (y0 + y1) / 2, "resid", 10.5, GREY, anchor="middle")

    s += txt(x0, 396, f"Flat, not decaying: the manifold is stable, so there is nothing "
                      f"to converge. Median {med:.3e} (dotted). Last quarter is 0.56× "
                      f"the first.", 10.5, GREY)
    s += txt(x0, 412, "Each hole ends on the same decade it began (7.0e−06 before the "
                      "18 min gap, 1.5e−05 after) — the boards never reset.", 10.5, GREY)
    s += "</svg>\n"
    return s


# ---------------------------------------------------------------- figure 3

def fig_sweep():
    """Where the transition is: board measurements and the host model that has to agree.

    The host curve is not a prediction -- it is a regression.  If these two lines
    ever separate, the topology story in the report is wrong.
    """
    import math

    board = [(0.00, 3.218e+01), (0.10, 2.575e+01), (0.25, 9.772e-06),
             (0.50, 1.195e-05), (1.00, 1.379e-05)]
    host = [(0.10, 2.104e+01), (0.15, 0.0), (0.20, 2.073e-05),
            (0.25, 1.379e-05), (0.30, 0.0), (0.50, 4.046e-06)]

    W, H = 780, 410
    x0, x1 = 96.0, 716.0
    y0, y1 = 74.0, 318.0
    lo, hi = 1e-6, 1e2
    floor = 1.2e-6

    def X(g):
        return x0 + g / 1.05 * (x1 - x0)

    def Y(v):
        v = max(v, floor)
        f = (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))
        return y1 - f * (y1 - y0)

    s = hdr(W, H)
    s += txt(x0, 28, "Conditional Lyapunov slice: locked or not, board vs host", 15, INK,
             weight="bold")
    s += txt(x0, 46, "Both lose at g = 0.10 and both are locked by g = 0.25. Same "
                     "topology, same zero-order hold.", 11, GREY)

    for e in range(-6, 3):
        y = Y(10.0 ** e)
        s += line(x0, y, x1, y, FAINT, 0.8)
        s += txt(x0 - 8, y + 4, f"1e{e}", 9.0, GREY, anchor="end")

    yt = Y(1e-3)
    s += line(x0, yt, x1, yt, GREY, 1.0, dash="5,3")
    s += txt(x1 - 4, yt - 6, "locked below here", 9.5, GREY, anchor="end")

    # the unresolved bracket
    s += rect(X(0.10), y0, X(0.25) - X(0.10), y1 - y0, fill="#fbf3f3", stroke=ACCENT,
              sw=0.7, dash="3,3")
    s += txt((X(0.10) + X(0.25)) / 2, y0 + 14, "board bracket", 9.5, ACCENT,
             anchor="middle")

    d = "M " + " L ".join(f"{X(g):.1f},{Y(v):.1f}" for g, v in board)
    s += f'<path d="{d}" fill="none" stroke="{INK}" stroke-width="1.4"/>\n'
    for g, v in board:
        s += circ(X(g), Y(v), 3.2, INK)

    locked_host = [(g, v) for g, v in host if v > 0]
    d = "M " + " L ".join(f"{X(g):.1f},{Y(v):.1f}" for g, v in locked_host)
    s += f'<path d="{d}" fill="none" stroke="{ACCENT}" stroke-width="1.2" stroke-dasharray="4,2"/>\n'
    for g, v in host:
        if v > 0:
            s += circ(X(g), Y(v), 3.0, "none", ACCENT, 1.3)
        else:
            s += circ(X(g), Y(floor), 3.0, "none", ACCENT, 1.3)
            s += txt(X(g), Y(floor) - 8, "0", 8.5, ACCENT, anchor="middle")

    s += txt(x1 - 4, y0 + 12, "● board, both boards reflashed per point", 9.5, INK,
             anchor="end")
    s += txt(x1 - 4, y0 + 27, "○ host model, mutual + ZOH 80 steps, dt 0.01", 9.5,
             ACCENT, anchor="end")

    s += line(x0, y0, x0, y1, INK, 1.0)
    s += line(x0, y1, x1, y1, INK, 1.0)
    for g in (0.0, 0.25, 0.50, 0.75, 1.00):
        s += line(X(g), y1, X(g), y1 + 5, INK, 1.0)
        s += txt(X(g), y1 + 18, f"{g:.2f}", 9.5, GREY, anchor="middle")
    s += txt((x0 + x1) / 2, y1 + 36, "coupling gain g", 10.5, GREY, anchor="middle")
    s += txt(x0 - 60, (y0 + y1) / 2, "resid", 10.5, GREY, anchor="middle")

    s += txt(x0, 368, "A host 0 means the two float32 states became bit-identical — "
                      "a stronger statement than 'small residual'.", 10.5, GREY)
    s += "</svg>\n"
    return s


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "."
    csvp = sys.argv[2] if len(sys.argv) > 2 else "trace_A.csv"
    os.makedirs(out, exist_ok=True)
    for name, body in (
        ("fig1_timing.svg", fig_timing()),
        ("fig2_slice.svg", fig_sweep()),
        ("fig3_resid.svg", fig_resid(csvp)),
    ):
        p = os.path.join(out, name)
        open(p, "w").write(body)
        print("wrote", p, len(body), "bytes")
