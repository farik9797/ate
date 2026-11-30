#!/usr/bin/env python3
"""Генерирует каталог: страницы товаров product/*.html и в katalog.html — плитки категорий, фильтры и сетку серий.

Вход:  data/espa-raw.json (tools/scrape-espa.py), tools/catalog_data.py (переводы, Hidrostal).
Выход: product/espa-*.html, product/hidrostal-*.html; блоки <!-- gen:cats-* -->, <!-- gen:fcats-* -->, <!-- gen:products -->
       в katalog.html, data/catalog.json (нормализованные данные для WP/WooCommerce).

Запуск:  python3 tools/build-catalog.py
Шапка/футер берутся из index.html (блоки chrome:*), как в tools/sync-chrome.py.
"""
import html
import json
import math
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import catalog_data as CD  # noqa: E402
import catalog_extra as CX  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://farik9797.github.io/ate/"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
E = html.escape
PALETTE = ["#1D3C8D", "#008AC7", "#4CBFF0", "#2E54B8", "#0074A8", "#7C93D1", "#173072", "#5FB8DD", "#3A5BA8", "#9DB4E0"]


# ------------------------------------------------------------------ helpers
def espa_categories():
    """Категории ESPA с линейками из каталогов АТЕ (CX.EXTRA_CATEGORIES), вставленными после указанных."""
    cats = list(CD.ESPA_CATEGORIES)
    for key, title, desc, after in CX.EXTRA_CATEGORIES:
        i = next(n for n, c in enumerate(cats) if c[0] == after)
        cats.insert(i + 1, (key, title, desc))
    return cats


def num(s):
    try:
        return float(str(s).replace(",", ".").split("/")[0])
    except ValueError:
        return None


def fmt(x, nd=1):
    if x is None:
        return ""
    s = f"{x:.{nd}f}".rstrip("0").rstrip(".") if nd else f"{x:.0f}"
    return s.replace(".", ",")


def tr_val(v):
    v = v.strip()
    if v in CD.VALUES:
        return CD.VALUES[v]
    m = re.fullmatch(r"Min: (-?[\d,.]+) - Max: (-?[\d,.]+)", v)
    if m:
        return f"от {m.group(1)} до {m.group(2)}"
    m = re.fullmatch(r"Max: (-?[\d,.]+)", v)
    if m:
        return f"до {m.group(1)}"
    m = re.fullmatch(r"([\d,.]+)mm", v)
    if m:
        return f"{m.group(1)} мм"
    return v


def tr_head(h):
    label, _, span = h.partition("|")
    label = label.strip()
    out = CD.TABLE_HEADS.get(label)
    if out is None:
        out = re.sub(r"(\d)V\b", r"\1 В", label)
    return out, int(span) if span else 1


def chrome_blocks():
    src = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    out = {}
    for b in ("head", "top", "footer", "bottom"):
        m = re.search(r"<!-- chrome:%s -->(.*?)<!-- /chrome:%s -->" % (b, b), src, re.S)
        out[b] = m.group(1)
    return out


def download(url, dest):
    if os.path.exists(dest):
        return True
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=40) as r, open(dest, "wb") as f:
            f.write(r.read())
        return True
    except Exception as e:  # noqa: BLE001
        print("  ! image failed", url, e, file=sys.stderr)
        return False


# ------------------------------------------------------------------ документы клиента (assets/docs)
def series_docs(brand, slug):
    """Каталоги и брошюры АТЕ, привязанные к серии: [(подпись, путь)]."""
    return [(label, "assets/docs/" + f) for _, f, _, _, _, series, label in CD.CLIENT_DOCS if (brand, slug) in series]


def file_size(rel):
    mb = os.path.getsize(os.path.join(ROOT, "assets", "docs", rel)) / 1048576
    return f"{fmt(mb, 1)} МБ" if mb >= 1 else f"{round(mb * 1024)} КБ"


def docs_section():
    """Раздел «Каталоги и документация» на katalog.html, по группам из CD.DOC_GROUPS."""
    lang_note = {"EN": "на английском", "ES": "на испанском"}
    anchors = {"espa-cat": "dokumenty-espa", "hidrostal": "dokumenty-hidrostal", "forms": "dokumenty-oprosnye-listy"}
    out = []
    for gkey, gtitle in CD.DOC_GROUPS:
        items = []
        for g, f, title, lang, pages, _, _ in CD.CLIENT_DOCS:
            if g != gkey:
                continue
            external = f.startswith("http")
            href = f if external else "assets/docs/" + f
            if external:
                meta = "Сайт производителя" + (f" · {lang_note[lang]}" if lang in lang_note else "")
                icon = "i-external-link"
            else:
                meta = " · ".join(x for x in ("PDF", f"{pages} стр." if pages else "", file_size(f), lang_note.get(lang, "")) if x)
                icon = "i-download"
            items.append(f'<li><a href="{E(href)}" target="_blank" rel="noopener"><svg class="ic" aria-hidden="true"><use href="#i-file-text"/></svg>'
                         f'<span><span class="doc-t">{E(title)}</span><span class="doc-meta">{E(meta)}</span></span>'
                         f'<svg class="ic ic-sm" aria-hidden="true"><use href="#{icon}"/></svg></a></li>')
        aid = f' id="{anchors[gkey]}"' if gkey in anchors else ""
        out.append(f'<div class="docs-group scroll-mt-24"{aid}><h3 class="docs-h">{E(gtitle)}</h3>'
                   f'<ul class="doc-list mt-4">{"".join(items)}</ul></div>')
    return "\n".join(out)


# ------------------------------------------------------------------ ESPA normalise
def doc_label(url):
    f = url.split("/")[-1].lower()
    for key, label in CD.DOC_TYPES:
        if key in f:
            return label
    return "Документ"


def espa_products(raw):
    cats = {k: (t, d) for k, t, d in espa_categories()}
    out = []
    for p in raw:
        if p["slug"] in CD.ESPA_EXCLUDE:
            continue
        sub = CD.SUBTITLES.get(p["subtitle"], p["subtitle"])
        desc = [CD.DESCRIPTIONS.get(x, x) for x in p["description"]]
        feats = []
        for g in p["features"]:
            items = [[CD.KEYS.get(k, k), tr_val(v)] for k, v in g["items"] if v.strip()]
            if items:
                feats.append({"title": CD.GROUPS.get(g["title"], g["title"]), "items": items})
        # electrical table
        table = None
        p2 = []
        nmodels = 0
        if p["tables"]:
            t = p["tables"][0]
            head = [[tr_head(h) for h in row] for row in t["head"]]
            row1 = [h for h, _ in head[0]] if head else []
            n_model_cols = sum(1 for lbl in row1 if "модели" in lbl)
            flat2 = [h for h, _ in head[1]] if len(head) > 1 else []
            kw_idx = flat2.index("кВт") if "кВт" in flat2 else None
            extra = []
            for key, label in (("Pressure range", "Диапазон напора, м"), ("Maximum working pressure", "Макс. давление, бар"),
                               ("Maximum submersion", "Макс. погружение, м")):
                if any(key in lims for lims in p["models"].values()):
                    extra.append((key, label))
            rows = []
            for r in t["rows"]:
                models = [c for c in r[:n_model_cols] if c]
                nmodels += len(models)
                lims = next((p["models"][m] for m in models if m in p["models"]), {})
                cells = [c if c else "—" for c in r] + [lims.get(k, "—").replace(".", ",").replace("-", "–") for k, _ in extra]
                rows.append(cells)
                if kw_idx is not None and kw_idx < len(r):
                    v = num(r[kw_idx])
                    if v:
                        p2.append(v)
            table = {"head": head, "extra": [lbl for _, lbl in extra], "rows": rows}
        curves = {}
        for k, pts in p["curves"].items():
            label = (p["name"].upper() + (" " + k if k else "")).strip()
            curves[label] = pts
        allpts = [pt for c in curves.values() for pt in c]
        kpi = {
            "q": f"до {fmt(max(x for x, _ in allpts))} м³/ч" if allpts else "",
            "h": f"до {fmt(max(y for _, y in allpts), 0)} м" if allpts else "",
            "p": (f"{fmt(min(p2), 2)}–{fmt(max(p2), 2)} кВт" if min(p2) != max(p2) else f"{fmt(p2[0], 2)} кВт") if p2 else "",
            "models": nmodels,
        }
        docs, certs, seen = [], [], set()
        for u in p["docs"]:
            lbl = doc_label(u)
            if ("Pool" in lbl) != (p["category"] == "basseyny") and lbl.startswith(("Каталог", "Технический каталог")):
                continue  # каталог бассейнов — только для насосов для бассейнов, общий — для остальных
            if lbl == "Сертификат":
                certs.append(u)
                continue
            if lbl in seen:
                continue
            seen.add(lbl)
            docs.append((lbl, u))
        docs = series_docs("espa", p["slug"]) + docs
        cat_t, _ = cats[p["category"]]
        out.append({
            "brand": "espa", "slug": p["slug"], "file": f"product/espa-{p['slug']}.html",
            "name": p["name"], "full_name": f"ESPA {p['name']}", "category": p["category"], "category_title": cat_t,
            "subtitle": sub, "description": desc, "features": feats, "table": table, "curves": curves, "kpi": kpi,
            "docs": docs, "certs": certs, "image": p["image_local"], "source": p["source"],
            "direction": "water-disposal" if p["category"] == "drenazh" else "water-supply",
            "highlights": [], "applications": [], "specs": [],
        })
    return out


def hidrostal_products():
    cats = {k: (t, d) for k, t, d in CD.HIDROSTAL_CATEGORIES}
    imgdir = os.path.join(ROOT, "assets", "img", "products", "hidrostal")
    os.makedirs(imgdir, exist_ok=True)
    out = []
    for h in CD.HIDROSTAL:
        ext = os.path.splitext(h["image_src"])[1].lower() or ".jpg"
        rel = f"assets/img/products/hidrostal/{h['slug']}{ext}"
        ok = download(h["image_src"], os.path.join(ROOT, rel))
        local = series_docs("hidrostal", h["slug"])
        docs = local + [d for d in h["docs"] if not (local and "(RU)" in d[0])]
        out.append({
            "brand": "hidrostal", "slug": h["slug"], "file": f"product/hidrostal-{h['slug']}.html",
            "name": h["short"], "full_name": h["name"], "category": h["category"], "category_title": cats[h["category"]][0],
            "subtitle": h["subtitle"], "description": h["description"], "features": [], "table": None, "curves": {},
            "kpi": {**h["kpi"], "models": 0}, "docs": docs, "certs": [], "image": rel if ok else "",
            "source": h["page"], "direction": "water-disposal",
            "highlights": h["highlights"], "applications": h["applications"], "specs": h["specs"],
        })
    return out



# ------------------------------------------------------------------ ESPA: линейки из каталогов АТЕ (FN, RA, пожарные)
def dn_key(size):
    return [int(x) for x in size.split("-")]


def fn_series_data(pages, code):
    """Типоразмеры серии по страницам кривых: мощность (строки моделей в пределах заголовка страницы,
    иначе заголовок), подача до (край таблицы), напор при нулевой подаче (наибольший из строк серии)."""
    sizes = {}
    for pg in pages:
        if code not in pg["series"]:
            continue
        a = sizes.setdefault(pg["size"], {"p2": [], "q": 0.0, "h0": []})
        lo, hi = pg["p2"]
        rows = [m for m in pg["models"] if code in m["series"] and m["p2"] and lo <= m["p2"] <= hi]
        a["p2"] += [m["p2"] for m in rows] or [lo, hi]
        a["h0"] += [m["h0"] for m in rows if m["h0"]]
        a["q"] = max(a["q"], pg["qmax"] or 0)
    return dict(sorted(sizes.items(), key=lambda kv: dn_key(kv[0])))


def fmt_range(lo, hi, nd=2):
    return fmt(lo, nd) if lo == hi else f"{fmt(lo, nd)}–{fmt(hi, nd)}"


def extra_products():
    data = json.load(open(os.path.join(ROOT, "data", "espa-extra.json"), encoding="utf-8"))
    cats = {k: t for k, t, _ in espa_categories()}
    base = {"brand": "espa", "curves": {}, "certs": [], "highlights": [], "applications": [], "specs": [], "direction": "water-supply"}
    out = []
    # FN, FNS, FNF
    for sd in CX.FN_SERIES:
        sizes = fn_series_data(data["fn"], sd["code"])
        rows = [[size, fmt_range(min(a["p2"]), max(a["p2"])), fmt(a["q"], 1) if a["q"] else "—",
                 fmt(max(a["h0"]), 1) if a["h0"] else "—"] for size, a in sizes.items()]
        allp2 = [v for a in sizes.values() for v in a["p2"]]
        q, h = max(a["q"] for a in sizes.values()), max((max(a["h0"]) for a in sizes.values() if a["h0"]), default=0)
        name = "ESPA " + sd["code"]
        out.append({**base, "slug": sd["slug"], "file": f"product/espa-{sd['slug']}.html", "name": sd["code"], "full_name": name,
                    "category": "promyshlennye", "category_title": cats["promyshlennye"], "subtitle": sd["subtitle"],
                    "description": [sd["design"], "Корпус и рабочее колесо — из чугуна, бронзы (исполнение BZ) или нержавеющей "
                                    "стали AISI 316 (исполнение SS). Характеристики в каталоге даны для жидкости плотностью "
                                    "1,0 кг/дм³ и вязкостью 1 мм²/с; NPSH при подборе каталог советует брать с запасом 0,5 м."],
                    "highlights": CX.FN_COMMON, "applications": CX.FN_APPS,
                    "features": [
                        {"title": "Исполнение", "items": [["Электродвигатель", f"{sd['poles']}-полюсный, 50 Гц"],
                                                           ["Всасывающий патрубок, DN", sd["dn"][0] + " мм"],
                                                           ["Напорный патрубок, DN", sd["dn"][1] + " мм"],
                                                           ["Фланцы", "по UNI EN 1092-2; PN 16 до DN 150, PN 10 от DN 200"]]},
                        {"title": "Материалы и ограничения", "items": CX.FN_MATERIALS},
                        {"title": "Электродвигатель", "items": CX.FN_MOTOR}],
                    "table": {"head": [[("Типоразмер, DN нагн. – DN вс.", 1), ("Мощность P2, кВт", 1), ("Подача до, м³/ч", 1),
                                        ("Напор при нулевой подаче до, м", 1)]], "extra": [], "rows": rows},
                    "table_title": "Типоразмеры и мощности",
                    "table_note": "Типоразмер: условные диаметры напорного и всасывающего патрубков, мм. Подача указана до края таблицы "
                                  "характеристик типоразмера, напор при нулевой подаче для наибольшего колеса. Кривые Q–H по "
                                  "каждому типоразмеру есть в каталоге ESPA, стр. 11–90.",
                    "kpi": {"q": f"до {fmt(q, 0)} м³/ч", "h": f"до {fmt(h, 0)} м", "p": f"{fmt_range(min(allp2), max(allp2))} кВт",
                            "models": len(sizes), "models_label": "Типоразмеров"},
                    "docs": series_docs("espa", sd["slug"]), "image": f"assets/img/products/espa/{sd['image']}.jpg",
                    "source": "assets/docs/" + CX.FN_PDF})
    # пожарные установки
    for fp in CX.FIRE_PAGES:
        qs = sorted({r["q"] for t in fp["types"] for r in data["fire"][t]})
        rows = []
        for qv in qs:
            cells = [str(qv)]
            for t in fp["types"]:
                std = [r["h"] for r in data["fire"][t] if r["q"] == qv and not r["on_request"]]
                req = [r["h"] for r in data["fire"][t] if r["q"] == qv and r["on_request"]]
                cell = f"{min(std)}–{max(std)}" if std else ""
                if req:
                    cell += (f"; до {max(req)} по запросу" if std else f"по запросу, {min(req)}–{max(req)}")
                cells.append(cell or "—")
            rows.append(cells)
        allr = [r for t in fp["types"] for r in data["fire"][t]]
        out.append({**base, "slug": fp["slug"], "file": f"product/espa-{fp['slug']}.html", "name": fp["name"],
                    "full_name": fp["full_name"], "category": "pozharotushenie", "category_title": cats["pozharotushenie"],
                    "subtitle": fp["subtitle"], "description": fp["description"],
                    "features": [{"title": "Варианты состава", "items": [[t, "основной " + CX.FIRE_TYPES[t] + " и жокей-насос"]
                                                                         for t in fp["types"]]}] + fp["features"],
                    "table": {"head": [[("Подача, м³/ч", 1)] + [(f"{t}: {CX.FIRE_TYPES[t]}, напор м", 1) for t in fp["types"]]],
                              "extra": [], "rows": rows},
                    "table_title": "Подача и напор по вариантам",
                    "title": f'{fp["full_name"]} | ТОО «АТЕ»',
                    "table_note": f"Номинальные точки из таблиц каталога ESPA, напор с шагом 5 м: {fp['types'][0]} 24/65 — 24 м³/ч при 65 м. "
                                  "«По запросу» — исполнения, которые каталог подбирает отдельно. Подбор под проект и требования "
                                  "объекта — у инженера АТЕ.",
                    "kpi": {"q": f"до {max(r['q'] for r in allr)} м³/ч", "h": f"до {max(r['h'] for r in allr)} м",
                            "models": len(fp["types"]), "models_label": "Вариантов состава"},
                    "docs": series_docs("espa", fp["slug"]), "image": f"assets/img/products/espa/{fp['image']}.jpg",
                    "source": "assets/docs/" + CX.FIRE_PDF})
    # RA
    head = [[("Модель", 1), ("Напряжение, В", 1), ("Подача макс., м³/ч", 1), ("Напор макс., м", 1), ("Мощность P1, Вт", 1),
             ("Ток, А", 1), ("Давление в системе", 1), ("Рекоменд. давление при 50 °C, бар", 1),
             ("при 80 °C, бар", 1), ("при 110 °C, бар", 1)]]
    for rs in CX.RA_SERIES:
        rows = [[str(c) for c in r] for r in CX.RA_ROWS[rs["slug"]]]
        qv = [num(r[2]) for r in CX.RA_ROWS[rs["slug"]]]
        hv = [num(r[3]) for r in CX.RA_ROWS[rs["slug"]]]
        pv = [r[4] for r in CX.RA_ROWS[rs["slug"]]]
        out.append({**base, "slug": rs["slug"], "file": f"product/espa-{rs['slug']}.html", "name": rs["name"],
                    "full_name": "ESPA " + rs["name"], "category": "cirkulyacionnye",
                    "title": f'ESPA {rs["name"]} — {rs["kind"]} циркуляционный насос, '
                             f'{"резьбовое" if rs["conn"] == "резьба" else "фланцевое"} присоединение | ТОО «АТЕ»', "category_title": cats["cirkulyacionnye"],
                    "subtitle": rs["subtitle"], "description": CX.RA_DESCRIPTION,
                    "features": [
                        {"title": "Конструкция", "items": [["Тип", "циркуляционный насос с мокрым ротором"],
                                                            ["Исполнение", rs["kind"]], ["Присоединение", rs["conn"]],
                                                            ["Скорости", "3"]] + rs["extra"]},
                        {"title": "Электрические данные", "items": [["Питание", rs["power"]], ["Степень защиты / класс изоляции", "IP44 / H"],
                                                                     ["Режим работы", "S1"],
                                                                     ["Тепловая защита", "встроенная, в однофазных моделях"],
                                                                     ["Охлаждение двигателя", "перекачиваемой жидкостью"]]},
                        {"title": "Эксплуатационные ограничения", "items": [
                            ["Температура жидкости", rs["temp"]],
                            ["Температура окружающей среды", "до +35 °C, не ниже температуры замерзания жидкости"],
                            ["Давление в системе", rs["pressure"]]]},
                        {"title": "Материалы", "items": CX.RA_MATERIALS}],
                    "table": {"head": head, "extra": [], "rows": rows},
                    "table_note": "Данные для 50 Гц из каталога ESPA. Рекомендуемое давление в системе — при температуре "
                                  "жидкости 50, 80 и 110 °C. На мобильном таблица прокручивается по горизонтали.",
                    "kpi": {"q": f"до {fmt(max(qv), 2)} м³/ч", "h": f"до {fmt(max(hv), 1)} м",
                            "p": f"{min(pv)}–{max(pv)} Вт", "p_label": "P1", "models": len(rows)},
                    "docs": series_docs("espa", rs["slug"]), "image": f"assets/img/products/espa/{rs['image']}.jpg",
                    "source": "assets/docs/" + CX.RA_PDF})
    return out


# ------------------------------------------------------------------ chart
def nice_max(v):
    if v <= 0:
        return 1
    e = 10 ** math.floor(math.log10(v))
    for m in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if v <= m * e:
            return m * e
    return 10 * e


def chart_svg(curves):
    W, H, L, R, T, B = 760, 380, 58, 18, 16, 48
    pts = [pt for c in curves.values() for pt in c]
    xmax, ymax = nice_max(max(x for x, _ in pts)), nice_max(max(y for _, y in pts))
    sx = lambda x: L + (W - L - R) * x / xmax  # noqa: E731
    sy = lambda y: T + (H - T - B) * (1 - y / ymax)  # noqa: E731
    g = []
    for i in range(6):
        xv, yv = xmax * i / 5, ymax * i / 5
        g.append(f'<line x1="{sx(xv):.1f}" y1="{T}" x2="{sx(xv):.1f}" y2="{H-B}" class="ch-grid"/>')
        g.append(f'<line x1="{L}" y1="{sy(yv):.1f}" x2="{W-R}" y2="{sy(yv):.1f}" class="ch-grid"/>')
        g.append(f'<text x="{sx(xv):.1f}" y="{H-B+18}" text-anchor="middle" class="ch-tick">{fmt(xv, 2)}</text>')
        g.append(f'<text x="{L-8}" y="{sy(yv)+4:.1f}" text-anchor="end" class="ch-tick">{fmt(yv, 1)}</text>')
    g.append(f'<text x="{(L+W-R)/2:.0f}" y="{H-8}" text-anchor="middle" class="ch-ax">Подача Q, м³/ч</text>')
    g.append(f'<text transform="translate(16 {(T+H-B)/2:.0f}) rotate(-90)" text-anchor="middle" class="ch-ax">Напор H, м</text>')
    legend = []
    for i, (name, c) in enumerate(curves.items()):
        col = PALETTE[i % len(PALETTE)]
        d = "M" + " L".join(f"{sx(x):.1f} {sy(y):.1f}" for x, y in sorted(c))
        g.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"><title>{E(name)}</title></path>')
        legend.append(f'<li><span class="ch-sw" style="background:{col}"></span>{E(name)}</li>')
    svg = (f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" aria-label="Кривые Q–H, 50 Гц">'
           f'<rect x="{L}" y="{T}" width="{W-L-R}" height="{H-T-B}" class="ch-bg"/>{"".join(g)}</svg>')
    return (f'<div class="chart-scroll">{svg}</div><p class="chart-hint">График прокручивается вбок</p>'
            f'<ul class="ch-legend">{"".join(legend)}</ul>')


# ------------------------------------------------------------------ html parts
ICON_ARROW = '<svg class="ic ic-arrow" aria-hidden="true"><use href="#i-arrow-right"/></svg>'


def kpi_chips(p):
    k = p["kpi"]
    parts = []
    if k.get("q"):
        parts.append(f"Q {k['q']}")
    if k.get("h"):
        parts.append(f"H {k['h']}")
    if k.get("p"):
        parts.append(k.get("p_label", "P2" if p["brand"] == "espa" else "P") + " " + k["p"])
    return "".join(f"<span>{E(x)}</span>" for x in parts)


def kpi_num(s):
    """'до 5,5 м³/ч' -> 5.5; 'до 2500 л/с' -> 9000 (м³/ч); 'до 96 м' -> 96. Пусто -> ''."""
    m = re.search(r"([\d\s]+(?:,\d+)?)\s*(л/с|м³/ч|м)\b", s or "")
    if not m:
        return ""
    v = float(m.group(1).replace(" ", "").replace(",", "."))
    return fmt(v * 3.6 if m.group(2) == "л/с" else v, 1).replace(",", ".")


def plural(n, one, few, many):
    return one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def webp_size(path):
    """Размер картинки WebP (VP8X) без Pillow."""
    with open(path, "rb") as f:
        b = f.read(30)
    if b[12:16] == b"VP8X":
        return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1
    return None


def card(p, attrs=""):
    img = (f'<img src="{E(p["image"])}" alt="{E(p["full_name"])}" loading="lazy">' if p["image"]
           else '<span class="pcard-noimg">Фото по запросу</span>')
    chips = kpi_chips(p)
    return (f'<a class="pcard" href="{E(p["file"])}"{attrs}>'
            f'<span class="pcard-img">{img}</span>'
            f'<span class="pcard-body"><span class="pcard-brand">{"ESPA" if p["brand"]=="espa" else "Hidrostal"}</span>'
            f'<span class="pcard-t">{E(p["name"])}</span>'
            f'<span class="pcard-s">{E(p["subtitle"])}</span>'
            f'{"<span class=pcard-kpi>"+chips+"</span>" if chips else ""}'
            f'<span class="pcard-link">Тех. характеристики {ICON_ARROW}</span></span></a>')


def cat_tiles(brand, categories, products):
    """Крупные плитки категорий с обложками (assets/img/cats/*.webp, tools/build-covers.py)."""
    out = []
    for i, (key, title, desc) in enumerate(categories, 1):
        n = sum(1 for p in products if p["category"] == key)
        if not n:
            continue
        cid = f"{brand}-{key}"
        cover = f"assets/img/cats/{cid}.webp"
        size = webp_size(os.path.join(ROOT, cover))
        dims = f' width="{size[0]}" height="{size[1]}"' if size else ""
        out.append(
            f'<a class="ctile ctile-{brand}" id="{cid}" href="#{cid}" data-cat-tile="{cid}">'
            f'<span class="ctile-top"><span class="ctile-num">{i:02d}</span>'
            f'<span class="ctile-count">{n} {plural(n, "серия", "серии", "серий")}</span></span>'
            f'<span class="ctile-t">{E(title)}</span><span class="ctile-s">{E(desc)}</span>'
            f'<img class="ctile-img" src="{cover}" alt=""{dims} loading="lazy">'
            f'<span class="ctile-go"><span class="ctile-arrow">{ICON_ARROW}</span>Смотреть серии</span></a>')
    return "\n".join(out)


def filter_cats(brand, categories, products):
    """Чекбоксы категорий для боковой панели фильтров."""
    out = []
    for key, title, _ in categories:
        n = sum(1 for p in products if p["category"] == key)
        if n:
            out.append(f'<label class="fchk"><input type="checkbox" name="cat" value="{brand}-{key}">'
                       f'<span class="fchk-box" aria-hidden="true"><svg class="ic"><use href="#i-check"/></svg></span>'
                       f'<span class="fchk-t">{E(title)}</span><span class="fchk-n">{n}</span></label>')
    return "\n".join(out)


def product_grid(products):
    """Все серии одной сеткой; data-атрибуты — для фильтров на katalog.html (assets/js/main.js)."""
    return "\n".join(
        card(p, f' data-brand="{p["brand"]}" data-cat="{p["brand"]}-{p["category"]}"'
                f' data-q="{kpi_num(p["kpi"].get("q"))}" data-h="{kpi_num(p["kpi"].get("h"))}"')
        for p in products)


def table_html(t):
    head = t["head"]
    rows_html = []
    for ri, row in enumerate(head):
        ths = []
        for label, span in row:
            ths.append(f'<th{" colspan=%d" % span if span > 1 else ""}>{E(label)}</th>')
        if ri == 0:
            ths += [f'<th rowspan="{len(head)}">{E(x)}</th>' for x in t["extra"]]
        rows_html.append("<tr>" + "".join(ths) + "</tr>")
    body = "".join("<tr>" + "".join(f"<td>{E(c)}</td>" for c in r) + "</tr>" for r in t["rows"])
    return f'<div class="tbl-wrap"><table class="spec-table"><thead>{"".join(rows_html)}</thead><tbody>{body}</tbody></table></div>'


def product_page(p, related, chrome):
    brand_name = "ESPA" if p["brand"] == "espa" else "Hidrostal"
    logo = ('<img src="assets/logo/espa.png?v=3" alt="ESPA" class="h-9 w-auto" width="115" height="36">' if p["brand"] == "espa"
            else '<img src="assets/logo/hidrostal-blue.png?v=3" alt="Hidrostal" class="h-8 w-auto" width="134" height="32">')
    cat_anchor = f'katalog.html#{p["brand"]}-{p["category"]}'
    short_sub = p["subtitle"].split(",")[0].rstrip(".")
    title = p.get("title") or (f'{p["full_name"]} — {short_sub[:1].lower() + short_sub[1:]} | ТОО «АТЕ»' if p["brand"] == "espa"
             else f'{p["full_name"]}: характеристики и документация | ТОО «АТЕ»')
    k = p["kpi"]
    kparts = [x for x in (("подача " + k["q"]) if k.get("q") else "", ("напор " + k["h"]) if k.get("h") else "",
                          ("мощность " + k["p"]) if k.get("p") else "") if x]
    meta = f'{p["full_name"]}: {p["subtitle"].rstrip(".")}' + (f' ({", ".join(kparts)})' if kparts else "") + \
        f'. Технические характеристики, документация, подбор и поставка в Казахстане — ТОО «АТЕ», официальный представитель {brand_name}.'
    url = SITE + p["file"]
    img_abs = SITE + p["image"] if p["image"] else SITE + "assets/img/hero-astana.jpg"

    tiles = []
    for label, val in (("Макс. подача", k.get("q")), ("Макс. напор", k.get("h")),
                       ("Мощность " + k.get("p_label", "P2") if p["brand"] == "espa" else "Мощность", k.get("p")),
                       (k.get("models_label", "Моделей в серии"), str(k["models"]) if k.get("models") else "")):
        if val:
            tiles.append(f'<div class="kpi"><dt>{E(label)}</dt><dd>{E(val)}</dd></div>')

    sections, tabs = [], []

    def sec(sid, title_, body, gray=False):
        tabs.append((sid, title_))
        sections.append(f'<section id="{sid}" class="psec{" bg-sky-3" if gray else ""}"><div class="wrap">'
                        f'<h2 class="h-sec">{E(title_)}</h2>{body}</div></section>')

    # description
    body = "".join(f"<p>{E(x)}</p>" for x in p["description"])
    if p["highlights"]:
        body += '<h3 class="psub">Особенности</h3><ul class="checks">' + "".join(f"<li>{E(x)}</li>" for x in p["highlights"]) + "</ul>"
    if p["applications"]:
        body += '<h3 class="psub">Применение</h3><ul class="tags">' + "".join(f"<li>{E(x)}</li>" for x in p["applications"]) + "</ul>"
    sec("opisanie", "Описание и применение", f'<div class="prose mt-6 max-w-[860px]">{body}</div>')

    # characteristics
    groups = list(p["features"])
    if p["specs"]:
        groups = [{"title": "Основные параметры", "items": [list(x) for x in p["specs"]]}] + groups
    if groups:
        cols = "".join(
            f'<div class="fgroup"><h3 class="fgroup-t">{E(g["title"])}</h3><dl class="spec-dl">'
            + "".join(f"<div><dt>{E(a)}</dt><dd>{E(b)}</dd></div>" for a, b in g["items"]) + "</dl></div>" for g in groups)
        sec("harakteristiki", "Технические характеристики", f'<div class="fgrid mt-8">{cols}</div>', gray=True)

    if p["table"]:
        sec("modeli", p.get("table_title", "Модели и электрические данные"),
            f'<p class="pnote">{E(p.get("table_note", "Данные для 50 Гц. На мобильном таблица прокручивается по горизонтали."))}</p>'
            + table_html(p["table"]))

    if p["curves"]:
        sec("krivye", "Рабочие характеристики Q–H",
            '<p class="pnote">Кривые напора по моделям серии, 50 Гц. Источник — технические данные производителя.</p>'
            f'<div class="chart-wrap">{chart_svg(p["curves"])}</div>', gray=bool(p["table"]))

    docs = "".join(f'<li><a href="{E(u)}" target="_blank" rel="noopener"><svg class="ic" aria-hidden="true"><use href="#i-file-text"/></svg>'
                   f'<span>{E(lbl)}</span><svg class="ic ic-sm" aria-hidden="true"><use href="#i-download"/></svg></a></li>' for lbl, u in p["docs"])
    if p["certs"]:
        docs += ('<li class="doc-certs"><svg class="ic" aria-hidden="true"><use href="#i-shield-check"/></svg><span>Сертификаты: '
                 + " · ".join(f'<a href="{E(u)}" target="_blank" rel="noopener">{i}</a>' for i, u in enumerate(p["certs"], 1)) + "</span></li>")
    if p["source"].startswith("http"):
        docs += (f'<li><a href="{E(p["source"])}" target="_blank" rel="noopener"><svg class="ic" aria-hidden="true"><use href="#i-external-link"/></svg>'
                 f'<span>Страница серии на сайте {brand_name}</span></a></li>')
    sec("dokumenty", "Документация", f'<ul class="doc-list mt-6">{docs}</ul>')

    rel_cards = "".join(card(r) for r in related[:4])
    related_html = (f'<section class="psec bg-sky-3"><div class="wrap"><div class="flex flex-wrap items-end justify-between gap-4">'
                    f'<h2 class="h-sec">Другие серии в категории</h2><a href="{E(cat_anchor)}" class="btn btn-primary">Вся категория {ICON_ARROW}</a></div>'
                    f'<div class="pgrid mt-8">{rel_cards}</div></div></section>') if rel_cards else ""

    tabs_html = "".join(f'<a href="{E(p["file"])}#{sid}">{E(t)}</a>' for sid, t in tabs)
    popup = (f'data-popup="lead" data-popup-title="Запросить подбор: {E(p["full_name"])}" data-popup-dir="{p["direction"]}" '
             f'data-popup-note="Интересует: {E(p["full_name"])}"')
    manual = (next(((lbl, u) for lbl, u in p["docs"] if "(RU)" in lbl), None)
              or next(((lbl, u) for lbl, u in p["docs"] if lbl.startswith(("Инструкция", "Брошюра"))), None))
    manual_btn = ""
    if manual:
        kind = "Каталог" if manual[0].startswith("Каталог") else "Брошюра" if manual[0].startswith("Брошюра") else "Инструкция"
        manual_btn = (f'<a href="{E(manual[1])}" target="_blank" rel="noopener" class="link-ghost">'
                      f'{kind} PDF <svg class="ic ic-sm" aria-hidden="true"><use href="#i-download"/></svg></a>')
    img = (f'<img src="{E(p["image"])}" alt="{E(p["full_name"])}" width="600" height="600">' if p["image"]
           else '<span class="pcard-noimg">Фото по запросу</span>')

    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Product", "name": p["full_name"], "brand": {"@type": "Brand", "name": brand_name},
             "description": p["subtitle"], "image": img_abs, "category": p["category_title"], "url": url},
            {"@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "Главная", "item": SITE},
                {"@type": "ListItem", "position": 2, "name": "Каталог", "item": SITE + "katalog.html"},
                {"@type": "ListItem", "position": 3, "name": p["category_title"], "item": SITE + cat_anchor},
                {"@type": "ListItem", "position": 4, "name": p["full_name"], "item": url}]},
        ],
    }
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<base href="../">
<title>{E(title)}</title>
<meta name="description" content="{E(meta)}">
<meta property="og:type" content="product">
<meta property="og:site_name" content="ТОО «АТЕ»">
<meta property="og:locale" content="ru_RU">
<meta property="og:title" content="{E(p['full_name'])}">
<meta property="og:description" content="{E(p['subtitle'])}">
<meta property="og:url" content="{E(url)}">
<meta property="og:image" content="{E(img_abs)}">
<link rel="canonical" href="{E(url)}">
<meta name="theme-color" content="#0F1C3E">
<link rel="icon" type="image/svg+xml" href="favicon.svg?v=6">
<link rel="icon" type="image/png" sizes="64x64" href="favicon.png?v=6">
<link rel="icon" type="image/png" sizes="32x32" href="favicon-32.png?v=6">
<link rel="apple-touch-icon" href="apple-touch-icon.png?v=6">
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>
<!-- chrome:head -->{chrome['head']}<!-- /chrome:head -->
</head>
<body class="font-body text-ink" data-nav="katalog.html">
<!-- chrome:top -->{chrome['top']}<!-- /chrome:top -->

<main id="top">

<section class="prod-hero">
  <div class="wrap">
    <ol class="crumbs crumbs-dark" aria-label="Навигация по сайту">
      <li><a href="index.html">Главная</a></li>
      <li><a href="katalog.html">Каталог</a></li>
      <li><a href="katalog.html#{p['brand']}">{brand_name}</a></li>
      <li><a href="{E(cat_anchor)}">{E(p['category_title'])}</a></li>
      <li>{E(p['name'])}</li>
    </ol>
    <div class="grid lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] gap-8 lg:gap-14 items-center">
      <div class="prod-img">{img}</div>
      <div>
        <div class="flex items-center gap-4 flex-wrap">{logo}<span class="eyebrow">{E(p['category_title'])}</span></div>
        <h1 class="h-page text-navy mt-5">{E(p['full_name'])}</h1>
        <p class="lead !text-ink-2 !mt-4">{E(p['subtitle'])}</p>
        {'<dl class="kpis">' + ''.join(tiles) + '</dl>' if tiles else ''}
        <div class="mt-8 flex flex-wrap items-center gap-x-6 gap-y-4">
          <a href="kontakty.html" {popup} class="btn btn-primary">Запросить подбор и цену {ICON_ARROW}</a>
          {manual_btn}
        </div>
      </div>
    </div>
  </div>
</section>

<nav class="prod-tabs" aria-label="Разделы товара"><div class="wrap">{tabs_html}</div></nav>

{''.join(sections)}

{related_html}

<section class="psec bg-white">
  <div class="wrap">
    <p class="src-note">Технические данные — из каталога и документации производителя {brand_name} (<a href="{E(p['source'])}" target="_blank" rel="noopener">источник</a>). Перед заказом уточняйте исполнение и комплектацию у инженера ТОО «АТЕ». Цена — по запросу.</p>
    <div class="cta-band rv mt-8">
      <div>
        <h2 class="font-display font-bold text-[24px] md:text-[30px] leading-tight">Подберём модель под ваш объект</h2>
        <p class="mt-2 text-white/75">Пришлите расход, напор и условия монтажа — подготовим технико-коммерческое предложение.</p>
      </div>
      <a href="kontakty.html" {popup} class="btn btn-primary">Оставить заявку {ICON_ARROW}</a>
    </div>
  </div>
</section>

</main>

<!-- chrome:footer -->{chrome['footer']}<!-- /chrome:footer -->
<!-- chrome:bottom -->{chrome['bottom']}<!-- /chrome:bottom -->
</body>
</html>
"""


# ------------------------------------------------------------------ main
def replace_block(text, name, content):
    pat = re.compile(r"(<!-- gen:%s -->).*?(<!-- /gen:%s -->)" % (name, name), re.S)
    if not pat.search(text):
        raise SystemExit(f"katalog.html: нет маркеров gen:{name}")
    return pat.sub(lambda m: m.group(1) + "\n" + content + "\n" + m.group(2), text)


def main():
    raw = json.load(open(os.path.join(ROOT, "data", "espa-raw.json"), encoding="utf-8"))
    espa = espa_products(raw) + extra_products()
    hidro = hidrostal_products()
    allp = espa + hidro
    chrome = chrome_blocks()
    os.makedirs(os.path.join(ROOT, "product"), exist_ok=True)
    keep = {os.path.basename(p["file"]) for p in allp}
    for f in os.listdir(os.path.join(ROOT, "product")):  # убрать страницы снятых с сайта серий
        if f.endswith(".html") and f not in keep:
            os.remove(os.path.join(ROOT, "product", f))
            print("удалена", f)
    for p in allp:
        related = [r for r in allp if r["brand"] == p["brand"] and r["category"] == p["category"] and r["slug"] != p["slug"]]
        with open(os.path.join(ROOT, p["file"]), "w", encoding="utf-8") as f:
            f.write(product_page(p, related, chrome))
    kat = os.path.join(ROOT, "katalog.html")
    text = open(kat, encoding="utf-8").read()
    text = replace_block(text, "cats-espa", cat_tiles("espa", espa_categories(), espa))
    text = replace_block(text, "cats-hidrostal", cat_tiles("hidrostal", CD.HIDROSTAL_CATEGORIES, hidro))
    text = replace_block(text, "fcats-espa", filter_cats("espa", espa_categories(), espa))
    text = replace_block(text, "fcats-hidrostal", filter_cats("hidrostal", CD.HIDROSTAL_CATEGORIES, hidro))
    order = {k: i for i, (k, _, _) in enumerate(espa_categories() + CD.HIDROSTAL_CATEGORIES)}
    text = replace_block(text, "products", product_grid(sorted(allp, key=lambda p: (p["brand"] != "espa", order[p["category"]]))))
    text = replace_block(text, "docs", docs_section())
    text = re.sub(r"(<span data-total>)\d+(</span>)", lambda m: f"{m.group(1)}{len(allp)}{m.group(2)}", text)
    open(kat, "w", encoding="utf-8").write(text)
    json.dump([{k: v for k, v in p.items() if k != "curves"} | {"curve_models": list(p["curves"])} for p in allp],
              open(os.path.join(ROOT, "data", "catalog.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"ESPA: {len(espa)} · Hidrostal: {len(hidro)} · страниц: {len(allp)}")


if __name__ == "__main__":
    main()
