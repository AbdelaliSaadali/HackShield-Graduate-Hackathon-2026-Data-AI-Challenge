"""Build docs/report/VeriClaim_Final_Report.pdf from the Markdown source.

Usage (system Python with the `markdown` package, and Google Chrome):
    python3 docs/report/build_report.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
SRC, HTML, PDF = HERE / "VeriClaim_Final_Report.md", HERE / "VeriClaim_Final_Report.html", HERE / "VeriClaim_Final_Report.pdf"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

CSS = """
@page { size: A4; margin: 20mm 19mm 20mm 19mm;
  @bottom-left { content: "VeriClaim · Admins7 · HackShield Graduate Hackathon 2026"; font: 7.5pt 'Helvetica Neue', Arial, sans-serif; color: #6b6b6b; }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 7.5pt 'Helvetica Neue', Arial, sans-serif; color: #6b6b6b; } }
@page :first { @bottom-left { content: none; } @bottom-right { content: none; } }
html { font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; font-size: 9.6pt; color: #1c1c1c; line-height: 1.45; }
body { margin: 0; }
h2 { font-size: 15pt; font-weight: 600; color: #111; margin: 0 0 8pt; padding-bottom: 4pt; border-bottom: 1.2pt solid #5f7a2e;
     break-before: page; break-after: avoid; }
h3 { font-size: 11pt; font-weight: 600; color: #222; margin: 14pt 0 5pt; break-after: avoid; }
h3::before { content: ""; display: inline-block; width: 3pt; height: 9pt; background: #5f7a2e; margin-right: 6pt; vertical-align: -1pt; }
p { margin: 0 0 6pt; text-align: left; }
ul, ol { margin: 0 0 6pt 0; padding-left: 15pt; } li { margin-bottom: 2pt; }
code { font-family: Menlo, Consolas, monospace; font-size: 8.3pt; color: #333; }
strong { font-weight: 600; color: #111; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 4pt; font-size: 8.4pt; break-inside: avoid; }
th { text-align: left; font-weight: 600; border-top: 1pt solid #333; border-bottom: 0.6pt solid #333; padding: 3.5pt 5pt; background: #f1f3ec; }
td { border-bottom: 0.4pt solid #cfcfcf; padding: 3pt 5pt; vertical-align: top; }
tr:last-child td { border-bottom: 1pt solid #333; }
.tcap, figcaption { font-size: 8.2pt; color: #444; margin: 3pt 0 10pt; }
figure { margin: 8pt 0 10pt; break-inside: avoid; text-align: center; }
figure img { max-width: 100%; max-height: 222mm; width: auto; height: auto; border: 0.4pt solid #c8c8c8; }
figure.wide img { border: none; }
figcaption { text-align: left; }
.cover { height: 250mm; position: relative; }
.cover .logo { width: 30mm; height: auto; display: block; margin-top: 6mm; }
.cover-title { font-size: 38pt; font-weight: 600; letter-spacing: -0.5pt; color: #111; margin-top: 62mm; }
.cover-sub { font-size: 13pt; color: #444; margin-top: 4pt; }
.cover-rule { width: 40mm; height: 2pt; background: #5f7a2e; margin: 14mm 0 8mm; }
.cover-meta { width: auto; font-size: 10pt; break-inside: avoid; }
.cover-meta td { border: none; padding: 2.5pt 18pt 2.5pt 0; }
.cover-meta td:first-child { color: #6b6b6b; }
.cover-meta tr:last-child td { border: none; }
.toc h2 { break-before: page; }
.toc ol { list-style: none; padding-left: 0; font-size: 10.5pt; line-height: 1.9; }
"""


def build() -> None:
    md = SRC.read_text(encoding="utf-8")
    if "{{" in md:
        sys.exit("unfilled placeholder in the Markdown source")
    body = markdown.markdown(md, extensions=["tables", "md_in_html"])
    body = re.sub(r"<ol>\s*<li>1\.", "<ol><li>1.", body)
    HTML.write_text(f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>VeriClaim Final Report</title>"
                    f"<style>{CSS}</style></head><body>{body}</body></html>", encoding="utf-8")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", "--allow-file-access-from-files",
                    f"--print-to-pdf={PDF}", HTML.as_uri()], check=True, capture_output=True, timeout=180)
    print(PDF, PDF.stat().st_size, "bytes")


if __name__ == "__main__":
    build()
