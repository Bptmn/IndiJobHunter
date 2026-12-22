"""Countries and regions as stable codes: where a user can work, where an offer is, where a remote
offer limits its candidates.

Codes, not names, so that a place compares whatever the language it was written in, and the
interface shows it in its own language: a country is its ISO 3166-1 alpha-2 code ("FR"), and the
two regions are the UN M49 codes the browsers also name, Europe ("150") and the world ("001"). A
region stands for the countries it contains. Each source turns a code into its site's value.

Two continents more, the Americas ("019") and Asia ("142"), are read only where a source states
the places an offer's candidates must live in (`limit_code`, `SourceFacts.remote_regions`):
Upwork's clients name them. A profile never searches them, as no source could send them, and the
extraction's remote regions stay countries, Europe and the world.
"""

from indijobhunter.domain.text import fold_case_and_accents

WORLDWIDE = "001"
EUROPE = "150"

# ISO 3166-1 alpha-2 codes and their English names, as browsers name them (Kosovo's user-assigned
# XK included); LinkedIn's guest search reads these names as locations.
COUNTRY_NAMES = {
    "AD": "Andorra",
    "AE": "United Arab Emirates",
    "AF": "Afghanistan",
    "AG": "Antigua and Barbuda",
    "AI": "Anguilla",
    "AL": "Albania",
    "AM": "Armenia",
    "AO": "Angola",
    "AQ": "Antarctica",
    "AR": "Argentina",
    "AS": "American Samoa",
    "AT": "Austria",
    "AU": "Australia",
    "AW": "Aruba",
    "AX": "Åland Islands",
    "AZ": "Azerbaijan",
    "BA": "Bosnia and Herzegovina",
    "BB": "Barbados",
    "BD": "Bangladesh",
    "BE": "Belgium",
    "BF": "Burkina Faso",
    "BG": "Bulgaria",
    "BH": "Bahrain",
    "BI": "Burundi",
    "BJ": "Benin",
    "BL": "Saint Barthélemy",
    "BM": "Bermuda",
    "BN": "Brunei",
    "BO": "Bolivia",
    "BQ": "Caribbean Netherlands",
    "BR": "Brazil",
    "BS": "Bahamas",
    "BT": "Bhutan",
    "BV": "Bouvet Island",
    "BW": "Botswana",
    "BY": "Belarus",
    "BZ": "Belize",
    "CA": "Canada",
    "CC": "Cocos (Keeling) Islands",
    "CD": "Congo - Kinshasa",
    "CF": "Central African Republic",
    "CG": "Congo - Brazzaville",
    "CH": "Switzerland",
    "CI": "Côte d’Ivoire",
    "CK": "Cook Islands",
    "CL": "Chile",
    "CM": "Cameroon",
    "CN": "China",
    "CO": "Colombia",
    "CR": "Costa Rica",
    "CU": "Cuba",
    "CV": "Cape Verde",
    "CW": "Curaçao",
    "CX": "Christmas Island",
    "CY": "Cyprus",
    "CZ": "Czechia",
    "DE": "Germany",
    "DJ": "Djibouti",
    "DK": "Denmark",
    "DM": "Dominica",
    "DO": "Dominican Republic",
    "DZ": "Algeria",
    "EC": "Ecuador",
    "EE": "Estonia",
    "EG": "Egypt",
    "EH": "Western Sahara",
    "ER": "Eritrea",
    "ES": "Spain",
    "ET": "Ethiopia",
    "FI": "Finland",
    "FJ": "Fiji",
    "FK": "Falkland Islands",
    "FM": "Micronesia",
    "FO": "Faroe Islands",
    "FR": "France",
    "GA": "Gabon",
    "GB": "United Kingdom",
    "GD": "Grenada",
    "GE": "Georgia",
    "GF": "French Guiana",
    "GG": "Guernsey",
    "GH": "Ghana",
    "GI": "Gibraltar",
    "GL": "Greenland",
    "GM": "Gambia",
    "GN": "Guinea",
    "GP": "Guadeloupe",
    "GQ": "Equatorial Guinea",
    "GR": "Greece",
    "GS": "South Georgia and South Sandwich Islands",
    "GT": "Guatemala",
    "GU": "Guam",
    "GW": "Guinea-Bissau",
    "GY": "Guyana",
    "HK": "Hong Kong SAR China",
    "HM": "Heard and McDonald Islands",
    "HN": "Honduras",
    "HR": "Croatia",
    "HT": "Haiti",
    "HU": "Hungary",
    "ID": "Indonesia",
    "IE": "Ireland",
    "IL": "Israel",
    "IM": "Isle of Man",
    "IN": "India",
    "IO": "British Indian Ocean Territory",
    "IQ": "Iraq",
    "IR": "Iran",
    "IS": "Iceland",
    "IT": "Italy",
    "JE": "Jersey",
    "JM": "Jamaica",
    "JO": "Jordan",
    "JP": "Japan",
    "KE": "Kenya",
    "KG": "Kyrgyzstan",
    "KH": "Cambodia",
    "KI": "Kiribati",
    "KM": "Comoros",
    "KN": "Saint Kitts and Nevis",
    "KP": "North Korea",
    "KR": "South Korea",
    "KW": "Kuwait",
    "KY": "Cayman Islands",
    "KZ": "Kazakhstan",
    "LA": "Laos",
    "LB": "Lebanon",
    "LC": "Saint Lucia",
    "LI": "Liechtenstein",
    "LK": "Sri Lanka",
    "LR": "Liberia",
    "LS": "Lesotho",
    "LT": "Lithuania",
    "LU": "Luxembourg",
    "LV": "Latvia",
    "LY": "Libya",
    "MA": "Morocco",
    "MC": "Monaco",
    "MD": "Moldova",
    "ME": "Montenegro",
    "MF": "Saint Martin",
    "MG": "Madagascar",
    "MH": "Marshall Islands",
    "MK": "North Macedonia",
    "ML": "Mali",
    "MM": "Myanmar (Burma)",
    "MN": "Mongolia",
    "MO": "Macao SAR China",
    "MP": "Northern Mariana Islands",
    "MQ": "Martinique",
    "MR": "Mauritania",
    "MS": "Montserrat",
    "MT": "Malta",
    "MU": "Mauritius",
    "MV": "Maldives",
    "MW": "Malawi",
    "MX": "Mexico",
    "MY": "Malaysia",
    "MZ": "Mozambique",
    "NA": "Namibia",
    "NC": "New Caledonia",
    "NE": "Niger",
    "NF": "Norfolk Island",
    "NG": "Nigeria",
    "NI": "Nicaragua",
    "NL": "Netherlands",
    "NO": "Norway",
    "NP": "Nepal",
    "NR": "Nauru",
    "NU": "Niue",
    "NZ": "New Zealand",
    "OM": "Oman",
    "PA": "Panama",
    "PE": "Peru",
    "PF": "French Polynesia",
    "PG": "Papua New Guinea",
    "PH": "Philippines",
    "PK": "Pakistan",
    "PL": "Poland",
    "PM": "Saint Pierre and Miquelon",
    "PN": "Pitcairn Islands",
    "PR": "Puerto Rico",
    "PS": "Palestinian Territories",
    "PT": "Portugal",
    "PW": "Palau",
    "PY": "Paraguay",
    "QA": "Qatar",
    "RE": "Réunion",
    "RO": "Romania",
    "RS": "Serbia",
    "RU": "Russia",
    "RW": "Rwanda",
    "SA": "Saudi Arabia",
    "SB": "Solomon Islands",
    "SC": "Seychelles",
    "SD": "Sudan",
    "SE": "Sweden",
    "SG": "Singapore",
    "SH": "Saint Helena",
    "SI": "Slovenia",
    "SJ": "Svalbard and Jan Mayen",
    "SK": "Slovakia",
    "SL": "Sierra Leone",
    "SM": "San Marino",
    "SN": "Senegal",
    "SO": "Somalia",
    "SR": "Suriname",
    "SS": "South Sudan",
    "ST": "São Tomé and Príncipe",
    "SV": "El Salvador",
    "SX": "Sint Maarten",
    "SY": "Syria",
    "SZ": "Eswatini",
    "TC": "Turks and Caicos Islands",
    "TD": "Chad",
    "TF": "French Southern Territories",
    "TG": "Togo",
    "TH": "Thailand",
    "TJ": "Tajikistan",
    "TK": "Tokelau",
    "TL": "Timor-Leste",
    "TM": "Turkmenistan",
    "TN": "Tunisia",
    "TO": "Tonga",
    "TR": "Türkiye",
    "TT": "Trinidad and Tobago",
    "TV": "Tuvalu",
    "TW": "Taiwan",
    "TZ": "Tanzania",
    "UA": "Ukraine",
    "UG": "Uganda",
    "UM": "U.S. Outlying Islands",
    "US": "United States",
    "UY": "Uruguay",
    "UZ": "Uzbekistan",
    "VA": "Vatican City",
    "VC": "Saint Vincent and Grenadines",
    "VE": "Venezuela",
    "VG": "British Virgin Islands",
    "VI": "U.S. Virgin Islands",
    "VN": "Vietnam",
    "VU": "Vanuatu",
    "WF": "Wallis and Futuna",
    "WS": "Samoa",
    "XK": "Kosovo",
    "YE": "Yemen",
    "YT": "Mayotte",
    "ZA": "South Africa",
    "ZM": "Zambia",
    "ZW": "Zimbabwe",
}

EUROPEAN_COUNTRIES = frozenset(
    {
        "AD", "AL", "AT", "BA", "BE", "BG", "CH", "CY", "CZ", "DE", "DK", "EE", "ES", "FI",
        "FR", "GB", "GR", "HR", "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "MC", "MD",
        "ME", "MK", "MT", "NL", "NO", "PL", "PT", "RO", "RS", "SE", "SI", "SK", "SM", "UA",
        "VA", "XK",
    }
)  # fmt: skip

REGION_NAMES = {EUROPE: "Europe", WORLDWIDE: "Worldwide"}

AMERICAS = "019"
ASIA = "142"
# The continents a site names as where candidates must live, with their countries as UN M49
# lists them (Taiwan with Eastern Asia, as the sites list it): Upwork's clients name these two
# (measured on 2026-12-22, `docs/sources.md`).
CONTINENT_COUNTRIES = {
    AMERICAS: frozenset(
        {
            # The Caribbean
            "AG", "AI", "AW", "BB", "BL", "BQ", "BS", "CU", "CW", "DM", "DO", "GD", "GP", "HT",
            "JM", "KN", "KY", "LC", "MF", "MQ", "MS", "PR", "SX", "TC", "TT", "VC", "VG", "VI",
            # Central America
            "BZ", "CR", "GT", "HN", "MX", "NI", "PA", "SV",
            # South America
            "AR", "BO", "BR", "BV", "CL", "CO", "EC", "FK", "GF", "GS", "GY", "PE", "PY", "SR",
            "UY", "VE",
            # Northern America
            "BM", "CA", "GL", "PM", "US",
        }
    ),
    ASIA: frozenset(
        {
            # Central Asia
            "KG", "KZ", "TJ", "TM", "UZ",
            # Eastern Asia
            "CN", "HK", "JP", "KP", "KR", "MN", "MO", "TW",
            # South-eastern Asia
            "BN", "ID", "KH", "LA", "MM", "MY", "PH", "SG", "TH", "TL", "VN",
            # Southern Asia
            "AF", "BD", "BT", "IN", "IR", "LK", "MV", "NP", "PK",
            # Western Asia
            "AE", "AM", "AZ", "BH", "CY", "GE", "IL", "IQ", "JO", "KW", "LB", "OM", "PS", "QA",
            "SA", "SY", "TR", "YE",
        }
    ),
}  # fmt: skip
CONTINENT_NAMES = {AMERICAS: "Americas", ASIA: "Asia"}

# Other ways an offer or a source writes a place, folded (case and accents).
_ALIASES = {
    "eu": EUROPE,
    "european union": EUROPE,
    "eea": EUROPE,
    "emea": EUROPE,
    "union europeenne": EUROPE,
    "anywhere": WORLDWIDE,
    "global": WORLDWIDE,
    "world": WORLDWIDE,
    "monde": WORLDWIDE,
    "uk": "GB",
    "great britain": "GB",
    "england": "GB",
    "royaume uni": "GB",
    "usa": "US",
    "united states of america": "US",
    "etats unis": "US",
    "czech republic": "CZ",
    "turkey": "TR",
    "allemagne": "DE",
    "belgique": "BE",
    "suisse": "CH",
    "espagne": "ES",
    "italie": "IT",
    "pays bas": "NL",
    "maroc": "MA",
    "tunisie": "TN",
    "algerie": "DZ",
}


def _folded(name: str) -> str:
    return " ".join(fold_case_and_accents(name).replace("-", " ").split())


_BY_NAME = {
    **{_folded(name): code for code, name in COUNTRY_NAMES.items()},
    **{_folded(name): code for code, name in REGION_NAMES.items()},
    **_ALIASES,
}
PLACE_CODES = frozenset({*COUNTRY_NAMES, *REGION_NAMES})
_CONTINENT_BY_NAME = {_folded(name): code for code, name in CONTINENT_NAMES.items()}


def place_code(value: str) -> str | None:
    """The code of a place written as a code ("fr", "150") or a name ("France", "Europe", "UK"),
    or None when it is none of them."""
    stripped = value.strip()
    if stripped.upper() in PLACE_CODES:
        return stripped.upper()
    return _BY_NAME.get(_folded(stripped))


def limit_code(value: str) -> str | None:
    """The code of a place an offer limits its candidates to: a place (`place_code`) or one of
    the continents only such a limit names ("Americas"), or None when it is none of them."""
    stripped = value.strip()
    if stripped in CONTINENT_NAMES:
        return stripped
    return place_code(stripped) or _CONTINENT_BY_NAME.get(_folded(stripped))


def limit_codes(values: list[str]) -> list[str]:
    """The codes of the places an offer limits its candidates to (`limit_code`), in order and
    without repeats; a value that names no place is dropped."""
    return list(dict.fromkeys(code for value in values if (code := limit_code(value))))


def place_name(code: str) -> str:
    """The English name of a place code ("Europe", "Worldwide", "Americas", "France")."""
    return REGION_NAMES.get(code) or CONTINENT_NAMES.get(code) or COUNTRY_NAMES[code]


def countries_in(code: str) -> frozenset[str]:
    """The countries a place stands for: all of them for the world, a region's or a
    continent's, or itself."""
    if code == WORLDWIDE:
        return frozenset(COUNTRY_NAMES)
    if code == EUROPE:
        return EUROPEAN_COUNTRIES
    return CONTINENT_COUNTRIES.get(code) or frozenset({code})


def place_codes(values: list[str]) -> list[str]:
    """The codes of the places written in `values`, in order and without repeats; a value that
    names no place is dropped."""
    return list(dict.fromkeys(code for value in values if (code := place_code(value))))
