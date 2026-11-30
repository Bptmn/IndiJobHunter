"""Build `src/indijobhunter/domain/cities.tsv.gz`, the city table the home area is placed with.

It reads GeoNames' `cities15000` (every city of 15,000 people or more, about 34,000) and its
first-level regions, both under CC BY 4.0 (https://www.geonames.org), and keeps for each city its
id, name, region, country, coordinates, population and the other names it is written with in a
Latin script ("Varsovie", "Köln"), which offers use. Run it again to bring the table up to date:

    uv run python scripts/build_city_table.py
"""

import csv
import gzip
import io
import re
import sys
import urllib.request
import zipfile
from datetime import UTC, datetime
from pathlib import Path

GEONAMES = "https://download.geonames.org/export/dump"
# A city's section: GeoNames' feature code for one (Lyon's arrondissements), or a name holding a
# number alone ("Paris 16 Passy", "Marseille 01", "Seen (Kreis 3)"), as GeoNames files some of
# them as cities. No offer is placed by one, and their other names ("Passy", "Opéra") would hide
# the towns that share them. The entries GeoNames marks as duplicates go too.
CITY_SECTION = "PPLX"
SECTION_NAME = re.compile(r"\b\d+\b|DUPLICATE OF")
TABLE = Path(__file__).resolve().parents[1] / "src/indijobhunter/domain/cities.tsv.gz"
# What a name may hold besides letters: spaces, apostrophes (typographic too), dots, hyphens.
NAME_MARKS = frozenset(" '.-" + chr(0x2019))


def is_latin_name(name: str) -> bool:
    """A name as a Latin-script language writes it: a capital first, then letters with or without
    accents (Latin blocks only) and the marks above. It leaves out the other scripts, their
    lower-case romanisations ("aisakaladesa") and the airport codes ("ALV"), which no offer
    writes."""
    latin = all(
        char in NAME_MARKS
        or (char.isalpha() and (ord(char) < 0x250 or 0x1E00 <= ord(char) < 0x1F00))
        for char in name
    )
    return latin and name[:1].isupper() and not name.isupper()


def download(name: str) -> bytes:
    # GeoNames is reached directly, never through the environment's proxies.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f"{GEONAMES}/{name}", timeout=120) as response:
        data: bytes = response.read()
        return data


def main() -> None:
    regions = {}
    for line in download("admin1CodesASCII.txt").decode("utf-8").splitlines():
        code, name, _ascii_name, _geoname_id = line.split("\t")
        regions[code] = name
    with zipfile.ZipFile(io.BytesIO(download("cities15000.zip"))) as archive:
        rows = archive.read("cities15000.txt").decode("utf-8").splitlines()
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE)
    kept = 0
    for line in rows:
        field = line.split("\t")
        if field[7] == CITY_SECTION or SECTION_NAME.search(field[1]):
            continue
        kept += 1
        name, ascii_name, country, admin1 = field[1], field[2], field[8], field[10]
        names = [ascii_name, *(n for n in field[3].split(",") if is_latin_name(n))]
        others = [other for other in dict.fromkeys(names) if other != name]
        writer.writerow(
            [
                field[0],
                name,
                regions.get(f"{country}.{admin1}", ""),
                country,
                f"{float(field[4]):.4f}",
                f"{float(field[5]):.4f}",
                field[14],
                "|".join(others),
            ]
        )
    header = (
        "# From GeoNames (https://www.geonames.org): cities15000 and admin1CodesASCII, under CC BY "
        "4.0 (https://creativecommons.org/licenses/by/4.0/).\n"
        "# Modified: city sections left out, columns and names in other scripts dropped; built "
        f"{datetime.now(UTC):%Y-%m-%d} by scripts/build_city_table.py.\n"
        "# id\tname\tregion\tcountry\tlatitude\tlongitude\tpopulation\tother names\n"
    )
    TABLE.write_bytes(gzip.compress((header + out.getvalue()).encode("utf-8"), mtime=0))
    sys.stdout.write(f"{kept} cities written to {TABLE}\n")


if __name__ == "__main__":
    main()
