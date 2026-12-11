"""Chercheur de « winning products » sur Amazon.fr, à partir des données Keepa.

Pourquoi Keepa et pas un scraper : Amazon interdit le scraping dans ses conditions
d'utilisation et bloque les robots ; Keepa vend légalement l'historique des ventes,
prix, avis et vendeurs de 500+ millions de produits Amazon.

Ce que fait le script :
  1. pour chaque catégorie de config.json, interroge le « Product Finder » de Keepa avec
     tes filtres (prix, classement des ventes, ventes/mois, avis, note, vendeurs, poids) ;
  2. récupère le détail des produits trouvés (statistiques sur 90 jours) ;
  3. calcule un score 0-100 : demande, tendance, concurrence, vendeurs, prix, poids ;
  4. calcule le PRIX D'ACHAT MAXIMUM (livré) pour garder ta marge cible après
     TVA, commission Amazon, frais FBA et publicité ;
  5. signale les risques : marque déposée, catégorie à certification (jouets, électrique…),
     Amazon vendeur direct ;
  6. écrit resultats/winning_products_AAAA-MM-JJ.csv et un rapport HTML triable.

Usage :
  export KEEPA_API_KEY=xxxx
  python finder.py                 # recherche réelle (consomme des jetons Keepa)
  python finder.py --demo          # données fictives, pour tester sans clé
  python finder.py --categories "Animalerie" "Jardin" --top 30
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import math
import os
import random
import sys
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
OUT = ROOT / "data"

# Index des séries Keepa (keepa.constants.csv_indices)
AMAZON, NEW, SALES, COUNT_NEW, RATING, COUNT_REVIEWS = 0, 1, 3, 11, 16, 17


def log(*a):
    print(*a, file=sys.stderr, flush=True)


@dataclass
class Product:
    asin: str
    title: str
    brand: str
    category: str
    price_eur: float
    sales_rank: int
    rank_avg90: int | None
    monthly_sold: int | None
    reviews: int
    rating: float
    new_offers: int
    amazon_sells: bool
    weight_g: int | None
    url: str
    score: float = 0.0
    parts: dict = field(default_factory=dict)
    max_buy_cost_eur: float = 0.0
    fba_fee_eur: float = 0.0
    net_per_sale_eur: float = 0.0
    risks: list = field(default_factory=list)


# ---------------------------------------------------------------- Keepa

def stat(p: dict, key: str, idx: int) -> int | None:
    arr = (p.get("stats") or {}).get(key)
    if not arr or idx >= len(arr):
        return None
    v = arr[idx]
    return None if v is None or v < 0 else int(v)


def parse(p: dict, category: str) -> Product | None:
    price = stat(p, "current", NEW) or stat(p, "current", AMAZON)
    rank = stat(p, "current", SALES)
    if not price or not rank:
        return None
    rating_raw = stat(p, "current", RATING)
    domain_host = "www.amazon.fr"
    return Product(
        asin=p["asin"],
        title=(p.get("title") or "").strip(),
        brand=(p.get("brand") or "").strip(),
        category=category,
        price_eur=round(price / 100, 2),
        sales_rank=rank,
        rank_avg90=stat(p, "avg90", SALES),
        monthly_sold=p.get("monthlySold") if (p.get("monthlySold") or 0) > 0 else None,
        reviews=stat(p, "current", COUNT_REVIEWS) or 0,
        rating=round((rating_raw or 0) / 10, 1),
        new_offers=stat(p, "current", COUNT_NEW) or 0,
        amazon_sells=(stat(p, "current", AMAZON) or 0) > 0,
        weight_g=p.get("packageWeight") or p.get("itemWeight") or None,
        url=f"https://{domain_host}/dp/{p['asin']}",
    )


def finder_params(root_cat: int) -> dict:
    f = CFG["filters"]
    return {
        "rootCategory": [str(root_cat)],
        "productType": [0],
        "current_NEW_gte": int(f["price_min_eur"] * 100),
        "current_NEW_lte": int(f["price_max_eur"] * 100),
        "current_SALES_gte": 1,
        "current_SALES_lte": f["max_sales_rank"],
        "monthlySold_gte": f["min_monthly_sold"],
        "current_COUNT_REVIEWS_lte": f["max_reviews"],
        "current_RATING_gte": int(f["min_rating"] * 10),
        "current_COUNT_NEW_lte": f["max_new_offers"],
        "packageWeight_lte": f["max_package_weight_g"],
        "isAdultProduct": False,
        "sort": [["monthlySold", "desc"]],
    }


def fetch_real(categories: list[str]) -> list[Product]:
    import keepa

    key = os.environ.get("KEEPA_API_KEY")
    if not key:
        sys.exit("Ajoute ta clé : export KEEPA_API_KEY=...  (ou lance avec --demo)")
    api = keepa.Keepa(key)
    domain = CFG["domain"]
    out: list[Product] = []
    for name in categories:
        cats = api.search_for_categories(name, domain=domain)
        roots = [(cid, c) for cid, c in cats.items() if not c.get("parent")]
        if not roots:
            roots = list(cats.items())
        if not roots:
            log(f"Catégorie introuvable : {name}")
            continue
        cid, c = roots[0]
        log(f"[{c.get('name', name)}] recherche… (jetons restants : {api.tokens_left})")
        asins = api.product_finder(finder_params(int(cid)), domain=domain, n_products=CFG["products_per_category"])
        if not asins:
            log("  aucun produit ne passe les filtres")
            continue
        products = api.query(asins, domain=domain, stats=90, rating=True, history=False, progress_bar=False)
        found = [x for x in (parse(p, c.get("name", name)) for p in products) if x]
        log(f"  {len(found)} produits")
        out += found
    return out


def fetch_demo(categories: list[str]) -> list[Product]:
    """Données inventées pour tester le pipeline sans clé Keepa."""
    rnd = random.Random(7)
    nouns = ["Organisateur", "Distributeur", "Support", "Tapis", "Boîte", "Lampe solaire", "Gourde", "Brosse", "Panier", "Coussin"]
    adj = ["pliable", "magnétique", "en bambou", "anti-dérapant", "XXL", "isotherme", "réglable", "compact"]
    out = []
    for ci, cat in enumerate(categories):
        for i in range(25):
            rank = int(10 ** rnd.uniform(2.3, 4.5))
            raw = {
                "asin": f"DEMO{ci:02d}{i:04d}",
                "title": f"{rnd.choice(nouns)} {rnd.choice(adj)} — exemple {i + 1}",
                "brand": rnd.choice(["", "", "Generic", "HomeLux", "Brandix"]),
                "monthlySold": rnd.choice([100, 200, 300, 500, 800, 1000, 2000]),
                "packageWeight": rnd.randint(120, 1900),
                "stats": {
                    "current": [rnd.choice([-1, -1, -1, 2499])] + [rnd.randint(1500, 5900), -1, rank] + [-1] * 7
                               + [rnd.randint(1, 12), -1, -1, -1, -1, rnd.randint(40, 49), rnd.randint(5, 390)],
                    "avg90": [-1, -1, -1, int(rank * rnd.uniform(0.7, 1.6))],
                },
            }
            p = parse(raw, cat)
            if p:
                out.append(p)
    return out


# ---------------------------------------------------------------- score et marges

def fba_fee(weight_g: int | None) -> float:
    w = weight_g or 1000
    return next(fee for limit, fee in CFG["economics"]["fba_fee_eur_by_weight"] if w <= limit)


def economics(p: Product) -> None:
    e = CFG["economics"]
    price_ht = p.price_eur / (1 + e["vat_rate"])
    p.fba_fee_eur = fba_fee(p.weight_g)
    fees = p.price_eur * e["referral_fee_rate"] + p.fba_fee_eur + p.price_eur * e["ads_rate"]
    net = price_ht - fees                              # ce qui reste avant le coût d'achat
    p.net_per_sale_eur = round(net, 2)
    p.max_buy_cost_eur = round(max(0.0, net - price_ht * e["target_margin_rate"]), 2)


def score(p: Product) -> None:
    f = CFG["filters"]
    demand = (math.log10(p.monthly_sold) / 4) if p.monthly_sold else max(0.0, 1 - math.log10(p.sales_rank) / 5)
    trend = 0.5
    if p.rank_avg90:  # classement plus petit qu'il y a 90 jours = ventes en hausse
        trend = min(1.0, max(0.0, 0.5 + (p.rank_avg90 - p.sales_rank) / max(p.rank_avg90, 1)))
    competition = 1 - min(p.reviews / max(f["max_reviews"], 1), 1)
    sellers = 1 - min(p.new_offers / max(f["max_new_offers"], 1), 1)
    mid = (f["price_min_eur"] + f["price_max_eur"]) / 2
    price_fit = max(0.0, 1 - abs(p.price_eur - mid) / (mid - f["price_min_eur"] + 1e-9) * 0.6)
    weight = 1 - min((p.weight_g or 1000) / f["max_package_weight_g"], 1)
    parts = {"demand": min(demand, 1), "trend": trend, "competition": competition, "sellers": sellers,
             "price_fit": price_fit, "weight": weight}
    total = sum(CFG["weights"][k] * v for k, v in parts.items())
    if p.amazon_sells:
        total *= 0.6  # Amazon vendeur direct : buy box quasi impossible à gagner
    if p.max_buy_cost_eur < 3:
        total *= 0.5  # pas assez de marge pour acheter le produit, même en gros
    p.parts = {k: round(v, 2) for k, v in parts.items()}
    p.score = round(100 * total, 1)


def risks(p: Product) -> None:
    title = p.title.lower()
    if p.brand and p.brand.lower() not in ("generic", "générique", "sans marque", "unbranded"):
        p.risks.append(f"Marque « {p.brand} » : ne pas copier, trouver un produit générique équivalent")
    hits = [k for k in CFG["risky_keywords"] if k in title]
    if hits:
        p.risks.append("Certification probable (CE/normes) : " + ", ".join(hits))
    if p.amazon_sells:
        p.risks.append("Amazon vend lui-même ce produit")
    if p.max_buy_cost_eur < 3:
        p.risks.append("Marge trop faible après frais")


# ---------------------------------------------------------------- sorties

COLS = ["score", "asin", "title", "brand", "category", "price_eur", "monthly_sold", "sales_rank", "rank_avg90",
        "reviews", "rating", "new_offers", "weight_g", "net_per_sale_eur", "max_buy_cost_eur", "risks", "url"]


def write_csv(rows: list[Product], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(COLS)
        for p in rows:
            d = asdict(p)
            d["risks"] = " | ".join(p.risks)
            w.writerow([d[c] for c in COLS])


def write_html(rows: list[Product], path: Path, demo: bool) -> None:
    e = html.escape
    trs = "".join(
        f"<tr><td class=n>{p.score}</td><td><a href='{e(p.url)}' target=_blank rel=noopener>{e(p.title[:90])}</a>"
        f"<div class=m>{e(p.category)} · {e(p.brand or 'sans marque')} · {p.asin}</div>"
        + (f"<div class=r>{'<br>'.join(e(r) for r in p.risks)}</div>" if p.risks else "")
        + f"</td><td class=n>{p.price_eur:.2f}</td><td class=n>{p.monthly_sold or '—'}</td><td class=n>{p.sales_rank}</td>"
        f"<td class=n>{p.reviews}</td><td class=n>{p.rating}</td><td class=n>{p.new_offers}</td>"
        f"<td class=n><b>{p.max_buy_cost_eur:.2f}</b></td></tr>"
        for p in rows)
    path.write_text(f"""<!DOCTYPE html><html lang=fr><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Winning products Amazon.fr — {date.today():%d/%m/%Y}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;margin:0;padding:20px;color:#111}}h1{{font-size:24px;margin:0 0 6px}}
.w{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;min-width:860px}}th,td{{padding:9px 8px;border-bottom:1px solid #e5e5e5;vertical-align:top;text-align:left}}
th{{cursor:pointer;background:#f6f6f4;position:sticky;top:0;font-size:13px}}.n{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
.m{{color:#666;font-size:12.5px}}.r{{color:#b3261e;font-size:12.5px;margin-top:4px}}.demo{{background:#fff3cd;padding:8px 12px;margin:10px 0}}a{{color:#0b57d0}}</style>
<h1>Winning products · Amazon.fr</h1><p class=m>{len(rows)} produits · généré le {date.today():%d/%m/%Y} · clique sur un en-tête pour trier.
« Achat max » = prix d'achat livré maximum pour garder {int(CFG['economics']['target_margin_rate']*100)} % de marge après TVA, commission, FBA et pub.</p>
{"<p class=demo>Données FICTIVES (mode --demo) : uniquement pour tester l'outil.</p>" if demo else ""}
<div class=w><table id=t><thead><tr><th>Score</th><th>Produit</th><th>Prix €</th><th>Ventes/mois</th><th>Classement</th><th>Avis</th><th>Note</th><th>Vendeurs</th><th>Achat max €</th></tr></thead><tbody>{trs}</tbody></table></div>
<script>document.querySelectorAll('th').forEach((th,i)=>th.onclick=()=>{{const b=document.querySelector('#t tbody'),r=[...b.rows],asc=th.dataset.a!=='1';th.dataset.a=asc?'1':'0';
r.sort((x,y)=>{{const a=x.cells[i].innerText,c=y.cells[i].innerText,na=parseFloat(a.replace(',','.')),nc=parseFloat(c.replace(',','.'));return (isNaN(na)||isNaN(nc)?a.localeCompare(c):na-nc)*(asc?1:-1)}});r.forEach(x=>b.appendChild(x))}})</script></html>""",
                    encoding="utf-8")


def write_json(rows: list[Product], path: Path, demo: bool, categories: list[str]) -> None:
    from datetime import datetime, timezone
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "demo": demo,
        "domain": CFG["domain"],
        "categories": categories,
        "filters": CFG["filters"],
        "economics": CFG["economics"],
        "weights": CFG["weights"],
        "risky_keywords": CFG["risky_keywords"],
        "products": [asdict(p) for p in rows],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description="Winning products Amazon.fr via Keepa")
    ap.add_argument("--demo", action="store_true", help="données fictives, sans clé Keepa")
    ap.add_argument("--auto", action="store_true", help="mode démo automatique si KEEPA_API_KEY est absente")
    ap.add_argument("--categories", nargs="*", default=CFG["categories"])
    ap.add_argument("--top", type=int, default=CFG["top_n_report"])
    a = ap.parse_args()
    if a.auto and not os.environ.get("KEEPA_API_KEY"):
        log("Pas de clé KEEPA_API_KEY : données de démonstration.")
        a.demo = True
    if isinstance(a.categories, list) and len(a.categories) == 1 and "," in a.categories[0]:
        a.categories = [c.strip() for c in a.categories[0].split(",") if c.strip()]

    products = fetch_demo(a.categories) if a.demo else fetch_real(a.categories)
    seen, rows = set(), []
    for p in products:
        if p.asin in seen:
            continue
        seen.add(p.asin)
        economics(p)
        score(p)
        risks(p)
        rows.append(p)
    rows.sort(key=lambda p: p.score, reverse=True)
    rows = rows[: a.top]
    OUT.mkdir(exist_ok=True)
    (OUT / "history").mkdir(exist_ok=True)
    write_json(rows, OUT / "latest.json", a.demo, a.categories)
    if not a.demo:
        write_json(rows, OUT / "history" / f"{date.today():%Y-%m-%d}.json", a.demo, a.categories)
    write_csv(rows, OUT / "latest.csv")
    write_html(rows, OUT / "rapport.html", a.demo)
    log(f"{len(rows)} produits → {OUT}/latest.json, latest.csv, rapport.html")
    for p in rows[:10]:
        log(f"{p.score:5.1f}  {p.price_eur:6.2f} €  achat max {p.max_buy_cost_eur:5.2f} €  {p.title[:60]}")


if __name__ == "__main__":
    main()
