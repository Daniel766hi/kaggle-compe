"""Offline tests for the IMF World Economic Outlook and ILOSTAT labour datasets."""

import dataclasses
import json

import pandas as pd

from kaggle_pipeline import pipeline
from kaggle_pipeline.datasets import ilo_labour as ilo
from kaggle_pipeline.datasets import imf_weo as imf


class Resp:
    def __init__(self, content=b"", status=200, payload=None):
        self.content, self.status_code, self.payload = content, status, payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self.payload


def build(module, session, out, monkeypatch, previous=None, day="2026-11-27"):
    monkeypatch.setattr(module, "make_session", lambda: session)
    spec = dataclasses.replace(module.SPEC, tables=[dataclasses.replace(t, min_rows=1) for t in module.TABLES])
    report = pipeline.build(spec, out, previous, pd.Timestamp(day), "u/s")
    assert not report.failed, report.failed
    meta = json.loads((out / "dataset-metadata.json").read_text())
    for resource in meta["resources"]:
        assert all(f["description"] for f in resource["schema"]["fields"]), resource["path"]
    return meta


# ---------- IMF WEO ----------

class IMFSession:
    def __init__(self, edition="October 2026", growth=5.1):
        self.edition, self.growth = edition, growth

    def get(self, url, timeout=None):
        path = url.rsplit("/v1/", 1)[1]
        src = f"World Economic Outlook ({self.edition})"
        if path == "indicators":
            return Resp(payload={"indicators": {
                "NGDP_RPCH": {"label": "Real GDP growth", "unit": "Annual percent change", "dataset": "WEO", "source": src,
                              "description": "Annual  percentages\nof constant price GDP"},
                "PCPIPCH": {"label": "Inflation", "unit": "Annual percent change", "dataset": "WEO", "source": src},
                "OTHER": {"label": "Not WEO", "dataset": "FM", "source": "Fiscal Monitor"}}})
        if path in ("countries", "regions", "groups"):
            data = {"countries": {"IDN": {"label": "Indonesia"}, "USA": {"label": "United States"}},
                    "regions": {"SEQ": {"label": "Southeast Asia"}}, "groups": {"WEOWORLD": {"label": "World"}}}[path]
            return Resp(payload={path: data})
        year = int(self.edition[-4:])
        series = {str(y): (self.growth if y == year else 4.0) for y in range(year - 2, year + 6)}
        return Resp(payload={"values": {path: {"IDN": series, "WEOWORLD": {str(year): 3.1, str(year + 1): None}}}})


def test_edition_is_read_from_sources():
    assert imf.edition_of({"A": {"source": "World Economic Outlook (April 2027)"},
                           "B": {"source": "World Economic Outlook (April 2027)"},
                           "C": {"source": "World Economic Outlook (October 2026)"}}) == "2027-04"


def test_weo_keeps_editions_and_measures_revisions(tmp_path, monkeypatch):
    meta = build(imf, IMFSession(), tmp_path / "v1", monkeypatch)
    assert "October 2026" in meta["description"] or "2026-10" in meta["description"]
    v1 = pd.read_csv(tmp_path / "v1" / "weo_values.csv")
    assert set(v1["indicator"]) == {"NGDP_RPCH", "PCPIPCH"}  # only WEO indicators
    assert v1[v1["area_code"] == "WEOWORLD"]["value"].notna().all()  # missing values dropped
    idn = v1[(v1["area_code"] == "IDN") & (v1["indicator"] == "NGDP_RPCH")].set_index("year")
    assert idn.loc[2026, "years_ahead"] == 0 and idn.loc[2031, "years_ahead"] == 5
    out = pd.read_csv(tmp_path / "v1" / "latest_outlook.csv").set_index("area_code")
    assert out.loc["IDN", "gdp_growth_this_year"] == 5.1 and out.loc["IDN", "gdp_growth_5y_ahead"] == 4.0
    assert out.loc["IDN", "name"] == "Indonesia" and out.loc["WEOWORLD", "kind"] == "group"
    areas = pd.read_csv(tmp_path / "v1" / "areas.csv").set_index("area_code")
    assert areas.loc["IDN", "asean"] and areas.loc["IDN", "g20"] and not areas.loc["USA", "asean"]
    assert pd.read_csv(tmp_path / "v1" / "forecast_revisions.csv").empty

    build(imf, IMFSession("April 2027", growth=4.7), tmp_path / "v2", monkeypatch, previous=tmp_path / "v1", day="2027-04-20")
    v2 = pd.read_csv(tmp_path / "v2" / "weo_values.csv")
    assert set(v2["edition"]) == {"2026-10", "2027-04"} and len(v2) > len(v1)
    rev = pd.read_csv(tmp_path / "v2" / "forecast_revisions.csv")
    r = rev[(rev["area_code"] == "IDN") & (rev["indicator"] == "NGDP_RPCH")].set_index("year")
    assert r.loc[2027, "previous_value"] == 4.0 and r.loc[2027, "value"] == 4.7 and r.loc[2027, "revision"] == 0.7
    assert r.loc[2027, "previous_edition"] == "2026-10" and r.loc[2027, "years_ahead"] == 0
    assert pd.read_csv(tmp_path / "v2" / "latest_outlook.csv")["edition"].eq("2027-04").all()


# ---------- ILOSTAT ----------

def csv(rows, cols):
    return ("﻿" + ",".join(f'"{c}"' for c in cols) + "\n" + "\n".join(",".join(map(str, r)) for r in rows)).encode()


MOD = ["ref_area", "source", "indicator", "sex", "classif1", "time", "obs_value", "obs_status"]
NOC = ["ref_area", "source", "indicator", "time", "obs_value"]
REP = ["ref_area", "source", "indicator", "sex", "classif1", "time", "obs_value", "obs_status"]


def ilo_files():
    files, by_id = {}, {}
    for name, (iid, classif, _) in ilo.MODELLED.items():
        by_id.setdefault(iid, []).append(classif)
    for iid, classifs in by_id.items():
        if "_NOC_" in iid:
            files[iid] = csv([("IDN", "XA:1", iid, y, 30000 + y) for y in (2024, 2025, 2026)], NOC)
            continue
        rows = []
        for classif in classifs:
            for y, v in ((2024, 3.5), (2025, 3.2), (2026, 3.0)):
                v += 10 if classif == "AGE_YTHADULT_Y15-24" else 0
                for sex in ("SEX_T", "SEX_F"):
                    rows.append(("IDN", "XA:1", iid, sex, classif or "", y, v + (20 if sex == "SEX_F" else 0), "R" if y == 2024 else ""))
                    rows.append(("X01", "XA:1", iid, sex, classif or "", y, 5.0, ""))
        if classifs[0]:
            rows.append(("IDN", "XA:1", iid, "SEX_T", "AGE_OTHER", 2025, 99.0, ""))  # other age group must be ignored
        cols = MOD if classifs[0] else [c for c in MOD if c != "classif1"]
        files[iid] = csv([r if classifs[0] else r[:4] + r[5:] for r in rows], cols)
    eco = [("IDN", "XA:1", "E", "SEX_T", c, 2025, v, "") for c, v in
           (("ECO_SECTOR_TOTAL", 1000), ("ECO_SECTOR_AGR", 270), ("ECO_SECTOR_IND", 230), ("ECO_SECTOR_SER", 500),
            ("ECO_AGGREGATE_TOTAL", 1000), ("ECO_AGGREGATE_MAN", 140))]
    files["EMP_2EMP_SEX_ECO_NB_A"] = csv(eco, MOD)
    files["EMP_2EMP_SEX_STE_NB_A"] = csv([("IDN", "XA:1", "S", "SEX_T", "STE_ICSE93_TOTAL", 2025, 1000, ""),
                                          ("IDN", "XA:1", "S", "SEX_T", "STE_ICSE93_1", 2025, 466, "")], MOD)
    files["EAR_EMTA_SEX_CUR_NB_A"] = csv([("IDN", "BA:510", "E", "SEX_T", "CUR_TYPE_PPP", 2024, 560.5, ""),
                                          ("IDN", "BA:510", "E", "SEX_T", "CUR_TYPE_USD", 2024, 180.5, ""),
                                          ("IDN", "BA:510", "E", "SEX_T", "CUR_TYPE_LCU", 2024, 2861252, "B")], REP)
    files["EAR_EMTM_SEX_CUR_NB_A"] = csv([("IDN", "BA:510", "E", "SEX_T", "CUR_TYPE_USD", 2024, 145.2, "")], REP)
    files["EAR_INEE_CUR_NB_A"] = csv([("IDN", "FX:1", "M", "CUR_TYPE_USD", 2024, 319.6),
                                      ("KHM", "FX:2", "M", "CUR_TYPE_USD", 2024, 0.049),
                                      ("KHM", "FX:2", "M", "CUR_TYPE_LCU", 2024, 200)],
                                     ["ref_area", "source", "indicator", "classif1", "time", "obs_value"])
    files["SDG_0831_SEX_ECO_RT_A"] = csv([("IDN", "BA:510", "I", "SEX_T", "ECO_SECTOR_TOTAL", 2024, 88.3, ""),
                                          ("IDN", "BA:510", "I", "SEX_T", "ECO_SECTOR_AGR", 2024, 98.6, "")], REP)
    toc = [(iid, '"Something -- ILO modelled estimates, Nov. 2025"' if iid[4] == "2" else '"Reported thing"',
            '"02/12/2025 13:33:47"')
           for iid in {v[0] for v in ilo.MODELLED.values()} | {v[0] for v in ilo.SHARES.values()} | {v[0] for v in ilo.REPORTED.values()}]
    files["toc"] = csv(toc, ["id", "indicator.label", "last.update"])
    files["source"] = csv([("BA:510", '"LFS - National Labour Force Survey"', "IDN"), ("BA:510", '"LFS"', "IDN"),
                           ("FX:1", '"ADM - Labour legislation"', "IDN")], ["source", "source.label", "ref_area"])
    files["ref_area"] = csv([("IDN", "Indonesia"), ("KHM", "Cambodia"), ("X01", "World")], ["ref_area", "ref_area.label"])
    return files


class ILOSession:
    def __init__(self):
        self.files, self.calls = ilo_files(), []

    def get(self, url, params=None, timeout=None):
        key = params.get("id") or params.get("var") or "toc"
        self.calls.append(key)
        return Resp(self.files[key])


def test_release_year():
    assert ilo.release_year("Unemployment rate -- ILO modelled estimates, Nov. 2025 (%)") == 2025
    assert ilo.release_year("Monthly minimum wage by currency") is None


def test_ilo_build_shares_flags_and_latest(tmp_path, monkeypatch):
    session = ILOSession()
    meta = build(ilo, session, tmp_path, monkeypatch)
    assert session.calls.count("UNE_2EAP_SEX_AGE_RT_A") == 1  # adult and youth unemployment share one download
    m = pd.read_csv(tmp_path / "modelled_estimates.csv")
    u = m[(m["indicator"] == "unemployment_rate") & (m["ref_area"] == "IDN") & (m["sex"] == "total")].set_index("year")
    assert u.loc[2025, "value"] == 3.2 and u.loc[2026, "is_projection"] and not u.loc[2025, "is_projection"]
    assert u.loc[2024, "is_reported_value"] and 99.0 not in set(m["value"])
    s = m[m["ref_area"] == "IDN"].set_index("indicator")
    assert s.loc["employment_share_agriculture", "value"] == 27.0 and s.loc["employment_share_manufacturing", "value"] == 14.0
    assert s.loc["wage_employee_share", "value"] == 46.6
    r = pd.read_csv(tmp_path / "earnings_and_informality.csv")
    assert r[r["indicator"] == "informal_employment_rate"]["value"].tolist() == [88.3]  # total only
    khm = r[r["ref_area"] == "KHM"].set_index("currency")
    assert khm.loc["usd", "very_low_value"] and not khm.loc["local", "very_low_value"]
    lcu = r[(r["ref_area"] == "IDN") & (r["currency"] == "local")].iloc[0]
    assert lcu["break_in_series"] and lcu["source_type"] == "LFS - National Labour Force Survey"
    lat = pd.read_csv(tmp_path / "country_latest.csv").set_index("ref_area")
    assert list(lat.index) == ["IDN", "KHM"] or "X01" not in lat.index
    i = lat.loc["IDN"]
    assert i["year"] == 2025 and i["unemployment_rate"] == 3.2 and i["female_participation_rate"] == 23.2
    assert i["youth_unemployment_rate"] == 13.2
    assert i["mean_monthly_earnings_ppp"] == 560.5 and i["minimum_wage_usd"] == 319.6 and i["informality_year"] == 2024
    assert "KHM" not in lat.index or pd.isna(lat.loc["KHM", "minimum_wage_usd"])  # flagged value skipped
    ind = pd.read_csv(tmp_path / "indicators.csv").set_index("indicator")
    assert ind.loc["unemployment_rate", "release"] == "Nov. 2025"
    assert "Indonesia" in meta["description"]


def test_ilo_failed_download_is_not_retried_per_table(monkeypatch):
    session = ILOSession()
    del session.files["EAR_INEE_CUR_NB_A"]
    monkeypatch.setattr(ilo, "make_session", lambda: session)
    f = ilo.make_fetchers(None, pd.Timestamp("2026-11-27"))
    for _ in range(2):
        try:
            f["earnings_and_informality"](None)
        except KeyError:
            pass
    assert session.calls.count("EAR_INEE_CUR_NB_A") == 1
