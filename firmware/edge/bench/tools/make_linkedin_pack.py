#!/usr/bin/env python3
"""Build a LinkedIn-ready pack from the report: plain-text post, PNG figures,
and a 4:5 carousel PDF (LinkedIn 'document' post). Chrome headless only.
Output: docs/linkedin/ready/"""
import os, re, subprocess, shutil, tempfile, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/linkedin/ready"
FIGS = ROOT / "docs/report/figs"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
W, H = 1080, 1350

POST = """Two ESP32-S3 boards. Cross-wired UART at 2 Mbaud. One Lorenz flow each.

We coupled them for an hour at g = 0.50, swapping 16-byte state frames about 2,200 times a second. 8.0 million frames later, the distance between the two states sat at 1.2e-05, the float32 floor, and the last quarter was 0.56x the first. No drift. If anything it got tighter.

The interesting part wasn't the coupling. Three of our own numbers lied first:

• A "31 ms" peer lag that was really 455 µs. The field was sampled by the reporter, the very task that stalls the engine. 68x wrong, in the direction that makes the system look worse than it is.

• "98.5% delivery" that wasn't wire loss. Per-quarter rates were flat, and every sequence skip lined up with one log burst that overflowed the UART ring. The wire was clean; the reporter was the dropper.

• A topology we had read as one-way. It's mutual. A one-way rig only ever copies the driver, which would have made the headline claim unfalsifiable.

And the part I have to say out loud: host-side USB capture dropped about half of that hour. Not a buffer problem. The laptop slept on battery, and the ESP32-S3 console drops what it can't hand over while the host is suspended. Both boards lost the identical interval, with no reset and no error line.

The residual is continuous across every gap, but unobserved time isn't evidence. "Locked for 60 minutes" is a sentence I can't write yet. "Locked whenever observed" is the one I can.

Build the watchdog before the result. It found the bugs. The hardware was fine.

Swipe for the figures → (7-page report and the one-hour data pack are reproducible; ask and I'll share.)

#embedded #ESP32 #chaos #dynamicalsystems #measurement #reproducibility
"""

SLIDES = [
 ("cover", None, "Two boards. One hour.", "The coupling worked. Three of our own metrics lied first.", "ESP32-S3 × 2 · UART 2 Mbaud · Lorenz coupling"),
 ("stat", None, "1.2e-05", "residual between the two states after 8.0 M frames, the float32 floor.\nLast quarter = 0.56× the first. No drift.", "g = 0.50 · ~2,200 frames/s"),
 ("fig", "fig3_resid.svg", "An hour of residual, with the holes drawn to scale", "Shaded bands are time nobody observed.", ""),
 ("fig", "fig1_timing.svg", "Lie #1: “31 ms” lag", "Real exchange period: 455 µs. The reporter sampled the field and stalled the engine it measures. 68× wrong.", ""),
 ("text", None, "Lie #2: “98.5% delivery”", "Per-quarter rates were flat. Every sequence skip lined up with one log burst overflowing the UART ring.\n\nThe wire was clean. The reporter was the dropper.", ""),
 ("fig", "fig2_slice.svg", "Lie #3: “one-way coupling”", "It is mutual. A one-way rig only copies the driver, so the headline claim would be unfalsifiable.", ""),
 ("stat", None, "~49%", "of the hour never reached the host.\nThe laptop slept on battery; both boards lost the same interval. Unobserved time isn’t evidence.", "“Locked whenever observed” ≠ “locked for 60 minutes”"),
 ("text", None, "Build the watchdog before the result.", "It found the bugs.\nThe hardware was fine.", "Full 7-page report + reproducible data pack available."),
]

CSS = f"""
@page {{ size:{W}px {H}px; margin:0 }}
*{{box-sizing:border-box;margin:0}}
body{{font-family:-apple-system,Helvetica,Arial,sans-serif;color:#14202b}}
.s{{width:{W}px;height:{H}px;padding:90px 80px;display:flex;flex-direction:column;
   justify-content:center;gap:36px;page-break-after:always;background:#fff;position:relative;overflow:hidden}}
.s.cover,.s.stat{{background:#0f2a3f;color:#fff}}
.n{{position:absolute;right:60px;bottom:44px;font-size:26px;opacity:.5}}
h1{{font-size:96px;line-height:1.05;letter-spacing:-2px}}
.stat h1{{font-size:190px;color:#ffb347}}
h2{{font-size:62px;line-height:1.12}}
p{{font-size:44px;line-height:1.35;white-space:pre-line}}
.cap{{font-size:32px;opacity:.65}}
.s img{{width:920px;border:1px solid #d8dee4;background:#fff}}
"""

def slide_html(i, s):
    kind, fig, head, body, cap = s
    tag = "h1" if kind in ("cover", "stat") else "h2"
    img = f'<img src="{FIGS/fig}">' if fig else ""
    return (f'<section class="s {kind}"><{tag}>{head}</{tag}>{img}<p>{body}</p>'
            + (f'<div class="cap">{cap}</div>' if cap else "")
            + f'<div class="n">{i}/{len(SLIDES)}</div></section>')

def chrome(*args):
    r = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                        "--virtual-time-budget=5000", *args], capture_output=True, text=True)
    target = next(a.split("=", 1)[1] for a in args if a.startswith(("--print-to-pdf=", "--screenshot=")))
    if not os.path.exists(target) or os.path.getsize(target) == 0:
        raise SystemExit(f"chrome failed rc={r.returncode}: {r.stderr[-800:]}")

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    assert len(POST) <= 3000, len(POST)
    (OUT / "post.txt").write_text(POST, encoding="utf-8")
    tmp = pathlib.Path(tempfile.mkdtemp())
    html = tmp / "c.html"
    html.write_text("<!doctype html><meta charset=utf-8><style>" + CSS + "</style>"
        + "".join(slide_html(i + 1, s) for i, s in enumerate(SLIDES)), encoding="utf-8")
    chrome("--no-pdf-header-footer", f"--print-to-pdf={OUT/'carousel.pdf'}", html.as_uri())
    for svg in FIGS.glob("*.svg"):   # PNG at 2x for single-image posts
        m = re.search(r'width="(\d+)" height="(\d+)"', svg.read_text())
        w, h = map(int, m.groups())
        page = tmp / (svg.stem + ".html")
        page.write_text(f'<body style="margin:0"><img src="{svg}" width={w} height={h} style="display:block">')
        chrome(f"--window-size={w},{h}", "--force-device-scale-factor=2",
               f"--screenshot={OUT/(svg.stem+'.png')}", page.as_uri())
    shutil.rmtree(tmp)
    print("post.txt chars:", len(POST)); print(*sorted(p.name for p in OUT.iterdir()), sep="\n")

if __name__ == "__main__":
    main()
