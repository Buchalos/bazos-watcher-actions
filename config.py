"""Nastavení hlídače. Regexy se porovnávají s textem BEZ diakritiky a malými písmeny."""

USER_AGENT = "bazos-watcher/1.0 (osobni hlidac inzeratu)"
REQUEST_DELAY = (3.0, 8.0)   # náhodná pauza mezi požadavky (s)
MAX_SEEN = 5000              # kolik ID inzerátů držet ve state.json
MAX_MESSAGES_PER_RUN = 15    # zbytek se pošle v dalším běhu
BLOCK_BACKOFF = 3600         # pauza po HTTP 403/429 (s)

# Inzeráty "koupím/sháním" (kontroluje se titulek a začátek popisu)
WANTED = r"\b(koupim|shanim|poptavam|vykup\w*|vykoupim|hledam(?! nov))\b"

BRANDS = ["audi", "peugeot", "citroen", "renault"]

CATEGORIES = {
    "auta": {
        "label": "🚗 Auto",
        # Značkové rubriky = celá auta, díly mají na Bazoši vlastní rubriku. 2 stránky po 20.
        "urls": [f"https://auto.bazos.cz/{b}/{p}" for b in BRANDS for p in ("", "20/")],
        "include_in": "title",
        "include": [
            r"\baudi\s*(b[1-4]\s*)?(80|90|100)\b(?!\s*kw)",
            r"\baudi\s*a3\b",
            r"\baudi\s*a4\b",
            r"\bpeugeot\s*(106|206|306)(?!\d)",
            r"\bsaxo\b",
            r"\btwingo",
        ],
        # novější generace A3/A4
        "exclude_title": [
            r"\ba4\b.*(\bb[6-9]\b|(r\.?\s?v\.?|rok)\D{0,6}20(0[2-9]|[12]\d))",
            r"\ba3\b.*(\b8[pvy]\b|(r\.?\s?v\.?|rok)\D{0,6}20(0[4-9]|[12]\d))",
            r"^(motor|prevodovka|svetl|dvere|kola|disky|alu|pneu|sada|naraznik|kapota|sedack|nd\b|dily)",
        ],
        "blacklist": [r"\b(auto)?vrak", r"bez (tp\b|techn\w* prukaz)", r"nahradni dily", r"pronajem"],
        # tyhle zahodit, jen pokud inzerát neříká, že je auto pojízdné
        "blacklist_unless_drivable": [r"na (nahradni )?dily", r"na nd\b", r"nebo dily"],
        "min_price": 3000,       # pod tím jde skoro vždy o díl
        "max_price": 30000,
        "allow_unknown_price": True,   # "Dohodou"
        "check_detail": True,    # u nové shody projít i celý popis
    },
    "e36": {
        "label": "🔧 E36",
        "urls": [f"https://auto.bazos.cz/?hledat={q}&hlokalita=&kitx=ano" for q in (
            "bmw+e36", "e36+compact", "m43b16", "shortshifter+e36",
            "hydraulick%C3%A1+ru%C4%8Dka", "hydro+ru%C4%8Dka")],
        "include_in": "all",
        "include": [r"\be36\b", r"m43b16", r"hydr\w* (rucni )?(rucka|brzda)", r"hydrorucka"],
        "max_price": 20000,      # odfiltruje drahá celá auta; None = bez limitu
        "allow_unknown_price": True,
    },
    "kola": {
        "label": "🛞 Kola 5x120",
        "urls": [f"https://auto.bazos.cz/?hledat={q}&hlokalita=&kitx=ano" for q in (
            "5x120", "5x120+r15", "5x120+r16")],
        "include_in": "all",
        "include": [r"\b5\s?[x×*]\s?120\b"],
        # větší než R16 zahodit, pokud se zároveň nezmiňuje R15/R16
        "wheel_sizes": (15, 16),
        "max_price": 8000,
        "allow_unknown_price": True,
    },
}
