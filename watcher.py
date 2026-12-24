#!/usr/bin/env python3
"""Hlídač inzerátů Bazoš.cz -> Telegram. Jedno spuštění = jedna kontrola."""
from __future__ import annotations

import argparse
import html
import json
import logging
import os
import random
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

import config

BASE = Path(__file__).resolve().parent
ENV = BASE / ".env"
log = logging.getLogger("watcher")


@dataclass
class Ad:
    id: str
    title: str
    price: int | None
    price_text: str
    location: str
    date: str
    url: str
    snippet: str


class Blocked(Exception):
    pass


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


def parse_price(text: str) -> int | None:
    if "zdarma" in text.lower():
        return 0
    m = re.search(r"(\d[\d\s.]*)\s*Kč", text)
    return int(re.sub(r"\D", "", m.group(1))) if m else None


def parse_listing(page: str, page_url: str) -> list[Ad]:
    soup = BeautifulSoup(page, "html.parser")
    ads = []
    for card in soup.select("div.inzeraty.inzeratyflex"):
        link = card.select_one("h2.nadpis a[href]")
        if not link:
            continue
        url = urljoin(page_url, link["href"])
        found = re.search(r"/inzerat/(\d+)/", url)
        if not found:
            continue

        def text(selector: str) -> str:
            el = card.select_one(selector)
            return el.get_text(" ", strip=True) if el else ""

        head = text(".inzeratynadpis") or card.get_text(" ", strip=True)
        date = re.search(r"\[\s*(\d{1,2}\.\s?\d{1,2}\.\s?\d{4})\s*\]", head)
        price_text = text("div.inzeratycena")
        ads.append(Ad(found.group(1), link.get_text(strip=True), parse_price(price_text),
                      price_text or "neuvedena", text("div.inzeratylok"),
                      date.group(1) if date else "?", url, text("div.popis")))
    return ads


def reject_reason(ad: Ad, cat: dict, extra_text: str = "") -> str | None:
    """None = inzerát prošel filtry."""
    title = norm(ad.title)
    full = norm(f"{ad.title} {ad.snippet} {extra_text}")
    where = title if cat["include_in"] == "title" else full
    if not any(re.search(p, where) for p in cat["include"]):
        return "nesedí klíčové slovo"
    if re.search(config.WANTED, title) or re.search(config.WANTED, norm(ad.snippet)[:60]):
        return "poptávka"
    if any(re.search(p, title) for p in cat.get("exclude_title", [])):
        return "vyřazený titulek"
    if any(re.search(p, full) for p in cat.get("blacklist", [])):
        return "blacklist"
    drivable = re.search(r"(?<!ne)pojizdn", full)
    if not drivable and any(re.search(p, full) for p in cat.get("blacklist_unless_drivable", [])):
        return "na díly"
    if ad.price is None:
        if not cat.get("allow_unknown_price", True):
            return "bez ceny"
    elif ad.price < (cat.get("min_price") or 0):
        return "moc levné"
    elif cat.get("max_price") is not None and ad.price > cat["max_price"]:
        return "moc drahé"
    if "wheel_sizes" in cat:
        sizes = {int(s) for s in re.findall(r"(?:\br|\bz?r\s|\d/\d\d\s?r)(1[3-9]|2[0-2])\b", full)}
        sizes |= {int(s) for s in re.findall(r"\b(1[3-9]|2[0-2])\s?(?:\"|''|palc)", full)}
        if sizes and not sizes & set(cat["wheel_sizes"]):
            return "jiný rozměr"
    return None


def fetch(session: requests.Session, url: str) -> str:
    r = session.get(url, timeout=20)
    if r.status_code in (403, 429):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def pause() -> None:
    time.sleep(random.uniform(*config.REQUEST_DELAY))


def detail_text(session: requests.Session, ad: Ad) -> str:
    try:
        pause()
        el = BeautifulSoup(fetch(session, ad.url), "html.parser").select_one("div.popisdetail")
        return el.get_text(" ", strip=True) if el else ""
    except requests.RequestException as e:
        log.warning("Detail %s se nenačetl: %s", ad.id, e)
        return ""


def telegram(method: str, **data) -> dict:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Chybí TELEGRAM_BOT_TOKEN v .env")
    for _ in range(3):
        try:
            body = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                                 data=data, timeout=20).json()
        except (requests.RequestException, ValueError) as e:
            # text výjimky obsahuje URL s tokenem, nesmí do logu
            raise RuntimeError(f"Telegram nedostupný ({type(e).__name__})") from None
        if body.get("ok"):
            return body
        wait = body.get("parameters", {}).get("retry_after")
        if not wait:
            raise RuntimeError(f"Telegram: {body.get('description')}")
        time.sleep(wait + 1)
    raise RuntimeError("Telegram: příliš mnoho požadavků")


def send(text: str) -> None:
    telegram("sendMessage", chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
             text=text, parse_mode="HTML")


def format_message(ad: Ad, label: str) -> str:
    e = html.escape
    return (f"{label}\n<b>{e(ad.title)}</b>\n💰 <b>{e(ad.price_text)}</b>\n"
            f"📍 {e(ad.location or '?')}\n📅 {e(ad.date)}\n"
            f'<a href="{e(ad.url)}">Otevřít inzerát</a>')


class State:
    """Stav v state.json (verzuje se v repozitáři). Zapisuje se po každé změně."""

    def __init__(self, path: Path):
        self.path = path
        # poškozený soubor záměrně shodí běh, ať se stav tiše nevynuluje
        data = json.loads(path.read_text("utf-8")) if path.exists() else {}
        self.seen = dict.fromkeys(data.get("seen", []))     # ID v pořadí přidání
        self.seeded = set(data.get("seeded", []))
        self.meta = data.get("meta", {})

    def save(self) -> None:
        data = {"seen": list(self.seen)[-config.MAX_SEEN:],
                "seeded": sorted(self.seeded), "meta": self.meta}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=0) + "\n", "utf-8")
        tmp.replace(self.path)

    def mark(self, ad_id: str) -> None:
        self.seen[ad_id] = None
        self.save()

    def set(self, key: str, value: float) -> None:
        self.meta[key] = value
        self.save()


def warn(state: State, text: str) -> None:
    """Varování do Telegramu nejvýš jednou denně."""
    log.error(text)
    if time.time() - state.meta.get("last_warning", 0) > 86400:
        try:
            send(f"⚠️ Hlídač Bazoše: {html.escape(text)}")
            state.set("last_warning", time.time())
        except RuntimeError as e:
            log.error("%s", e)


def run(args: argparse.Namespace) -> int:
    dry = args.dry_run
    state = None if dry else State(BASE / "state.json")
    if state and time.time() < state.meta.get("blocked_until", 0):
        log.info("Po blokaci ještě čekám, přeskakuji.")
        return 0

    session = requests.Session()
    session.headers["User-Agent"] = config.USER_AGENT
    total = sent = seeded_count = 0
    first_run = state is not None and not state.seeded
    handled: set[str] = set()

    for name, cat in config.CATEGORIES.items():
        urls = cat["urls"][:1] if args.quick else cat["urls"]
        matches, rejected = {}, {}
        for url in urls:
            try:
                ads = parse_listing(fetch(session, url), url)
            except Blocked as e:
                if state:
                    state.set("blocked_until", time.time() + config.BLOCK_BACKOFF)
                    warn(state, f"Bazoš blokuje požadavky ({e}), dávám si pauzu.")
                else:
                    log.error("Bazoš blokuje požadavky: %s", e)
                return 1
            except requests.RequestException as e:
                log.warning("%s: %s", url, e)
                pause()
                continue
            total += len(ads)
            # nová URL se napoprvé jen zapíše, bez zpráv
            seeding = state is not None and (args.seed or url not in state.seeded)
            for ad in ads:
                reason = reject_reason(ad, cat)
                if reason:
                    rejected[ad.id] = (ad, reason)
                    continue
                matches[ad.id] = ad
                if state is None or ad.id in handled or ad.id in state.seen:
                    continue
                if seeding:
                    state.mark(ad.id)
                    seeded_count += 1
                    continue
                if sent >= config.MAX_MESSAGES_PER_RUN:
                    continue
                handled.add(ad.id)
                if cat.get("check_detail"):
                    try:
                        extra = detail_text(session, ad)
                    except Blocked as e:
                        state.set("blocked_until", time.time() + config.BLOCK_BACKOFF)
                        warn(state, f"Bazoš blokuje požadavky ({e}), dávám si pauzu.")
                        return 1
                    if extra and reject_reason(ad, cat, extra):
                        state.mark(ad.id)
                        continue
                try:
                    send(format_message(ad, cat["label"]))
                except RuntimeError as e:
                    log.error("%s", e)   # neoznačíme, zkusí se příště
                    continue
                state.mark(ad.id)
                sent += 1
                log.info("Odesláno [%s] %s | %s", name, ad.title, ad.url)
                time.sleep(1)
            if seeding and total:
                state.seeded.add(url)
                state.save()
            pause()

        log.info("[%s] prošlo filtrem: %d, vyřazeno: %d", name, len(matches), len(rejected))
        if dry:
            for ad in list(matches.values())[:5]:
                print(f"  ✅ {ad.title} | {ad.price_text} | {ad.location} | {ad.date}\n     {ad.url}")
            for ad, reason in list(rejected.values())[:3]:
                print(f"  ✖  {ad.title} | {ad.price_text}  ({reason})")

    if total == 0:
        msg = "Nenačetl se ani jeden inzerát. Změnilo se HTML, blokace, nebo nejde internet?"
        if state:
            warn(state, msg)
        else:
            log.error(msg)
        return 1
    if first_run and seeded_count:
        try:
            send(f"✅ Hlídač běží. Zapsáno {seeded_count} stávajících inzerátů, pošlu jen nové.")
        except RuntimeError as e:
            log.error("%s", e)
    log.info("Hotovo: načteno %d, odesláno %d, zapsáno bez zprávy %d", total, sent, seeded_count)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true", help="jen vypsat, bez Telegramu a databáze")
    p.add_argument("--quick", action="store_true", help="jen první URL z každé kategorie")
    p.add_argument("--seed", action="store_true", help="zapsat vše stávající bez zpráv")
    p.add_argument("--test-telegram", action="store_true")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(ENV)

    try:
        if args.test_telegram:
            send("👋 Test: hlídač Bazoše umí posílat zprávy.")
            return 0
        return run(args)
    except RuntimeError as e:
        log.error("%s", e)
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
