"""The registry of reference-data sources (10-phase-0.md P0-S06; reference-data-setup.md §4).

One `Source` per downloadable source. `code` is the authority code (`ref.authority.code`,
migration `stdref/0002_authorities.sql`) and the `--source` of `std refdata`;
`releases/<code>/<version>/` holds its files. `files` are the URLs of §4 exactly as written there.
`cadence` and `version_probe` come from the table of §6, `license` and `attribution` from §4 and
§8. A licence marked UNVERIFIED is still unverified in §9: its loader fails its gate until handoff
02 resolves it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# D23: every interval is a config value. A month is 30 days and a quarter 91 (reference-data-setup
# §6 names no length).
CADENCE_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 91}
CADENCES = tuple(CADENCE_DAYS)
VERSION_PROBES = (
    "last_modified",
    "etag",
    "gleif_api",
    "github_release",
    "listing_date",
    "page_version",
)

GLEIF_API = "https://goldencopy.gleif.org/api/v2/golden-copies/publishes/latest"
GEONAMES_DIR = "https://download.geonames.org/export/dump/"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/codelist/ESTAT"
UNSD = "https://unstats.un.org/unsd/classifications/Econ"
CENSUS = "https://www.census.gov/naics"
ESCO_PAGE = "https://esco.ec.europa.eu/en/use-esco/download"
SHOWVOC_PAGE = (
    "https://showvoc.op.europa.eu/#/datasets/ESTAT_Statistical_Classification_of_Economic_Activities"
    "_in_the_European_Community_Rev._2.1._%28NACE_2.1%29/downloads"
)
BLS_PAGE = "https://www.bls.gov/soc/"
# The EU Vocabularies NACE2 dataset page (owner decision 2026-12-03): the honest manual page of
# the nace2 source; the registered file itself is the Cellar `skos_core` distribution below.
NACE2_PAGE = (
    "https://op.europa.eu/en/web/eu-vocabularies/dataset/-/resource?"
    "uri=http://publications.europa.eu/resource/dataset/nace2"
)
NACE2_CELLAR = (
    "http://publications.europa.eu/resource/distribution/nace2/20261118-0/rdf/skos_core/"
    "ESTAT-NACE2.rdf"
)

CC0 = "CC0"
CC0_ATTRIBUTION = "CC0: credit appreciated, not required (reference-data-setup §8)"
UNVERIFIED = "UNVERIFIED (reference-data-setup §9)"
NO_ATTRIBUTION = "not stated in reference-data-setup §8"
EUROSTAT_LICENSE = (
    "Eurostat reuse policy, free reuse with attribution; UNVERIFIED for codelists "
    "(reference-data-setup §4.5)"
)
EUROSTAT_ATTRIBUTION = "Credit Eurostat (reference-data-setup §4.5)"
ISIC_LICENSE = "UNSD terms UNVERIFIED (reference-data-setup §4.4)"
NACE_LICENSE = "UNVERIFIED (reference-data-setup §4.4)"


@dataclass(frozen=True)
class Source:
    """One reference-data source. The fields are those of P0-S06, plus two the plan implies:
    `version` ("the fixed version in the registry"; None means today's date, or the API's
    `publish_date` for GLEIF) and `local_names` (the file name when it differs from the URL's
    last part: §4.5 renames the Eurostat codelists to `.xml`)."""

    code: str
    authority_code: str
    files: tuple[str, ...]
    manual: str | None  # the download page of a source the owner downloads by hand
    cadence: str
    version_probe: str
    license: str
    attribution: str
    version: str | None = None
    local_names: dict[str, str] = field(default_factory=dict)
    # The exact URL of the registered file of a manual source, when the owner downloaded one
    # named file: `register_manual` records it in MANIFEST.json instead of the page (P0-S07,
    # #287: nace2's file is the Cellar distribution, not the ShowVoc page).
    manual_url: str | None = None

    def __post_init__(self) -> None:
        if self.cadence not in CADENCES:
            raise ValueError(f"{self.code}: cadence {self.cadence!r} is not one of {CADENCES}")
        if self.version_probe not in VERSION_PROBES:
            raise ValueError(f"{self.code}: probe {self.version_probe!r} not in {VERSION_PROBES}")


SOURCES: dict[str, Source] = {
    s.code: s
    for s in (
        Source(
            code="esco",
            authority_code="esco",
            files=(),
            manual=ESCO_PAGE,
            cadence="monthly",
            version_probe="page_version",
            license=(
                "free of charge; licence text UNVERIFIED (reference-data-setup §4.1): read the "
                "copyright notice on the download page"
            ),
            attribution="per ESCO's copyright notice (reference-data-setup §8)",
        ),
        Source(
            code="isco08",
            authority_code="isco08",
            files=(
                "https://webapps.ilo.org/ilostat-files/ISCO/newdocs-08-2021/ISCO-08/"
                "ISCO-08%20EN.csv",
            ),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license=UNVERIFIED,
            attribution=NO_ATTRIBUTION,
            version="08-2021",
        ),
        Source(
            code="soc_isco",  # the BLS SOC 2018 <-> ISCO-08 crosswalk (§4.3), filed under ISCO-08
            authority_code="isco08",
            files=(),
            manual=BLS_PAGE,
            cadence="quarterly",
            version_probe="page_version",
            license=UNVERIFIED,
            attribution=NO_ATTRIBUTION,
        ),
        Source(
            code="onet",
            authority_code="onet",
            files=(
                "https://www.onetcenter.org/dl_files/database/db_31_0_csv.zip",
                "https://www.onetcenter.org/crosswalks/esco/ESCO_to_ONET-SOC.xlsx",
                "https://www.onetcenter.org/taxonomy/2019/soc/2019_to_SOC_Crosswalk.xlsx",
            ),
            manual=None,
            cadence="monthly",
            version_probe="last_modified",
            license="CC BY 4.0",
            attribution=(
                'Credit "O*NET 31.0 Database" by USDOL/ETA, link the CC BY 4.0 licence, and state '
                "any modification (reference-data-setup §4.2)"
            ),
            version="31.0",
        ),
        Source(
            code="isic5",
            authority_code="isic5",
            files=(
                f"{UNSD}/Download/In%20Text/ISIC_Rev_5_english_structure.csv",
                f"{UNSD}/Download/ISIC5_Exp_Notes_19_Aug_2026.xlsx",
                f"{UNSD}/tables/ISIC/ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx",
            ),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license=ISIC_LICENSE,
            attribution=NO_ATTRIBUTION,
            version="5",
        ),
        Source(
            code="isic4",
            authority_code="isic4",
            files=(
                f"{UNSD}/Download/In%20Text/ISIC_Rev_4_english_structure.Txt",
                f"{UNSD}/tables/ISIC/ISIC4_NACE2.zip",
                f"{UNSD}/tables/ISIC/NACE2_ISIC4.zip",
            ),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license=ISIC_LICENSE,
            attribution=NO_ATTRIBUTION,
            version="4",
        ),
        Source(
            code="naics2022",
            authority_code="naics2022",
            files=(
                f"{CENSUS}/2022NAICS/2-6%20digit_2022_Codes.xlsx",
                f"{CENSUS}/2022NAICS/2022_NAICS_Index_File.xlsx",
                f"{CENSUS}/2022NAICS/2022_NAICS_Descriptions.xlsx",
                f"{CENSUS}/concordances/2022_to_2017_NAICS.xlsx",
                f"{CENSUS}/concordances/2017_NAICS_to_ISIC_4.xlsx",
            ),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license="US government work (reference-data-setup §4.4)",
            attribution=NO_ATTRIBUTION,
            version="2022",
        ),
        Source(
            code="nace2",
            authority_code="nace2",
            files=(),
            manual=NACE2_PAGE,
            manual_url=NACE2_CELLAR,
            cadence="quarterly",
            version_probe="page_version",
            license=NACE_LICENSE,
            attribution=NO_ATTRIBUTION,
        ),
        Source(
            code="nace21",
            authority_code="nace21",
            files=(),
            manual=SHOWVOC_PAGE,
            cadence="quarterly",
            version_probe="page_version",
            license=NACE_LICENSE,
            attribution=NO_ATTRIBUTION,
        ),
        Source(
            code="cip2020",
            authority_code="cip2020",
            files=(
                "https://nces.ed.gov/ipeds/cipcode/Files/CIPCode2020.csv",
                "https://nces.ed.gov/ipeds/cipcode/Files/CIP2020_SOC2018_Crosswalk.xlsx",
            ),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license="public domain (reference-data-setup §1)",
            attribution=NO_ATTRIBUTION,
            version="2020",
        ),
        Source(
            code="iscedf2013",
            authority_code="iscedf2013",
            files=(f"{EUROSTAT}/ISCEDF13",),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license=EUROSTAT_LICENSE,
            attribution=EUROSTAT_ATTRIBUTION,
            version="2013-v2.3",
            local_names={f"{EUROSTAT}/ISCEDF13": "ISCEDF13.xml"},
        ),
        Source(
            code="isced2011",
            authority_code="isced2011",
            files=(f"{EUROSTAT}/ISCED11",),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license=EUROSTAT_LICENSE,
            attribution=EUROSTAT_ATTRIBUTION,
            version="2011",
            local_names={f"{EUROSTAT}/ISCED11": "ISCED11.xml"},
        ),
        Source(
            code="gleif",
            authority_code="gleif",
            files=(GLEIF_API,),  # the API lists the file URLs (§4.6); the version is publish_date
            manual=None,
            cadence="daily",
            version_probe="gleif_api",
            license="CC0 expected, UNVERIFIED (reference-data-setup §4.6)",
            attribution=CC0_ATTRIBUTION,
        ),
        Source(
            code="gleif_elf",
            authority_code="gleif_elf",
            files=(
                "https://www.gleif.org/lei-data/code-lists/iso-20275-entity-legal-forms-code-list/"
                "2026-02-19-elf-code-list-v1.6.csv",
            ),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license=UNVERIFIED,
            attribution=NO_ATTRIBUTION,
            version="1.6",
        ),
        Source(
            code="ror",
            authority_code="ror",
            files=(
                "https://github.com/ror-community/ror-data/raw/main/v2.14-2026-10-06-ror-data.zip",
            ),
            manual=None,
            cadence="weekly",
            version_probe="github_release",
            license=CC0,
            attribution=CC0_ATTRIBUTION,
            version="2.14",
        ),
        Source(
            code="geonames",
            authority_code="geonames",
            files=tuple(
                GEONAMES_DIR + name
                for name in (
                    "allCountries.zip",
                    "alternateNamesV2.zip",
                    "hierarchy.zip",
                    "admin1CodesASCII.txt",
                    "admin2Codes.txt",
                    "countryInfo.txt",
                    "readme.txt",
                )
            ),
            manual=None,
            cadence="daily",
            version_probe="listing_date",
            license="CC BY 4.0",
            attribution="Credit GeoNames (reference-data-setup §8)",
        ),
        Source(
            code="cpe",
            authority_code="cpe",
            files=("https://nvd.nist.gov/feeds/json/cpe/2.0/nvdcpe-2.0.tar.gz",),
            manual=None,
            cadence="daily",
            version_probe="last_modified",
            license="UNVERIFIED (not stated in reference-data-setup)",
            attribution=NO_ATTRIBUTION,
        ),
        Source(
            code="linguist",
            authority_code="linguist",
            files=(
                "https://raw.githubusercontent.com/github-linguist/linguist/main/lib/linguist/"
                "languages.yml",
            ),
            manual=None,
            cadence="monthly",
            version_probe="etag",
            license="MIT",
            attribution="MIT notice (reference-data-setup §8)",
        ),
        Source(
            code="iso639_3",
            authority_code="iso639_3",
            files=("https://iso639-3.sil.org/sites/iso639-3/files/downloads/iso-639-3.tab",),
            manual=None,
            cadence="quarterly",
            version_probe="last_modified",
            license=UNVERIFIED,
            attribution=NO_ATTRIBUTION,
            version="2026-07-22",
        ),
        Source(
            code="psl",
            authority_code="psl",
            files=("https://publicsuffix.org/list/public_suffix_list.dat",),
            manual=None,
            cadence="monthly",
            version_probe="etag",
            license="MPL-2.0",
            attribution="MPL-2.0 notice (reference-data-setup §8)",
        ),
        # ponytail: the extract has no remote version to probe (§6: re-run the queries and diff);
        # P0-S12 owns its fetch, so `files` is empty and the probe value only satisfies the enum.
        Source(
            code="wikidata",
            authority_code="wikidata",
            files=(),
            manual=None,
            cadence="monthly",
            version_probe="last_modified",
            license=CC0,
            attribution=CC0_ATTRIBUTION,
        ),
    )
}
