"""Build docs/report/VeriClaim_Final_Report.pdf from the Markdown source.

Usage (system Python with the `markdown` package, and Google Chrome):
    python3 docs/report/build_report.py
Report-only figures are produced beforehand by docs/report/make_figures.py.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown
from PIL import Image

HERE = Path(__file__).resolve().parent
SRC, HTML, PDF = HERE / "VeriClaim_Final_Report.md", HERE / "VeriClaim_Final_Report.html", HERE / "VeriClaim_Final_Report.pdf"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
ACCENT = "#5f7a2e"
JPEG_Q = 90
MAX_W = 1800  # px; about 270 dpi at the full text width of an A4 page

FOOT = """
  @top-left { content: "VeriClaim — Final technical report"; font: 7.5pt 'Helvetica Neue', Arial, sans-serif; color: #8a8a8a; }
  @top-right { content: "Admins7 · HackShield 2026"; font: 7.5pt 'Helvetica Neue', Arial, sans-serif; color: #8a8a8a; }
  @bottom-right { content: counter(page) " / " counter(pages); font: 7.5pt 'Helvetica Neue', Arial, sans-serif; color: #6b6b6b; }
"""

CSS = f"""
@page {{ size: A4; margin: 21mm 19mm 19mm 19mm; {FOOT} }}
@page :first {{ @top-left {{ content: none; }} @top-right {{ content: none; }} @bottom-right {{ content: none; }} }}
html {{ font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; font-size: 9.5pt; color: #1d1d1d; line-height: 1.5; }}
body {{ margin: 0; }}
h2 {{ font-size: 16pt; font-weight: 600; color: #111; margin: 0 0 4pt; padding-top: 2pt; break-before: page; break-after: avoid; }}
h2 + p.lead, h2 + .lead {{ margin-top: 0; }}
h2::after {{ content: ""; display: block; width: 100%; height: 0.8pt; background: #1d1d1d; margin-top: 5pt; }}
h2 .num, h3 .num {{ color: {ACCENT}; margin-right: 7pt; font-weight: 600; }}
h2.keep {{ break-before: auto; margin-top: 18pt; }}
h3 {{ font-size: 11pt; font-weight: 600; color: #1d1d1d; margin: 15pt 0 5pt; break-after: avoid; }}
h4 {{ font-size: 9.5pt; font-weight: 600; margin: 10pt 0 3pt; color: #333; break-after: avoid; }}
p {{ margin: 0 0 6.5pt; }}
p.lead {{ font-size: 10.3pt; color: #333; margin: 8pt 0 10pt; }}
ul, ol {{ margin: 0 0 7pt; padding-left: 15pt; }} li {{ margin-bottom: 2.5pt; }}
code {{ font-family: Menlo, Consolas, monospace; font-size: 8.2pt; color: #333; }}
strong {{ font-weight: 600; color: #111; }}
table {{ border-collapse: collapse; width: 100%; margin: 7pt 0 3pt; font-size: 8.4pt; break-inside: avoid; border: 0.8pt solid #555; }}
th {{ text-align: left; font-weight: 600; background: #eceee6; border: 0.6pt solid #555; border-bottom: 1pt solid #333; padding: 4pt 5pt; vertical-align: bottom; }}
td {{ border: 0.5pt solid #9b9b9b; padding: 3.3pt 5pt; vertical-align: top; }}
tbody tr:nth-child(even) td {{ background: #fafaf8; }}
.tcap {{ font-size: 8.2pt; color: #4a4a4a; margin: 3pt 0 12pt; }}
.tcap b, figcaption b {{ color: #1d1d1d; }}
figure {{ margin: 9pt 0 12pt; break-inside: avoid; }}
figure img {{ display: block; margin: 0 auto; max-width: 100%; max-height: 205mm; width: auto; height: auto; border: 0.5pt solid #cfcfcf; }}
figure.plain img {{ border: none; }}
figure.short img {{ max-height: 120mm; }}
figure.compact img {{ max-height: 80mm; }}
figcaption {{ font-size: 8.2pt; color: #4a4a4a; margin-top: 5pt; line-height: 1.4; }}
.pair {{ display: grid; grid-template-columns: 1fr 1fr; gap: 6mm; break-inside: avoid; align-items: start; }}
.pair figure {{ margin: 6pt 0; }}
.diagram {{ break-inside: avoid; }}
figure.diagram img {{ border: none; max-height: 200mm; height: auto; object-fit: contain; }}
.note {{ border-left: 2pt solid {ACCENT}; background: #f5f6f1; padding: 6pt 9pt; margin: 8pt 0 10pt; font-size: 9pt; break-inside: avoid; }}
.note p:last-child {{ margin-bottom: 0; }}
.kpi {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 5mm; margin: 10pt 0 12pt; break-inside: avoid; }}
.kpi div {{ border-top: 1.2pt solid #1d1d1d; padding-top: 5pt; font-size: 8.2pt; color: #4a4a4a; line-height: 1.35; }}
.kpi b {{ display: block; font-size: 17pt; font-weight: 600; color: #111; margin-bottom: 2pt; }}
.cover {{ height: 252mm; position: relative; }}
.cover .logo {{ width: 28mm; height: auto; display: block; }}
.cover .kicker {{ margin-top: 70mm; font-size: 9pt; letter-spacing: 1.6pt; text-transform: uppercase; color: {ACCENT}; font-weight: 600; }}
.cover-title {{ font-size: 40pt; font-weight: 600; letter-spacing: -0.6pt; color: #111; margin-top: 4pt; }}
.cover-sub {{ font-size: 13.5pt; color: #3a3a3a; margin-top: 2pt; max-width: 135mm; }}
.cover-rule {{ width: 100%; height: 0.8pt; background: #1d1d1d; margin: 16mm 0 6mm; }}
.cover-meta {{ width: 100%; font-size: 9.5pt; border: none; }}
.cover-meta tr td {{ background: none !important; }}
.cover-meta td {{ border: none; padding: 2.5pt 0; width: 50%; }}
.cover-meta tr:last-child td {{ border: none; }}
.cover-meta .k {{ display: block; color: #777; font-size: 7.8pt; text-transform: uppercase; letter-spacing: 0.8pt; }}
.cover-foot {{ position: absolute; bottom: 0; left: 0; right: 0; font-size: 8pt; color: #777; border-top: 0.4pt solid #ccc; padding-top: 5pt; }}
.front h2 {{ font-size: 13pt; }}
.toclist {{ list-style: none; padding: 0; margin: 4pt 0 0; columns: 2; column-gap: 10mm; font-size: 9.5pt; line-height: 1.85; }}
.toclist .n {{ color: {ACCENT}; display: inline-block; width: 18pt; font-weight: 600; }}
.lof {{ list-style: none; padding: 0; font-size: 8.3pt; line-height: 1.5; }}
.lof li {{ margin-bottom: 1.8pt; }} .lof .n {{ display: inline-block; width: 52pt; color: #333; font-weight: 600; }}
"""


def number_headings(body: str) -> str:
    """Wrap a leading section number ("4." / "4.2") in a span for the accent colour."""
    return re.sub(r"<(h[23])([^>]*)>(\d+(?:\.\d+)?\.?)\s+", lambda m: f"<{m[1]}{m[2]}><span class='num'>{m[3]}</span>", body)


def lists(body: str) -> str:
    figs = re.findall(r"<figcaption><b>(Figure [^<]+?)\.</b>\s*([^<.]+)", body)
    tabs = re.findall(r"<p class=\"tcap\"><b>(Table [^<]+?)\.</b>\s*([^<.]+)", body)
    lof = "".join(f"<li><span class='n'>{html.escape(n)}</span>{t.strip()}</li>" for n, t in figs)
    lot = "".join(f"<li><span class='n'>{html.escape(n)}</span>{t.strip()}</li>" for n, t in tabs)
    return body.replace("<p>[[LIST_OF_FIGURES]]</p>", f"<ul class='lof'>{lof}</ul>").replace(
        "<p>[[LIST_OF_TABLES]]</p>", f"<ul class='lof'>{lot}</ul>")


def build() -> None:
    md = SRC.read_text(encoding="utf-8")
    if "{{" in md:
        sys.exit("unfilled placeholder in the Markdown source")
    body = markdown.markdown(md, extensions=["tables", "md_in_html", "attr_list"])
    body = lists(number_headings(body))
    tmp = Path(tempfile.mkdtemp(prefix="vc-report-"))
    for i, src in enumerate(sorted(set(re.findall(r'src="([^"]+)"', body)))):
        path = HERE / src
        if not path.is_file():
            sys.exit(f"missing image: {src}")
        im = Image.open(path)
        if im.width > MAX_W:  # print copy only: originals are never modified; aspect ratio preserved
            im = im.resize((MAX_W, round(im.height * MAX_W / im.width)), Image.LANCZOS)
        out = tmp / f"{i:03d}_{path.stem}.jpg"
        im.convert("RGB").save(out, quality=JPEG_Q, subsampling=0)  # 4:4:4 keeps text edges sharp
        body = body.replace(f'src="{src}"', f'src="{out.as_uri()}"')
    HTML.write_text(f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>VeriClaim Final Report</title>"
                    f"<style>{CSS}</style></head><body>{body}</body></html>", encoding="utf-8")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--allow-file-access-from-files",
                    f"--print-to-pdf={PDF}", HTML.as_uri()], check=True, capture_output=True, timeout=300)
    HTML.unlink()
    shutil.rmtree(tmp, ignore_errors=True)
    print(PDF, PDF.stat().st_size, "bytes")


if __name__ == "__main__":
    build()
