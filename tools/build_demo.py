"""Build a static demonstration from the bundled Alpine fixture only."""

from pathlib import Path

from packready.report import render
from packready.scanner import sample

INTRO = """
<section class="demo" aria-label="Try PackReady">
  <div class="shell">
    <div>
      <h1>Would this field guide work offline?</h1>
      <p>Explore a sample scan. Select the missing map to find both notes that need it.
      This demo never reads your files.</p>
    </div>
    <nav aria-label="Get PackReady">
      <a href="https://pypi.org/project/packready/">Install with Python</a>
      <a href="https://github.com/Foxy9795/packready/releases/latest">Windows download</a>
      <a href="https://github.com/Foxy9795/packready/blob/main/docs/integrations.md">Add to CI</a>
    </nav>
  </div>
</section>
"""

STYLE = """
.demo { background: var(--tint); color: var(--ink); border-bottom: 1px solid var(--line); }
.demo .shell { display:flex; align-items:center; justify-content:space-between;
               flex-wrap:wrap; gap:16px; padding:22px 0; }
.demo h1 { font-size:clamp(22px,3vw,30px); line-height:1.15; letter-spacing:-.03em; margin:0; }
.demo p { max-width:62ch; font-size:15px; line-height:1.45; margin:6px 0 0; }
.demo nav { display:flex; flex-wrap:wrap; align-items:center; gap:8px 16px; }
.demo a { font-size:14px; font-weight:700; padding:10px 0; color:var(--primary); }
.demo a:first-child { color:var(--on-primary); background:var(--primary); padding:11px 15px;
                      border-radius:8px; text-decoration:none; }
@media print { .demo {display:none} }
"""


def build():
    report = sample()
    if len(report["files"]) != 9 or report["summary"]["blockers"] != 4:
        raise ValueError("Review the bundled sample before publishing an updated demo.")
    page = render(report).decode()
    if page.count("</header>") != 1 or page.count("</style>") != 1:
        raise ValueError("Unexpected report layout.")
    page = page.replace("</style>", STYLE + "</style>", 1)
    page = page.replace("</header>", "</header>" + INTRO, 1)
    return page.replace("<title>", '<meta name="description" content="Try PackReady in your browser. '
                        'Trace missing images and broken links in a sample offline field guide.">\n  <title>', 1)


if __name__ == "__main__":
    target = Path("output/demo/index.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build(), encoding="utf-8")
