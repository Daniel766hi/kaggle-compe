"""Labour markets and wages of the world: ILO modelled estimates and survey-based earnings (ILOSTAT).

Source: International Labour Organization, ILOSTAT (https://ilostat.ilo.org), bulk download service
(https://rplumber.ilo.org). ILOSTAT data are licensed CC BY 4.0 since 3 May 2023. Two kinds of data are combined:

- ILO modelled estimates: a complete, comparable panel for 189 countries and the ILO's world, regional and income
  group aggregates since 1991, with projections for the next two years (unemployment, participation, NEET,
  underemployment, hours, productivity, labour income share, employment by sector and status).
- Survey and administrative data as reported by countries: mean and median monthly earnings of employees, the
  statutory monthly minimum wage, and the informal employment rate (SDG 8.3.1). These have gaps; each row keeps the
  ILO source code and the source type (e.g. labour force survey).

ILO revises the whole series when it releases new estimates, so each run rebuilds every table.
"""

import io
import logging
import re
from pathlib import Path

import pandas as pd

from ..http import make_session as base_session
from ..schema import Column, DatasetSpec, Table, files_markdown

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parents[2] / "assets"
API = "https://rplumber.ilo.org"

ASEAN = ["BRN", "KHM", "IDN", "LAO", "MYS", "MMR", "PHL", "SGP", "THA", "VNM", "TLS"]
G20 = ["ARG", "AUS", "BRA", "CAN", "CHN", "FRA", "DEU", "IND", "IDN", "ITA", "JPN", "KOR", "MEX", "RUS", "SAU",
       "ZAF", "TUR", "GBR", "USA"]
SEXES = {"SEX_T": "total", "SEX_M": "male", "SEX_F": "female"}

# Modelled estimates: our name -> (ILOSTAT id, classif1 filter or None, unit)
MODELLED = {
    "labour_force_participation_rate": ("EAP_2WAP_SEX_AGE_RT_A", "AGE_YTHADULT_YGE15", "% of population 15+"),
    "employment_to_population_ratio": ("EMP_2WAP_SEX_AGE_RT_A", "AGE_YTHADULT_YGE15", "% of population 15+"),
    "unemployment_rate": ("UNE_2EAP_SEX_AGE_RT_A", "AGE_YTHADULT_YGE15", "% of labour force 15+"),
    "youth_unemployment_rate": ("UNE_2EAP_SEX_AGE_RT_A", "AGE_YTHADULT_Y15-24", "% of labour force 15-24"),
    "neet_rate": ("EIP_2EET_SEX_RT_A", None, "% of youth 15-24"),
    "underutilization_lu2_rate": ("LUU_2LU2_SEX_RT_A", None, "% of extended labour force"),
    "informal_employment_rate": ("EMP_2IFL_SEX_RT_A", None, "% of employment (aggregates only)"),
    "weekly_hours_per_worker": ("HOW_2EMP_SEX_NB_A", None, "hours per week"),
    "output_per_worker_ppp": ("GDP_211P_NOC_NB_A", None, "constant 2021 international $ (PPP)"),
    "output_per_hour_ppp": ("GDP_2HRW_NOC_NB_A", None, "constant 2021 international $ (PPP)"),
    "labour_income_share": ("LAP_2GDP_NOC_RT_A", None, "% of GDP"),
}
# Shares computed from modelled employment counts: name -> (ILOSTAT id, numerator classif1, denominator classif1)
SHARES = {
    "employment_share_agriculture": ("EMP_2EMP_SEX_ECO_NB_A", "ECO_SECTOR_AGR", "ECO_SECTOR_TOTAL"),
    "employment_share_industry": ("EMP_2EMP_SEX_ECO_NB_A", "ECO_SECTOR_IND", "ECO_SECTOR_TOTAL"),
    "employment_share_manufacturing": ("EMP_2EMP_SEX_ECO_NB_A", "ECO_AGGREGATE_MAN", "ECO_AGGREGATE_TOTAL"),
    "employment_share_services": ("EMP_2EMP_SEX_ECO_NB_A", "ECO_SECTOR_SER", "ECO_SECTOR_TOTAL"),
    "wage_employee_share": ("EMP_2EMP_SEX_STE_NB_A", "STE_ICSE93_1", "STE_ICSE93_TOTAL"),
}
# Reported data: our name -> (ILOSTAT id, unit)
REPORTED = {
    "mean_monthly_earnings": ("EAR_EMTA_SEX_CUR_NB_A", "per month, by currency"),
    "median_monthly_earnings": ("EAR_EMTM_SEX_CUR_NB_A", "per month, by currency"),
    "minimum_wage_monthly": ("EAR_INEE_CUR_NB_A", "per month, by currency"),
    "informal_employment_rate": ("SDG_0831_SEX_ECO_RT_A", "% of total employment"),
}
CURRENCIES = {"CUR_TYPE_LCU": "local", "CUR_TYPE_USD": "usd", "CUR_TYPE_PPP": "ppp_2021"}
# A monthly wage under 10 US$ or PPP $ is either a statutory wage left unchanged for decades (e.g. Uganda) or a
# currency error at the source (Cambodia's US$200 minimum wage is recorded as 200 riel). Rows are kept and flagged.
LOW_MONEY = 10

MODELLED_T = Table(
    name="modelled_estimates",
    kind="history",
    description="ILO modelled estimates per country or aggregate, year (1991 to two years ahead), indicator and sex.",
    key=("ref_area", "indicator", "sex", "year"),
    min_rows=200_000,
    max_shrink=0.05,
    columns=[
        Column("ref_area", "string", "ISO alpha-3 country code, or an ILO aggregate code such as X01 (World)"),
        Column("indicator", "string", "Indicator name (joins indicators.indicator), e.g. unemployment_rate"),
        Column("sex", "string", "total, male or female (total only for productivity and labour income share)"),
        Column("year", "integer", "Year"),
        Column("value", "number", "Value, in the unit given in indicators.unit"),
        Column("is_projection", "boolean", "Year is after the release year of the estimates (a projection)"),
        Column("is_reported_value", "boolean", "ILO flags the value as the country's own figure, not modelled"),
    ],
)

REPORTED_T = Table(
    name="earnings_and_informality",
    kind="history",
    description="Reported data: mean and median monthly earnings, monthly minimum wage and informality rate, by country and year.",
    key=("ref_area", "indicator", "sex", "currency", "year", "source_code"),
    min_rows=20_000,
    max_shrink=0.05,
    columns=[
        Column("ref_area", "string", "ISO alpha-3 country code"),
        Column("indicator", "string", "mean_monthly_earnings, median_monthly_earnings, minimum_wage_monthly or informal_employment_rate"),
        Column("sex", "string", "total, male or female (minimum wage: total)"),
        Column("currency", "string", "local, usd or ppp_2021 (constant 2021 PPP $); 'percent' for informality"),
        Column("year", "integer", "Year"),
        Column("value", "number", "Value: money per month in the currency, or percent of employment"),
        Column("source_code", "string", "ILOSTAT source code, e.g. BA:510 (one country can have several sources)"),
        Column("source_type", "string", "Type of source, e.g. 'LFS - Labour Force Survey', 'ADM - administrative records'"),
        Column("break_in_series", "boolean", "ILO marks a break in series (not comparable with earlier years)"),
        Column("unreliable", "boolean", "ILO marks the value as unreliable"),
        Column("very_low_value", "boolean", "US$ or PPP value under 10 a month: outdated statutory wage or currency error"),
    ],
)

INDICATORS_T = Table(
    name="indicators",
    kind="history",
    description="One row per indicator: ILOSTAT id, label, unit, whether modelled, and the ILO release it comes from.",
    key=("table", "indicator"),
    min_rows=15,
    columns=[
        Column("table", "string", "File the indicator is in: modelled_estimates or earnings_and_informality"),
        Column("indicator", "string", "Indicator name used in the data files"),
        Column("ilostat_id", "string", "ILOSTAT indicator id (for shares: numerator classification)"),
        Column("label", "string", "ILOSTAT label"),
        Column("unit", "string", "Unit of the values"),
        Column("release", "string", "ILO modelled estimates release, e.g. 'Nov. 2025' (empty for reported data)"),
        Column("last_update", "datetime", "When ILOSTAT last updated the indicator"),
    ],
)

AREAS_T = Table(
    name="areas",
    kind="history",
    description="Countries and ILO aggregates: code, name, whether an aggregate, and ASEAN / G20 membership.",
    key=("ref_area",),
    min_rows=200,
    columns=[
        Column("ref_area", "string", "ISO alpha-3 code or ILO aggregate code (X01 = World)"),
        Column("name", "string", "Country or aggregate name"),
        Column("is_aggregate", "boolean", "World, regional or income group aggregate computed by the ILO"),
        Column("asean", "boolean", "ASEAN member (Timor-Leste joined in 2025)"),
        Column("g20", "boolean", "G20 member country"),
    ],
)

LATEST_T = Table(
    name="country_latest",
    kind="derived",
    description="One row per country: key labour indicators for the latest non-projected year and the latest reported wages.",
    key=("ref_area",),
    min_rows=0,
    columns=[
        Column("ref_area", "string", "ISO alpha-3 country code"),
        Column("name", "string", "Country name"),
        Column("asean", "boolean", "ASEAN member"),
        Column("g20", "boolean", "G20 member"),
        Column("year", "integer", "Year of the modelled values (latest year that is not a projection)"),
        Column("unemployment_rate", "number", "Unemployment rate, 15+ (%)"),
        Column("youth_unemployment_rate", "number", "Unemployment rate, 15-24 (%)"),
        Column("labour_force_participation_rate", "number", "Labour force participation rate, 15+ (%)"),
        Column("female_participation_rate", "number", "Labour force participation rate, women 15+ (%)"),
        Column("neet_rate", "number", "Share of youth not in employment, education or training (%)"),
        Column("employment_share_agriculture", "number", "Share of employment in agriculture (%)"),
        Column("employment_share_manufacturing", "number", "Share of employment in manufacturing (%)"),
        Column("wage_employee_share", "number", "Employees as a share of employment (%)"),
        Column("output_per_worker_ppp", "number", "GDP per worker, constant 2021 PPP $"),
        Column("labour_income_share", "number", "Labour income share of GDP (%)"),
        Column("mean_monthly_earnings_ppp", "number", "Latest reported mean monthly earnings, 2021 PPP $ (very low values skipped)"),
        Column("mean_monthly_earnings_usd", "number", "Latest reported mean monthly earnings, US$"),
        Column("earnings_year", "integer", "Year of the earnings values"),
        Column("minimum_wage_ppp", "number", "Latest monthly minimum wage, 2021 PPP $ (very low values skipped)"),
        Column("minimum_wage_usd", "number", "Latest monthly minimum wage, US$"),
        Column("minimum_wage_year", "integer", "Year of the minimum wage values"),
        Column("informal_employment_rate", "number", "Latest reported informal employment rate, SDG 8.3.1 (%)"),
        Column("informality_year", "integer", "Year of the informality rate"),
    ],
)

TABLES = [MODELLED_T, REPORTED_T, INDICATORS_T, AREAS_T, LATEST_T]

# ---------- download ----------


def make_session():
    return base_session()


def get_csv(session, path, **params):
    resp = session.get(f"{API}/{path}", params=params, timeout=600)
    resp.raise_for_status()
    if resp.content[:20].lstrip().startswith(b"{"):
        raise RuntimeError(f"ILOSTAT error for {path} {params}: {resp.content[:200]!r}")
    return pd.read_csv(io.BytesIO(resp.content), encoding="utf-8-sig", low_memory=False)


def indicator(session, ilostat_id):
    return get_csv(session, "data/indicator/", id=ilostat_id, format=".csv")


def release_year(label):
    m = re.search(r"modelled estimates, \w+\.? (\d{4})", str(label))
    return int(m.group(1)) if m else None


def modelled_rows(raw, name, classif, release):
    d = raw[raw["sex"].isin(SEXES)] if "sex" in raw else raw.assign(sex="SEX_T")
    if classif:
        d = d[d["classif1"] == classif]
    status = d["obs_status"] if "obs_status" in d else pd.Series("", index=d.index)
    return pd.DataFrame({
        "ref_area": d["ref_area"], "indicator": name, "sex": d["sex"].map(SEXES), "year": d["time"].astype(int),
        "value": d["obs_value"].round(4), "is_projection": d["time"].astype(int) > release if release else False,
        "is_reported_value": status.eq("R"),
    })


def share_rows(raw, name, num, den, release):
    d = raw[raw["sex"].isin(SEXES)]
    key = ["ref_area", "sex", "time"]
    n = d[d["classif1"] == num].set_index(key)["obs_value"]
    t = d[d["classif1"] == den].set_index(key)["obs_value"]
    s = (100 * n / t.where(t > 0)).dropna().round(3).reset_index()
    return pd.DataFrame({
        "ref_area": s["ref_area"], "indicator": name, "sex": s["sex"].map(SEXES), "year": s["time"].astype(int),
        "value": s["obs_value"], "is_projection": s["time"].astype(int) > release if release else False,
        "is_reported_value": False,
    })


def reported_rows(raw, name, sources):
    d = raw.copy()
    if "sex" not in d:
        d["sex"] = "SEX_T"
    d = d[d["sex"].isin(SEXES)]
    if name == "informal_employment_rate":
        d = d[d["classif1"] == "ECO_SECTOR_TOTAL"]
        currency = pd.Series("percent", index=d.index)
    else:
        d = d[d["classif1"].isin(CURRENCIES)]
        currency = d["classif1"].map(CURRENCIES)
    status = d["obs_status"].fillna("") if "obs_status" in d else pd.Series("", index=d.index)
    return pd.DataFrame({
        "ref_area": d["ref_area"], "indicator": name, "sex": d["sex"].map(SEXES), "currency": currency,
        "year": d["time"].astype(int), "value": d["obs_value"], "source_code": d["source"],
        "source_type": d["source"].map(sources), "break_in_series": status.eq("B"), "unreliable": status.eq("U"),
        "very_low_value": currency.isin(["usd", "ppp_2021"]) & (d["obs_value"] < LOW_MONEY),
    })


def make_fetchers(_, snapshot_date):
    session = make_session()
    cache = {}

    def once(key, fn):
        if key not in cache:
            try:
                cache[key] = fn()
            except Exception as exc:  # noqa: BLE001 - remembered so a failing download is not retried per table
                cache[key] = exc
        if isinstance(cache[key], Exception):
            raise cache[key]
        return cache[key]

    def toc():
        t = get_csv(session, "metadata/toc/indicator", lang="en", format=".csv")
        return t.set_index("id")

    def raw(ilostat_id):
        return once(ilostat_id, lambda: indicator(session, ilostat_id))

    def fetch_modelled(previous):
        meta = once("toc", toc)
        frames = []
        for name, (iid, classif, _) in MODELLED.items():
            frames.append(modelled_rows(raw(iid), name, classif, release_year(meta.loc[iid, "indicator.label"])))
        for name, (iid, num, den) in SHARES.items():
            frames.append(share_rows(raw(iid), name, num, den, release_year(meta.loc[iid, "indicator.label"])))
        return pd.concat(frames, ignore_index=True)

    def fetch_reported(previous):
        sources = once("sources", lambda: get_csv(session, "metadata/dic/", var="source", lang="en", format=".csv")
                       .drop_duplicates("source").set_index("source")["source.label"])
        return pd.concat([reported_rows(raw(iid), name, sources) for name, (iid, _) in REPORTED.items()], ignore_index=True)

    def fetch_indicators(previous):
        meta = once("toc", toc)
        rows = []
        for name, (iid, classif, unit) in MODELLED.items():
            rows.append(("modelled_estimates", name, iid, meta.loc[iid, "indicator.label"], unit, iid))
        for name, (iid, num, den) in SHARES.items():
            label = f"{num} as a share of {den}, from: {meta.loc[iid, 'indicator.label']}"
            rows.append(("modelled_estimates", name, f"{iid} ({num})", label, "% of employment", iid))
        for name, (iid, unit) in REPORTED.items():
            rows.append(("earnings_and_informality", name, iid, meta.loc[iid, "indicator.label"], unit, iid))
        out = []
        for table, name, shown, label, unit, iid in rows:
            rel = re.search(r"modelled estimates, (\w+\.? \d{4})", str(label))
            out.append({"table": table, "indicator": name, "ilostat_id": shown, "label": label, "unit": unit,
                        "release": rel.group(1) if rel else None,
                        "last_update": pd.to_datetime(meta.loc[iid, "last.update"], dayfirst=True, errors="coerce")})
        return pd.DataFrame(out, columns=INDICATORS_T.column_names)

    def fetch_areas(previous):
        d = get_csv(session, "metadata/dic/", var="ref_area", lang="en", format=".csv")
        d = d.rename(columns={"ref_area.label": "name"}).drop_duplicates("ref_area")
        return d.assign(is_aggregate=d["ref_area"].str.match(r"^X[0-9A-Z]{2}$"), asean=d["ref_area"].isin(ASEAN),
                        g20=d["ref_area"].isin(G20))[AREAS_T.column_names]

    return {"modelled_estimates": fetch_modelled, "earnings_and_informality": fetch_reported,
            "indicators": fetch_indicators, "areas": fetch_areas}


# ---------- derived ----------


def country_latest(modelled, reported, areas):
    if modelled is None or modelled.empty or areas is None or areas.empty:
        return pd.DataFrame(columns=LATEST_T.column_names)
    countries = areas[~areas["is_aggregate"].astype(bool)].set_index("ref_area")
    m = modelled[(modelled["sex"] == "total") & ~modelled["is_projection"].astype(bool)
                 & modelled["ref_area"].isin(countries.index)]
    if m.empty:
        return pd.DataFrame(columns=LATEST_T.column_names)
    year = int(m["year"].max())
    wide = m[m["year"] == year].pivot_table(index="ref_area", columns="indicator", values="value", aggfunc="first")
    fem = modelled[(modelled["indicator"] == "labour_force_participation_rate") & (modelled["sex"] == "female")
                   & (modelled["year"] == year)].set_index("ref_area")["value"]
    out = pd.DataFrame(index=wide.index)
    out["year"] = year
    for col in ("unemployment_rate", "youth_unemployment_rate", "labour_force_participation_rate", "neet_rate",
                "employment_share_agriculture", "employment_share_manufacturing", "wage_employee_share",
                "output_per_worker_ppp", "labour_income_share"):
        out[col] = wide[col] if col in wide else None
    out["female_participation_rate"] = fem

    def last(ind, currency, value_col, year_col):
        if reported is None or reported.empty:
            return
        r = reported[(reported["indicator"] == ind) & (reported["currency"] == currency) & (reported["sex"] == "total")
                     & ~reported["very_low_value"].astype(bool)]
        r = r.sort_values(["year", "source_code"]).groupby("ref_area").tail(1).set_index("ref_area")
        out[value_col] = r["value"]
        if year_col:
            out[year_col] = r["year"]

    last("mean_monthly_earnings", "ppp_2021", "mean_monthly_earnings_ppp", "earnings_year")
    last("mean_monthly_earnings", "usd", "mean_monthly_earnings_usd", None)
    last("minimum_wage_monthly", "ppp_2021", "minimum_wage_ppp", "minimum_wage_year")
    last("minimum_wage_monthly", "usd", "minimum_wage_usd", None)
    last("informal_employment_rate", "percent", "informal_employment_rate", "informality_year")
    out = out.join(countries[["name", "asean", "g20"]], how="inner").reset_index()
    return out.reindex(columns=LATEST_T.column_names).sort_values("ref_area").reset_index(drop=True)


def derive(frames):
    return {"country_latest": country_latest(frames.get("modelled_estimates"), frames.get("earnings_and_informality"),
                                             frames.get("areas"))}


# ---------- description ----------


def overview(frames):
    lat = country_latest((frames or {}).get("modelled_estimates"), (frames or {}).get("earnings_and_informality"),
                         (frames or {}).get("areas"))
    if lat.empty:
        return "(computed when the dataset is built)"
    a = lat[lat["asean"].astype(bool)].sort_values("unemployment_rate")
    lines = [f"{len(lat)} countries; modelled values below are for {int(lat['year'].iloc[0])}.", "",
             "ASEAN at a glance:", "",
             "| Country | Unemployment | Youth unemployment | Agriculture share | Informality (year) | Minimum wage, PPP $ (year) |",
             "|---|---|---|---|---|---|"]
    fmt = lambda v, y=None, d=1: "" if pd.isna(v) else (f"{v:,.{d}f}" + (f" ({int(y)})" if y is not None and pd.notna(y) else ""))
    for r in a.itertuples():
        lines.append(f"| {r.name} | {fmt(r.unemployment_rate)}% | {fmt(r.youth_unemployment_rate)}% | "
                     f"{fmt(r.employment_share_agriculture)}% | {fmt(r.informal_employment_rate, r.informality_year)} | "
                     f"{fmt(r.minimum_wage_ppp, r.minimum_wage_year, 0)} |")
    return "\n".join(lines)


def describe(snapshot_date, tables_written, frames=None):
    return "\n".join([
        "**How the world works and what it earns**: unemployment, youth unemployment, participation, NEET, "
        "underemployment, hours, productivity, labour income share and employment by sector for 189 countries and "
        "the ILO's world, regional and income-group aggregates since 1991 (with two years of ILO projections), plus "
        "reported monthly earnings, minimum wages and informal employment rates.",
        "",
        "## Why this dataset",
        "",
        "- **Complete and comparable**: the ILO modelled estimates fill gaps so every country has every year, "
        "which makes cross-country work and charts straightforward.",
        "- **Wages next to the labour market**: mean and median earnings and minimum wages in local currency, US$ "
        "and 2021 PPP $, with the source type of each figure.",
        "- **Ready for HR, operations and policy questions**: productivity per worker and per hour, the shift out "
        "of agriculture, wage-employee share and informality are in one tidy long table.",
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
        "- **Modelled vs reported**: `modelled_estimates` are ILO estimates (projections are flagged); "
        "`earnings_and_informality` holds what countries reported, so coverage and definitions vary by country.",
        "- **Informality**: SDG 8.3.1 counts all informal jobs, including informal employees, so it is often higher "
        "than national definitions (for example Statistics Indonesia's).",
        "- **Money**: compare countries in `ppp_2021` or `usd`; local currency is for one country over time. "
        "Several sources can exist for one country and year (`source_code`).",
        "- **Minimum wages** are as reported to the ILO; where they differ by region or sector, countries report one "
        "reference rate (Indonesia's figure matches Jakarta's provincial minimum wage).",
        "- **`very_low_value`** flags US$ or PPP wages under 10 a month: some are real (statutory wages unchanged "
        "for decades), others are currency errors at the source (Cambodia's US$200 minimum wage is recorded in "
        "riel). They are kept in the data and left out of `country_latest`.",
        "- **Shares** (sector, wage employees) are computed here from the ILO's modelled employment counts.",
        "",
        "## Updates",
        "",
        f"Rebuilt monthly from ILOSTAT. Last update: {snapshot_date:%Y-%m-%d} (UTC).",
        "",
        "## Source and terms",
        "",
        "International Labour Organization, ILOSTAT database (https://ilostat.ilo.org), retrieved through the "
        "ILOSTAT bulk download service. Licensed CC BY 4.0. Not affiliated with or endorsed by the ILO.",
    ])


SPEC = DatasetSpec(
    name="ilo-labour",
    slug="world-labour-markets-wages-ilostat",
    title="World Labour Markets & Wages (ILOSTAT)",
    subtitle="Unemployment, productivity, sectors, earnings and minimum wages since 1991",
    license="CC-BY-4.0",
    keywords=["economics", "government", "asia", "tabular", "data visualization"],
    tables=TABLES,
    sources="International Labour Organization, ILOSTAT (https://ilostat.ilo.org), CC BY 4.0. "
            "Built monthly by https://github.com/daniel766hi/kaggle-compe",
    make_fetchers=make_fetchers,
    derive=derive,
    describe=describe,
    cover=ASSETS / "ilo-labour-cover.png",
    update_frequency="monthly",
    run_days=(26,),
)
