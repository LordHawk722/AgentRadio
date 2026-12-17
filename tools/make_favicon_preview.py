"""开发工具：把 favicon 设计比赛的结果生成 SVG 文件 + 浏览器对比页。

输入：workflow 输出文件路径（含 result.ranked）
输出：static/icons/icon-N.svg + static/icons/preview.html
"""
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "static" / "icons"

CARD_TPL = """    <div class="card">
      <div class="score">{score}</div>
      <div class="icons">
        <div class="sz"><img src="icon-{i}.svg" width="16" height="16"><img src="icon-{i}.svg" width="32" height="32"><img src="icon-{i}.svg" width="64" height="64"></div>
        <div class="sz dark"><img src="icon-{i}.svg" width="16" height="16"><img src="icon-{i}.svg" width="32" height="32"><img src="icon-{i}.svg" width="64" height="64"></div>
      </div>
      <div class="name">#{i} {name}</div>
      <div class="concept">{concept}</div>
      <div class="comment">{comment}</div>
    </div>"""

PAGE_TPL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Favicon 候选对比 · HamAgent</title>
<style>
body { font-family: system-ui, "Segoe UI", "Microsoft YaHei", sans-serif; background:#f7f8fa; color:#191919; margin:0; padding:24px; }
h1 { font-size:18px; } .sub { color:#666; font-size:12.5px; margin:6px 0 20px; }
.grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(280px, 1fr)); gap:16px; }
.card { background:#fff; border:1px solid rgba(11,11,11,.1); border-radius:12px; padding:16px; position:relative; box-shadow:0 1px 3px rgba(11,11,11,.05); }
.score { position:absolute; top:12px; right:14px; background:#257de0; color:#fff; border-radius:999px; font-size:12px; font-weight:700; padding:2px 9px; }
.icons { display:flex; gap:14px; margin-bottom:12px; }
.sz { display:flex; flex-direction:column; gap:10px; align-items:center; padding:10px; border-radius:8px; border:1px solid #eee; }
.sz.dark { background:#2b2f36; border-color:#2b2f36; }
.sz img { image-rendering:auto; }
.name { font-weight:600; font-size:14px; }
.concept { color:#666; font-size:12px; margin:4px 0 8px; }
.comment { color:#888; font-size:11.5px; line-height:1.5; }
.howto { margin-top:20px; color:#666; font-size:12.5px; }
</style>
</head>
<body>
<h1>Favicon 候选（评审已按 16px 实际渲染像素格打分）</h1>
<div class="sub">每张卡片左侧 = 浅色背景效果，右侧 = 深色标签页效果；三档尺寸 16 / 32 / 64 px。<br>看中哪个，把编号告诉 Claude（如"用 #1"），立刻装到标签页上。</div>
<div class="grid">
{cards}
</div>
</body>
</html>
"""


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else None
    if not src:
        print("用法: python tools/make_favicon_preview.py <workflow输出文件.json>")
        sys.exit(1)
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    ranked = data["result"]["ranked"]
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    cards = []
    for i, item in enumerate(ranked, 1):
        svg = html.unescape(item["svg"])
        # 修正常见的转义残留
        svg = svg.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&amp;", "&")
        (ICON_DIR / f"icon-{i}.svg").write_text(svg, encoding="utf-8")
        cards.append(CARD_TPL.format(
            i=i, score=item.get("score"), name=item.get("name"),
            concept=item.get("concept"), comment=item.get("comment"),
        ))
    (ICON_DIR / "preview.html").write_text(
        PAGE_TPL.replace("{cards}", "\n".join(cards)), encoding="utf-8")
    print(f"已生成 {len(ranked)} 个候选图标 + 对比页")
    print(f"浏览器打开: http://127.0.0.1:8000/static/icons/preview.html")


if __name__ == "__main__":
    main()
