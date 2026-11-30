# %% [markdown]
# # Jobs, productivity and pay: ASEAN in the world labour market
#
# This notebook explores **[World Labour Markets & Wages (ILOSTAT)](https://www.kaggle.com/datasets/danielaijdkx/world-labour-markets-wages-ilostat)**,
# built from the International Labour Organization's ILOSTAT database.
#
# **Questions answered**
# 1. How fast have ASEAN economies moved workers out of agriculture?
# 2. Do countries with higher output per worker pay more?
# 3. How high are minimum wages compared with average earnings?
# 4. How do young people fare: unemployment and NEET, by sex?
# 5. How informal is work, and how does it relate to wage employment?
#
# The numbers in the text are computed from the data each time the notebook runs.

# %%
import glob
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

INK2, GRID, SURFACE = "#52514e", "#e6e5e0", "#fcfcfb"
plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE, "axes.edgecolor": GRID,
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID,
    "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left", "font.size": 10.5,
    "figure.figsize": (11, 4.6), "figure.dpi": 110, "legend.frameon": False,
})


def find(name):
    for root in ("/kaggle/input", os.environ.get("DATA_ROOT", "../input")):
        hits = glob.glob(f"{root}/**/{name}", recursive=True)
        if hits:
            return hits[0]
    raise FileNotFoundError(name)


m = pd.read_csv(find("modelled_estimates.csv"))
rep = pd.read_csv(find("earnings_and_informality.csv"))
areas = pd.read_csv(find("areas.csv"), keep_default_na=False, na_values=[""])
latest = pd.read_csv(find("country_latest.csv"), keep_default_na=False, na_values=[""])
name = areas.set_index("ref_area")["name"].replace({"Lao People's Democratic Republic": "Lao PDR"})
asean = areas[areas["asean"]]["ref_area"].tolist()
year = int(latest["year"].iloc[0])
print(f"{m['ref_area'].nunique()} countries and aggregates, {m['indicator'].nunique()} modelled indicators to {m['year'].max()}; "
      f"{len(rep):,} reported earnings, minimum wage and informality values; latest non-projected year {year}")


def ind(indicator, sex="total"):
    return m[(m["indicator"] == indicator) & (m["sex"] == sex)].pivot(index="year", columns="ref_area", values="value")

# %% [markdown]
# ## 1. Leaving the farm
#
# Share of employment in agriculture, 1991 and the latest year, ASEAN members and the world (X01).

# %%
agri = ind("employment_share_agriculture")
first = agri.index.min()
cols = [c for c in asean + ["X01"] if c in agri]
d = pd.DataFrame({"then": agri.loc[first, cols], "now": agri.loc[year, cols]}).sort_values("now")
fig, ax = plt.subplots(figsize=(11, 5.5))
yy = np.arange(len(d))
ax.hlines(yy, d["now"], d["then"], color=GRID, lw=6)
ax.scatter(d["then"], yy, color=INK2, s=25, label=str(first), zorder=3)
ax.scatter(d["now"], yy, color=["#eb6834" if c == "IDN" else "#2a78d6" for c in d.index], s=34, label=str(year), zorder=3)
ax.set_yticks(yy, name.reindex(d.index)); ax.grid(axis="y", visible=False); ax.legend(loc="lower right")
ax.set_xlabel("Share of employment in agriculture (%)"); ax.set_title(f"Employment in agriculture, {first} vs {year}")
plt.show()
drop = (d["then"] - d["now"]).drop("X01", errors="ignore").sort_values(ascending=False)
print(f"Largest falls (pp): " + ", ".join(f"{name[c]} {v:.0f}" for c, v in drop.head(3).items())
      + f". Indonesia: {d.loc['IDN', 'then']:.0f}% -> {d.loc['IDN', 'now']:.0f}%.")

# %% [markdown]
# ## 2. Productivity and pay
#
# Output per worker (2021 PPP $) against the latest reported mean monthly earnings (2021 PPP $), countries with both.

# %%
p = latest.dropna(subset=["output_per_worker_ppp", "mean_monthly_earnings_ppp"])
p = p[p["earnings_year"] >= year - 6]
fig, ax = plt.subplots(figsize=(11, 6))
is_a = p["asean"]
ax.scatter(p.loc[~is_a, "output_per_worker_ppp"], p.loc[~is_a, "mean_monthly_earnings_ppp"], color="#c3c2b7", s=20)
ax.scatter(p.loc[is_a, "output_per_worker_ppp"], p.loc[is_a, "mean_monthly_earnings_ppp"], color="#eb6834", s=40)
for r in p[is_a].itertuples():
    ax.annotate(name.get(r.ref_area, r.ref_area), (r.output_per_worker_ppp, r.mean_monthly_earnings_ppp), fontsize=8.5,
                xytext=(4, 2), textcoords="offset points", color=INK2)
ax.set_xscale("log"); ax.set_yscale("log")
ax.set_xlabel("Output per worker, 2021 PPP $ (log)"); ax.set_ylabel("Mean monthly earnings, 2021 PPP $ (log)")
ax.set_title("Countries that produce more per worker pay more (ASEAN in orange)")
plt.show()
corr = np.corrcoef(np.log(p["output_per_worker_ppp"]), np.log(p["mean_monthly_earnings_ppp"]))[0, 1]
print(f"{len(p)} countries with earnings reported since {year - 6}; correlation of the logs: {corr:.2f}. "
      f"Annual earnings (12 x monthly) as a share of output per worker, median: "
      f"{(p['mean_monthly_earnings_ppp'] * 12 / p['output_per_worker_ppp']).median():.0%}.")

# %% [markdown]
# ## 3. Minimum wages against average earnings
#
# Statutory monthly minimum wage divided by mean monthly earnings in the same year and currency (local currency),
# for the most recent year each country has both. Countries with values flagged `very_low_value` are excluded.
#
# Where minimum wages differ by region, countries report one reference rate. Indonesia's is Jakarta's provincial
# minimum wage, the highest in the country, so comparing it with national average earnings overstates the ratio.

# %%
r = rep[(rep["currency"] == "local") & (rep["sex"] == "total")]
mw = r[r["indicator"] == "minimum_wage_monthly"].groupby(["ref_area", "year"])["value"].first()
me = r[r["indicator"] == "mean_monthly_earnings"].groupby(["ref_area", "year"])["value"].first()
ratio = (mw / me).dropna().reset_index(name="ratio")
ratio = ratio[ratio["year"] >= year - 6].sort_values("year").groupby("ref_area").tail(1)
bad = rep[rep["very_low_value"]]["ref_area"].unique()
ratio = ratio[~ratio["ref_area"].isin(bad) & ratio["ratio"].between(0.05, 2)]
fig, ax = plt.subplots()
ax.hist(ratio["ratio"] * 100, bins=30, color="#c3c2b7")
for c in [c for c in asean if c in set(ratio["ref_area"])]:
    x = ratio.set_index("ref_area").loc[c, "ratio"] * 100
    ax.axvline(x, color="#eb6834", lw=1.5); ax.text(x + 0.5, ax.get_ylim()[1] * 0.9, name[c], rotation=90, fontsize=8, va="top")
ax.set_xlabel("Minimum wage as % of mean monthly earnings"); ax.set_ylabel("Countries")
ax.set_title("How high is the minimum wage? (ASEAN members marked)")
plt.show()
print(f"{len(ratio)} countries; median {ratio['ratio'].median():.0%}. ASEAN: "
      + ", ".join(f"{name[c]} {v:.0%}" for c, v in ratio.set_index('ref_area')['ratio'].reindex(asean).dropna().items()))

# %% [markdown]
# ## 4. Young people: unemployment and NEET
#
# Youth (15-24) unemployment and NEET rates for women and men, ASEAN members, latest non-projected year.

# %%
rows = []
for sex in ("female", "male"):
    for k in ("youth_unemployment_rate", "neet_rate"):
        rows.append(ind(k, sex).loc[year].rename(f"{k}_{sex}"))
y = pd.concat(rows, axis=1).reindex([c for c in asean if c in agri]).sort_values("neet_rate_female")
fig, axes = plt.subplots(1, 2, figsize=(12, 5), sharey=True)
for ax, k, title in ((axes[0], "youth_unemployment_rate", "Youth unemployment (%)"), (axes[1], "neet_rate", "NEET rate (%)")):
    yy = np.arange(len(y))
    ax.barh(yy - 0.2, y[f"{k}_female"], height=0.4, color="#e87ba4", label="Women")
    ax.barh(yy + 0.2, y[f"{k}_male"], height=0.4, color="#2a78d6", label="Men")
    ax.set_title(title, fontsize=11); ax.grid(axis="y", visible=False)
axes[0].set_yticks(np.arange(len(y)), name.reindex(y.index)); axes[1].legend(loc="lower right")
plt.suptitle(f"Young people in ASEAN, {year}", x=0.01, ha="left", fontweight="bold"); plt.tight_layout(); plt.show()
gap = (y["neet_rate_female"] - y["neet_rate_male"]).sort_values(ascending=False)
print("Gap between young women's and young men's NEET rates (pp): " + ", ".join(f"{name[c]} {v:+.1f}" for c, v in gap.items()))

# %% [markdown]
# ## 5. Informal work and wage employment
#
# Latest reported informal employment rate (SDG 8.3.1) against the modelled share of employees in employment.

# %%
q = latest.dropna(subset=["informal_employment_rate", "wage_employee_share"])
q = q[q["informality_year"] >= year - 6]
fig, ax = plt.subplots(figsize=(11, 5.5))
ax.scatter(q["wage_employee_share"], q["informal_employment_rate"], color="#c3c2b7", s=20)
qa = q[q["asean"]]
ax.scatter(qa["wage_employee_share"], qa["informal_employment_rate"], color="#eb6834", s=40)
for rr in qa.itertuples():
    ax.annotate(name.get(rr.ref_area, rr.ref_area), (rr.wage_employee_share, rr.informal_employment_rate), fontsize=8.5,
                xytext=(4, 2), textcoords="offset points", color=INK2)
ax.set_xlabel(f"Employees as % of employment ({year})"); ax.set_ylabel("Informal employment rate (%)")
ax.set_title("More wage jobs, less informality (ASEAN in orange)")
plt.show()
print(f"{len(q)} countries; correlation {q['wage_employee_share'].corr(q['informal_employment_rate']):.2f}. "
      f"Indonesia: {latest.set_index('ref_area').loc['IDN', 'informal_employment_rate']:.0f}% informal (ILO SDG 8.3.1 "
      f"definition, {int(latest.set_index('ref_area').loc['IDN', 'informality_year'])}), "
      f"{latest.set_index('ref_area').loc['IDN', 'wage_employee_share']:.0f}% employees.")

# %% [markdown]
# ## Takeaways
#
# - ASEAN economies have moved large shares of workers out of agriculture since 1991; section 1 prints how far.
# - Countries with higher output per worker report higher average earnings, closely (section 2's correlation).
# - Minimum wages sit at very different levels relative to average pay; section 3 places ASEAN members
#   (Indonesia's ratio uses Jakarta's minimum wage, so it is not comparable).
# - Young women are more often NEET than young men in most ASEAN members (section 4).
# - Informality falls as wage employment rises; the ILO's definition is broader than most national ones.
#
# **Limits**: modelled estimates fill gaps with models; reported earnings come from different surveys and years;
# minimum wages are one reference rate per country (e.g. Jakarta's for Indonesia).
