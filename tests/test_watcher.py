"""Offline test. HTML je sestavená maketa karty Bazoše; část titulků je z reálných inzerátů, zbytek jsou hraniční případy."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
import watcher

CARD = """<div class="inzeraty inzeratyflex">
<div class="inzeratynadpis"><a href="/inzerat/{i}/x.php"><img src="x.jpg"></a>
<h2 class="nadpis"><a href="/inzerat/{i}/x.php">{title}</a></h2>
<span class="velikost10">- TOP - [15.10. 2026]</span><br><div class="popis">{text}</div></div>
<div class="inzeratycena"><b>{price}</b></div>
<div class="inzeratylok">Praha 6<br>160 00</div></div>"""

# (kategorie, titulek, cena, popis, má projít)
CASES = [
    ("auta", "Peugeot 206 SW 1.4Hdi", "20 000 Kč", "STK 6/2027", True),
    ("auta", "Peugeot 206 SW 1.6 80kw + LPG na ND bez stk", "15 000 Kč", "", False),
    ("auta", "Peugeot 206 GTI 2.0i S16 ,nemux, na díly", "99 Kč", "", False),
    ("auta", "Peugeot 206 CC 1.6 80kw", "55 600 Kč", "", False),
    ("auta", "PEUGEOT BOXER L2H3 2.2HDi", "25 000 Kč", "", False),
    ("auta", "Audi 80 B4 na díly, pojízdné", "12 000 Kč", "", True),
    ("auta", "Audi 80 na díly, nepojízdné", "12 000 Kč", "", False),
    ("auta", "Koupím Renault Twingo", "10 000 Kč", "", False),
    ("e36", "BMW E36 316i/318i M40/M43 středový díl komplet", "1 000 Kč", "", True),
    ("e36", "BMW E36 Coupe DRIFT", "165 000 Kč", "", False),
    ("kola", "Alu kola 5x120 R16", "4 500 Kč", "", True),
    ("kola", "Alu kola BMW 5x120 R18", "4 500 Kč", "", False),
]


class WatcherTest(unittest.TestCase):
    def test_parse(self):
        ad = watcher.parse_listing(CARD.format(i=123, title="Peugeot 206", text="popis",
                                   price="35 000 Kč"), "https://auto.bazos.cz/peugeot/")[0]
        self.assertEqual((ad.id, ad.price, ad.date, ad.location),
                         ("123", 35000, "15.10. 2026", "Praha 6 160 00"))
        self.assertEqual(ad.url, "https://auto.bazos.cz/inzerat/123/x.php")

    def test_filters(self):
        for n, (cat, title, price, text, ok) in enumerate(CASES):
            page = CARD.format(i=n, title=title, price=price, text=text)
            ad = watcher.parse_listing(page, "https://auto.bazos.cz/")[0]
            reason = watcher.reject_reason(ad, config.CATEGORIES[cat])
            print(f"{'✅' if reason is None else '✖ '} {title} | {price} {reason or ''}")
            with self.subTest(title=title):
                self.assertEqual(reason is None, ok, reason)


if __name__ == "__main__":
    unittest.main()
