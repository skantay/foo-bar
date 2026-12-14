"""Поиск по тексту акта с якорями adilet: python3 tools/law_grep.py docs/law/src/z_V1900019680.html "регэксп"."""
import html, re, sys
path, pattern = sys.argv[1], sys.argv[2]
raw = open(path, encoding="utf-8", errors="ignore").read()
anchor = None
for m in re.finditer(r"<(p|h\d|font)([^>]*)>(.*?)</\1>", raw, re.S):
    ids = re.findall(r'(?:id|name)="(z\d+)"', m.group(2) + m.group(3))
    anchor = ids[0] if ids else anchor
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m.group(3))).replace("\xa0", " ")).strip()
    if t and re.search(pattern, t, re.I):
        print(f"[{anchor}] {t[:700]}\n")
