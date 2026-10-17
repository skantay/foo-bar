"""Извлекает дословный текст пунктов НПА из HTML zakon.uchet.kz (зеркало ИПС «Әділет») со ссылками-якорями."""
import html
import re
import sys

DOCS = {
    "231": {
        "html": "z_V1900019680.html",
        "code": "V1900019680",
        "title": "Правила осуществления кассовых операций и операций по инкассации банкнот, монет и ценностей "
                 "(утв. постановлением Правления НБРК от 29.11.2019 № 231)",
    },
    "14": {
        "html": "z_V2000020075.html",
        "code": "V2000020075",
        "title": "Правила организации охраны и устройства помещений банков второго уровня "
                 "(утв. постановлением Правления НБРК от 24.02.2020 № 14)",
    },
}


def paragraphs(path):
    raw = open(path, encoding="utf-8", errors="ignore").read()
    # пропускаем оглавление и пункты самого постановления, начинаем с заголовка главы 1 Правил
    body_start = re.search(r"<h\d[^>]*>\s*Глава 1\.", raw).start()
    out = []
    anchor = None
    # <font> — примечания ИЗПИ (о приостановлении пунктов); у приостановленных пунктов <p> бывает без id
    for m in re.finditer(r"<(p|h\d|font)([^>]*)>(.*?)</\1>", raw[body_start:], re.S):
        ids = re.findall(r'(?:id|name)="(z\d+)"', m.group(2) + m.group(3))
        anchor = ids[0] if ids else anchor
        text = html.unescape(re.sub(r"<[^>]+>", "", m.group(3)))
        text = re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()
        if text:
            out.append((anchor, text, m.group(1).startswith("h")))
    return out


def clause(paras, num):
    start = next(i for i, (_, t, _) in enumerate(paras) if re.match(rf"{re.escape(num)}\. ", t))
    # примечание о приостановлении стоит перед пунктом — подтягиваем его
    while start > 0 and (paras[start - 1][1].startswith("Примечание") or "приостановлен" in paras[start - 1][1]):
        start -= 1
    block = [paras[start]]
    seen_clause = bool(re.match(rf"{re.escape(num)}\. ", block[0][1]))
    for zid, t, is_header in paras[start + 1:]:
        is_clause = bool(re.match(r"\d+(-\d+)?\. ", t))
        if is_header or t.startswith("Примечание") or (is_clause and seen_clause):
            break
        seen_clause = seen_clause or is_clause
        block.append((zid, t, is_header))
    return block


def render(doc_key, num, src_dir):
    d = DOCS[doc_key]
    block = clause(paragraphs(f"{src_dir}/{d['html']}"), num)
    anchor = block[0][0]
    # якоря zNNN совпадают с ИПС «Әділет» (проверено вручную на V1900019680#z104 → п.19)
    lines = [f"**{d['title']}, пункт {num}**",
             f"https://adilet.zan.kz/rus/docs/{d['code']}#{anchor}",
             ""]
    lines += [f"> {t}" for _, t, _ in block]
    return "\n".join(lines)


if __name__ == "__main__":
    src_dir = sys.argv[1]
    for ref in sys.argv[2:]:  # формат: 231:19  14:16
        doc_key, num = ref.split(":")
        print(render(doc_key, num, src_dir))
        print("\n---\n")
