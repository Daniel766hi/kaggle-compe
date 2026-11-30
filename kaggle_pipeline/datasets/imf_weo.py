"""IMF World Economic Outlook: history and forecasts for 15 headline indicators, with every edition kept.

Source: International Monetary Fund, World Economic Outlook database, via the IMF DataMapper API
(https://www.imf.org/external/datamapper/api/v1). The WEO is published each April and October with values from 1980
and forecasts about five years ahead, for about 195 economies and IMF country groups. The API only serves the
current edition, so the dataset keeps the rows of each edition it has seen (keyed by `edition`): forecasts from
earlier editions stay available to measure how forecasts were revised. Each run refreshes the current edition.

IMF terms: data may be reused with attribution ("Source: International Monetary Fund, World Economic Outlook
database"); commercial redistribution needs the IMF's permission, so the dataset is shared for non-commercial
analysis and teaching.
"""

import logging
import re
from pathlib import Path

import pandas as pd

from ..http import make_session as base_session
from ..schema import Column, DatasetSpec, Table, files_markdown

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parents[2] / "assets"
API = "https://www.imf.org/external/datamapper/api/v1"
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], start=1)}
ASEAN = ["BRN", "KHM", "IDN", "LAO", "MYS", "MMR", "PHL", "SGP", "THA", "VNM", "TLS"]
G20 = ["ARG", "AUS", "BRA", "CAN", "CHN", "FRA", "DEU", "IND", "IDN", "ITA", "JPN", "KOR", "MEX", "RUS", "SAU",
       "ZAF", "TUR", "GBR", "USA"]

VALUES_T = Table(
    name="weo_values",
    kind="incremental",  # one edition is added each April and October; earlier editions are kept
    description="Per WEO edition, indicator, economy or group, and year: the IMF value (history, estimate or forecast).",
    key=("edition", "indicator", "area_code", "year"),
    min_rows=50_000,
    columns=[
        Column("edition", "string", "WEO edition the value comes from, e.g. '2026-10' (October 2026)"),
        Column("edition_date", "datetime", "First day of the edition's month"),
        Column("indicator", "string", "IMF indicator code (joins indicators.indicator), e.g. NGDP_RPCH"),
        Column("area_code", "string", "ISO alpha-3 country code or IMF group/region code (joins areas.area_code)"),
        Column("year", "integer", "Year the value refers to"),
        Column("value", "number", "Value, in the indicator's unit"),
        Column("years_ahead", "integer", "year minus the edition's year: 0 = current year, 1 = next year, < 0 = past"),
    ],
)

INDICATORS_T = Table(
    name="indicators",
    kind="history",
    description="The WEO indicators: code, name, unit and the IMF's description.",
    key=("indicator",),
    min_rows=10,
    columns=[
        Column("indicator", "string", "IMF indicator code"),
        Column("label", "string", "Indicator name"),
        Column("unit", "string", "Unit, e.g. 'Annual percent change', 'Percent of GDP'"),
        Column("description", "string", "IMF description of the indicator"),
    ],
)

AREAS_T = Table(
    name="areas",
    kind="history",
    description="Economies, regions and analytical groups in the WEO, with ASEAN and G20 flags.",
    key=("area_code",),
    min_rows=150,
    columns=[
        Column("area_code", "string", "ISO alpha-3 code or IMF group/region code, e.g. ADVEC"),
        Column("name", "string", "Economy, region or group name"),
        Column("kind", "string", "country, region or group"),
        Column("asean", "boolean", "ASEAN member (Timor-Leste joined in 2025)"),
        Column("g20", "boolean", "G20 member country"),
    ],
)

OUTLOOK_T = Table(
    name="latest_outlook",
    kind="derived",
    description="Latest edition, one row per economy or group: growth, inflation, jobs, debt and external balance outlook.",
    key=("area_code",),
    min_rows=0,
    columns=[
        Column("area_code", "string", "ISO alpha-3 code or IMF group/region code"),
        Column("name", "string", "Economy, region or group name"),
        Column("kind", "string", "country, region or group"),
        Column("edition", "string", "WEO edition, e.g. '2026-10'"),
        Column("year", "integer", "Edition year (values marked _this_year refer to it)"),
        Column("gdp_growth_this_year", "number", "Real GDP growth this year (%)"),
        Column("gdp_growth_next_year", "number", "Real GDP growth next year (%)"),
        Column("gdp_growth_5y_ahead", "number", "Real GDP growth five years ahead (%)"),
        Column("inflation_this_year", "number", "Average consumer price inflation this year (%)"),
        Column("inflation_next_year", "number", "Average consumer price inflation next year (%)"),
        Column("unemployment_this_year", "number", "Unemployment rate this year (%)"),
        Column("gov_debt_pct_gdp_this_year", "number", "General government gross debt this year (% of GDP)"),
        Column("fiscal_balance_pct_gdp_this_year", "number", "General government net lending/borrowing (% of GDP)"),
        Column("current_account_pct_gdp_this_year", "number", "Current account balance this year (% of GDP)"),
        Column("gdp_usd_bn_this_year", "number", "GDP at current prices this year (US$ billion)"),
        Column("gdp_per_capita_ppp_this_year", "number", "GDP per capita, PPP international $, this year"),
        Column("world_ppp_share_this_year", "number", "Share of world GDP at PPP this year (%)"),
    ],
)

REVISIONS_T = Table(
    name="forecast_revisions",
    kind="derived",
    description="How each forecast changed between consecutive WEO editions (fills once two editions are held).",
    key=("indicator", "area_code", "year", "edition"),
    min_rows=0,
    columns=[
        Column("indicator", "string", "IMF indicator code"),
        Column("area_code", "string", "Economy or group code"),
        Column("year", "integer", "Year forecast"),
        Column("edition", "string", "Newer edition"),
        Column("previous_edition", "string", "Edition before it"),
        Column("value", "number", "Value in the newer edition"),
        Column("previous_value", "number", "Value in the previous edition"),
        Column("revision", "number", "value minus previous_value (percentage points for rates)"),
        Column("years_ahead", "integer", "year minus the newer edition's year"),
    ],
)

TABLES = [VALUES_T, INDICATORS_T, AREAS_T, OUTLOOK_T, REVISIONS_T]

# ---------- download ----------


def make_session():
    return base_session()


def get(session, path):
    resp = session.get(f"{API}/{path}", timeout=120)
    resp.raise_for_status()
    return resp.json()


def weo_indicators(session):
    data = get(session, "indicators")["indicators"]
    return {k: v for k, v in data.items() if (v or {}).get("dataset") == "WEO"}


def edition_of(indicators):
    """'2026-10' from sources such as 'World Economic Outlook (October 2026)'; the most common edition wins."""
    found = []
    for meta in indicators.values():
        m = re.search(r"\((\w+) (\d{4})\)", meta.get("source") or "")
        if m and m.group(1) in MONTHS:
            found.append(f"{m.group(2)}-{MONTHS[m.group(1)]:02d}")
    if not found:
        raise RuntimeError("Could not read the WEO edition from the indicator sources")
    return pd.Series(found).value_counts().index[0]


def clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip() or None


def make_fetchers(_, snapshot_date):
    session = make_session()
    cache = {}

    def meta():
        if "meta" not in cache:
            cache["meta"] = weo_indicators(session)
        return cache["meta"]

    def fetch_values(previous):
        indicators = meta()
        edition = edition_of(indicators)
        rows = []
        for code in indicators:
            values = get(session, code).get("values", {}).get(code, {})
            for area, series in values.items():
                for year, value in series.items():
                    if value is not None:
                        rows.append((area, code, int(year), float(value)))
        df = pd.DataFrame(rows, columns=["area_code", "indicator", "year", "value"])
        ed_year = int(edition[:4])
        log.info("WEO %s: %d indicators, %d rows", edition, df["indicator"].nunique(), len(df))
        return df.assign(edition=edition, edition_date=pd.Timestamp(f"{edition}-01"), years_ahead=df["year"] - ed_year)

    def fetch_indicators(previous):
        return pd.DataFrame([{"indicator": k, "label": clean(v.get("label")), "unit": clean(v.get("unit")),
                              "description": clean(v.get("description"))} for k, v in meta().items()],
                            columns=INDICATORS_T.column_names)

    def fetch_areas(previous):
        rows = []
        for kind, path in (("country", "countries"), ("region", "regions"), ("group", "groups")):
            for code, v in get(session, path)[path].items():
                rows.append({"area_code": code, "name": clean((v or {}).get("label")), "kind": kind,
                             "asean": code in ASEAN, "g20": code in G20})
        return pd.DataFrame(rows, columns=AREAS_T.column_names).drop_duplicates("area_code")

    return {"weo_values": fetch_values, "indicators": fetch_indicators, "areas": fetch_areas}


# ---------- derived ----------

OUTLOOK = {  # column -> (indicator, years ahead)
    "gdp_growth_this_year": ("NGDP_RPCH", 0), "gdp_growth_next_year": ("NGDP_RPCH", 1),
    "gdp_growth_5y_ahead": ("NGDP_RPCH", 5), "inflation_this_year": ("PCPIPCH", 0),
    "inflation_next_year": ("PCPIPCH", 1), "unemployment_this_year": ("LUR", 0),
    "gov_debt_pct_gdp_this_year": ("GGXWDG_NGDP", 0), "fiscal_balance_pct_gdp_this_year": ("GGXCNL_NGDP", 0),
    "current_account_pct_gdp_this_year": ("BCA_NGDPD", 0), "gdp_usd_bn_this_year": ("NGDPD", 0),
    "gdp_per_capita_ppp_this_year": ("PPPPC", 0), "world_ppp_share_this_year": ("PPPSH", 0),
}


def latest_outlook(values, areas):
    if values is None or values.empty:
        return pd.DataFrame(columns=OUTLOOK_T.column_names)
    edition = values["edition"].max()
    v = values[values["edition"] == edition]
    out = pd.DataFrame(index=pd.Index(sorted(v["area_code"].unique()), name="area_code"))
    for col, (code, ahead) in OUTLOOK.items():
        out[col] = v[(v["indicator"] == code) & (v["years_ahead"] == ahead)].set_index("area_code")["value"]
    out = out.dropna(how="all").reset_index()
    out["edition"], out["year"] = edition, int(edition[:4])
    if areas is not None and not areas.empty:
        out = out.merge(areas[["area_code", "name", "kind"]], on="area_code", how="left")
    return out.reindex(columns=OUTLOOK_T.column_names).sort_values("area_code").reset_index(drop=True)


def revisions(values):
    if values is None or values.empty or values["edition"].nunique() < 2:
        return pd.DataFrame(columns=REVISIONS_T.column_names)
    eds = sorted(values["edition"].unique())
    frames = []
    for prev, new in zip(eds, eds[1:]):
        a = values[values["edition"] == new]
        b = values[values["edition"] == prev][["indicator", "area_code", "year", "value"]].rename(columns={"value": "previous_value"})
        m = a.merge(b, on=["indicator", "area_code", "year"])
        m = m[m["years_ahead"] >= -1]  # recent past and forecasts: older history barely moves
        frames.append(m.assign(previous_edition=prev, revision=(m["value"] - m["previous_value"]).round(4)))
    return pd.concat(frames, ignore_index=True)[REVISIONS_T.column_names]


def derive(frames):
    values = frames.get("weo_values")
    return {"latest_outlook": latest_outlook(values, frames.get("areas")), "forecast_revisions": revisions(values)}


# ---------- description ----------


def overview(frames):
    out = latest_outlook((frames or {}).get("weo_values"), (frames or {}).get("areas"))
    if out.empty:
        return "(computed when the dataset is built)"
    ed = out["edition"].iloc[0]
    values = frames["weo_values"]
    lines = [f"Latest edition: {ed}. Editions held: {', '.join(sorted(values['edition'].unique()))}. "
             f"{values[values['edition'] == ed]['area_code'].nunique()} economies and groups.", "",
             "| Economy | GDP growth this year | Next year | Inflation this year | Gov. debt, % of GDP |", "|---|---|---|---|---|"]
    show = ["WEOWORLD", "ADVEC", "OEMDC", "USA", "CHN", "IND", "IDN", "MYS", "PHL", "THA", "VNM", "SGP"]
    o = out.set_index("area_code")
    f = lambda x: "" if pd.isna(x) else f"{x:.1f}"
    for code in show:
        if code in o.index:
            r = o.loc[code]
            lines.append(f"| {r['name'] or code} | {f(r['gdp_growth_this_year'])}% | {f(r['gdp_growth_next_year'])}% | "
                         f"{f(r['inflation_this_year'])}% | {f(r['gov_debt_pct_gdp_this_year'])} |")
    return "\n".join(lines)


def describe(snapshot_date, tables_written, frames=None):
    return "\n".join([
        "**The IMF's view of the world economy, edition by edition**: real GDP growth, inflation, unemployment, "
        "government debt and deficits, current account, GDP in US$ and PPP, and population for about 195 economies "
        "and IMF groups, from 1980 to five years ahead, from the World Economic Outlook.",
        "",
        "## Why this dataset",
        "",
        "- **History and forecasts in one tidy table**, with `years_ahead` telling a forecast from history.",
        "- **Editions are kept**: the IMF site only shows the current edition; here each April and October edition "
        "is added and earlier ones stay, so you can study how forecasts were revised (`forecast_revisions`).",
        "- **Ready for macro, banking and strategy work**: compare ASEAN and G20 outlooks, build growth scenarios, "
        "or test forecast accuracy as editions accumulate.",
        "",
        "## Files",
        "",
        files_markdown(tables_written),
        "",
        "## Overview",
        "",
        overview(frames),
        "",
        "## How to read it",
        "",
        "- **Forecasts start around the edition year**: `years_ahead` >= 0 is the current year or later. For some "
        "economies the IMF also estimates recent past years; the WEO country notes give the exact cut-off.",
        "- **Groups** (e.g. WEOWORLD, ADVEC, OEMDC, AS5 = ASEAN-5) are IMF aggregates; growth for groups "
        "is weighted by PPP GDP.",
        "- **Edition history starts with the first edition this pipeline saw** (October 2026); revisions appear "
        "from the next edition on.",
        "",
        "## Updates",
        "",
        f"Checked monthly; a new edition is added when the IMF publishes it. Last update: {snapshot_date:%Y-%m-%d} (UTC).",
        "",
        "## Source and terms",
        "",
        "Source: International Monetary Fund, World Economic Outlook database "
        "(https://www.imf.org/en/Publications/WEO), via the IMF DataMapper API. Reused with attribution under the "
        "IMF's terms; for non-commercial analysis and teaching, commercial reuse needs the IMF's permission. "
        "Not affiliated with or endorsed by the IMF.",
    ])


SPEC = DatasetSpec(
    name="imf-weo",
    slug="imf-world-economic-outlook-forecasts",
    title="IMF World Economic Outlook: Forecasts",
    subtitle="GDP growth, inflation, debt and more to 5 years ahead, every edition kept",
    license="other",
    keywords=["economics", "finance", "banking", "time series analysis", "tabular"],
    tables=TABLES,
    sources="International Monetary Fund, World Economic Outlook database, via the IMF DataMapper API "
            "(https://www.imf.org/external/datamapper/api/v1). "
            "Built monthly by https://github.com/daniel766hi/kaggle-compe",
    make_fetchers=make_fetchers,
    derive=derive,
    describe=describe,
    cover=ASSETS / "imf-weo-cover.png",
    update_frequency="monthly",
    run_days=(12,),
)
