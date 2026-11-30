#!/usr/bin/env python3
"""Разбирает каталоги ESPA из assets/docs (присланы АТЕ) в data/espa-extra.json.

FN, FNS, FNF (espa-promgamma-fn-fns-fnf.pdf, стр. 11–90): по каждой странице кривых — типоразмер, серии,
диапазон мощностей из заголовка, максимум подачи в таблице и строки моделей «подача → напор».
Слова берутся с координатами (pdftotext -bbox): часть таблиц свёрстана с разрывами чисел и «призрачными»
колонками соседних таблиц. Строка, не прошедшая проверку формы кривой, сохраняется без точек.

Пожарные установки (espa-fire-fighting-es.pdf): строки таблиц моделей «UE 24/65» = 24 м³/ч на 65 м,
основной и резервный насосы, мощности. «consultar» в таблице = исполнение по запросу.

Нужен poppler (pdftotext). Запуск:  python3 tools/parse-espa-extra.py
"""
import html
import json
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "assets", "docs")
NUM = re.compile(r"^\d+(?:[.,]\d+)?$")


def num(t):
    return float(t.replace(",", "."))


def yc(w):
    return (w[1] + w[3]) / 2


def xc(w):
    return (w[0] + w[2]) / 2


def merge(line):
    """Склеивает куски одного числа, разорванные вёрсткой ('7' + '3,0' -> '73,0')."""
    out = []
    for w in line:
        if (out and NUM.match(out[-1][4].rstrip(",.")) and re.match(r"^[\d.,]+$", w[4])
                and -1.5 < w[0] - out[-1][2] < 1.0):
            p = out.pop()
            out.append((p[0], min(p[1], w[1]), w[2], max(p[3], w[3]), p[4] + w[4]))
        else:
            out.append(w)
    return out


def parse_fn():
    pdf = os.path.join(DOCS, "espa-promgamma-fn-fns-fnf.pdf")
    src = subprocess.run(["pdftotext", "-bbox", "-f", "11", "-l", "90", pdf, "-"],
                         capture_output=True, text=True, check=True).stdout
    pages_out = []
    for pno, pg in enumerate(re.findall(r"<page[^>]*>(.*?)</page>", src, re.S), 11):
        W = [(float(a), float(b), float(c), float(d), html.unescape(t)) for a, b, c, d, t in
             re.findall(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', pg)]
        head = " ".join(w[4] for w in sorted([w for w in W if w[1] < 80], key=lambda w: (round(yc(w)), w[0])))
        head = head.replace("Х", "X")
        poles = 4 if "4-X" in head or "4-Х" in head else 2
        m = re.search(r"(\d+-\d+)\s*\(([\d.,]+)(?:\s*-\s*([\d.,]+))?\s*кВт\)", head)
        if not m:
            continue
        size, pmin, pmax = m.group(1), num(m.group(2)), num(m.group(3) or m.group(2))
        title = " ".join(w[4] for w in sorted([w for w in W if w[1] < 70 and w[0] < 330], key=lambda w: w[0])).replace("Х", "X")
        series = re.findall(r"FN[SF]?4?(?: X)?(?=\b|-|$)", title.split("СЕРИ", 1)[-1]) if "СЕРИ" in title else []
        kws = [w for w in W if w[4] == "кВт"]
        qh = [w for w in W if w[4] in ("м3/час", "/час") and any(abs(yc(k) - yc(w)) < 4 for k in kws)]
        axis = [w for w in W if w[4] == "/час" and w not in qh]
        axis_max = None
        if axis:
            a0 = min(axis, key=lambda w: w[1])
            ticks = [num(w[4]) for w in W if abs(yc(w) - yc(a0)) < 3 and NUM.match(w[4]) and w[2] < a0[0] - 8]
            axis_max = max(ticks) if len(ticks) >= 3 else None  # «3» из «м³» — не деление оси
        page = {"page": pno, "size": size, "poles": poles, "series": series, "p2": [pmin, pmax], "qmax": None, "models": []}
        pages_out.append(page)
        if not qh:
            continue
        q0 = qh[0]
        kw = min(kws, key=lambda k: abs(yc(k) - yc(q0)))
        hdr = sorted([w for w in W if abs(yc(w) - yc(q0)) < 2.5 and w[0] > q0[2] - 1 and NUM.match(w[4])], key=lambda w: w[0])
        qcols = []
        for w in hdr:  # колонки подачи: растут и не выходят за ось графика
            v = num(w[4])
            if qcols and v <= num(qcols[-1][4]):
                break
            if axis_max and v > axis_max * 1.02:
                break
            qcols.append(w)
        if not qcols:
            continue
        cx, qv = [xc(w) for w in qcols], [num(w[4]) for w in qcols]
        page["qmax"] = qv[-1]
        step = min(b - a for a, b in zip(cx, cx[1:])) if len(cx) > 1 else 20
        for s in [w for w in W if re.match(r"^(FN|FNS|FNF)[0-9/A-Z]*$", w[4]) and w[1] > q0[3] and w[0] < kw[0] - 20]:
            line = merge(sorted([w for w in W if abs(yc(w) - yc(s)) < 2.6], key=lambda w: w[0]))
            name = " ".join(w[4] for w in line if w[0] >= s[0] - 1 and w[2] < kw[0] - 4)
            if len([t for t in name.split() if t.startswith("FN")]) > 1:
                continue  # две строки слиплись
            mm = re.match(r"^(\S+)\s+(X\s+)?(\d+-\d+)(\S*)", name)
            if not mm or mm.group(3) != size:
                continue  # строка чужой таблицы
            prefixes = [p + (" X" if mm.group(2) else "") for p in mm.group(1).split("/") if p]
            p2 = next((num(w[4]) for w in line if NUM.match(w[4]) and abs(xc(w) - xc(kw)) < 14), None)
            hs = {}
            for w in line:
                if not NUM.match(w[4]) or w[0] < q0[0] - 2:
                    continue
                j = min(range(len(cx)), key=lambda k: abs(cx[k] - xc(w)))
                if abs(cx[j] - xc(w)) < step * 0.45 and j not in hs:
                    hs[j] = num(w[4])
            pts = [[qv[j], hs[j]] for j in sorted(hs)]
            ok = len(pts) >= 3 and pts[0][0] == 0 and all(a[1] * 0.75 <= b[1] <= a[1] * 1.08 + 0.5 for a, b in zip(pts, pts[1:]))
            page["models"].append({"code": mm.group(3) + mm.group(4), "series": prefixes, "p2": p2,
                                   "h0": pts[0][1] if pts and pts[0][0] == 0 else None, "pts": pts if ok else []})
    for page in pages_out:
        if not page["series"]:
            page["series"] = sorted({s for m in page["models"] for s in m["series"]})
    return pages_out


def parse_fire():
    pdf = os.path.join(DOCS, "espa-fire-fighting-es.pdf")
    text = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True, check=True).stdout
    rx = re.compile(r"^\s*(UE|U2E|UD|UED|CE|C2E|CD|CED|RE|RD|RED)\s+(\d+)\s*/\s*(\d+)\s+(.*)$")
    out = {}
    for pno, pg in enumerate(text.split("\f"), 1):
        if pno in (6, 8, 10):  # примеры обозначений в описании норм
            continue
        for line in pg.split("\n"):
            m = rx.match(line)
            if not m:
                continue
            t, q, h, rest = m.groups()
            cols = re.split(r"\s{2,}", rest.strip())
            on_request = "consultar" in cols
            row = {"q": int(q), "h": int(h), "jockey": cols[0], "on_request": on_request}
            if not on_request and len(cols) >= 5:
                row["main"], row["main_drive"], row["main_hp"] = cols[2], cols[3], cols[4]
                if len(cols) >= 8 and not cols[5].startswith("*"):
                    row["reserve"], row["reserve_drive"], row["reserve_hp"] = cols[5], cols[6], cols[7]
            out.setdefault(t, []).append(row)
    return out


def main():
    data = {"fn": parse_fn(), "fire": parse_fire()}
    with open(os.path.join(ROOT, "data", "espa-extra.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    models = sum(len(p["models"]) for p in data["fn"])
    curves = sum(1 for p in data["fn"] for m in p["models"] if m["pts"])
    print(f"FN: страниц {len(data['fn'])}, строк моделей {models}, с проверенной кривой {curves}")
    print("Пожарные:", {k: len(v) for k, v in data["fire"].items()})


if __name__ == "__main__":
    main()
