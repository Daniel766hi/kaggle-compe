# %% [markdown]
# # The IMF's outlook: growth, inflation and debt to 2031
#
# This notebook explores **[IMF World Economic Outlook: Forecasts](https://www.kaggle.com/datasets/danielaijdkx/imf-world-economic-outlook-forecasts)**,
# built from the IMF World Economic Outlook database. Statistical data for analysis, not investment advice.
#
# **Questions answered**
# 1. How does the IMF's world growth forecast compare with the last 45 years?
# 2. Where is growth expected, and how do ASEAN economies compare with the G7?
# 3. Who added the most government debt since 2019?
# 4. What does the outlook look like for Indonesia?
# 5. How are forecasts revised from one edition to the next?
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


values = pd.read_csv(find("weo_values.csv"))
areas = pd.read_csv(find("areas.csv"), keep_default_na=False, na_values=[""])
outlook = pd.read_csv(find("latest_outlook.csv"), keep_default_na=False, na_values=[""])
revisions = pd.read_csv(find("forecast_revisions.csv"))
edition = values["edition"].max()
year = int(edition[:4])
v = values[values["edition"] == edition]
name = areas.set_index("area_code")["name"]
print(f"Edition {edition}: {v['area_code'].nunique()} economies and groups, {v['indicator'].nunique()} indicators, "
      f"{v['year'].min()}-{v['year'].max()}; editions held: {', '.join(sorted(values['edition'].unique()))}")


def series(code, area):
    return v[(v["indicator"] == code) & (v["area_code"] == area)].set_index("year")["value"].sort_index()

# %% [markdown]
# ## 1. World growth: history and forecast
#
# Real GDP growth of the world economy (PPP weights). Years from the edition year on are the IMF's forecast.

# %%
w = series("NGDP_RPCH", "WEOWORLD")
hist, fc = w[w.index < year], w[w.index >= year]
fig, ax = plt.subplots()
ax.plot(hist.index, hist.values, color="#2a78d6", lw=2, label="History")
ax.plot(fc.index, fc.values, color="#eb6834", lw=2.4, ls="--", marker="o", ms=4, label=f"Forecast ({edition} edition)")
ax.axhline(hist[hist.index >= 2000].mean(), color=INK2, lw=1, ls=":")
ax.text(1981, hist[hist.index >= 2000].mean() + 0.2, "2000-latest average", color=INK2, fontsize=9)
ax.set_ylabel("Real GDP growth (%)"); ax.set_title("World GDP growth, 1980 to five years ahead"); ax.legend()
plt.show()
print(f"Average 2000-{year - 1}: {hist[hist.index >= 2000].mean():.1f}%. Forecast {year}: {fc.iloc[0]:.1f}%, "
      f"{year + 1}: {fc.iloc[1]:.1f}%, {fc.index[-1]}: {fc.iloc[-1]:.1f}%. Worst years: "
      + ", ".join(f"{y} ({g:.1f}%)" for y, g in hist.nsmallest(3).items()))

# %% [markdown]
# ## 2. Where growth is expected: ASEAN and the G7
#
# Growth this year, next year and five years ahead for ASEAN members and the G7.

# %%
asean = areas[areas["asean"]]["area_code"].tolist()
g7 = ["USA", "JPN", "DEU", "GBR", "FRA", "ITA", "CAN"]
o = outlook.set_index("area_code")
show = o.loc[[c for c in asean + g7 if c in o.index]].sort_values("gdp_growth_this_year")
fig, ax = plt.subplots(figsize=(11, 7))
y = np.arange(len(show))
ax.barh(y - 0.2, show["gdp_growth_this_year"], height=0.4, color=["#eb6834" if c in asean else "#2a78d6" for c in show.index],
        label=f"{year}")
ax.scatter(show["gdp_growth_5y_ahead"], y + 0.2, color=INK2, s=22, zorder=3, label=f"{year + 5} (medium term)")
ax.set_yticks(y, show["name"]); ax.grid(axis="y", visible=False); ax.legend(loc="lower right")
ax.set_xlabel("Real GDP growth (%)"); ax.set_title("ASEAN (orange) and G7 (blue): growth outlook")
plt.show()
a, g = o.loc[[c for c in asean if c in o.index]], o.loc[g7]
print(f"Median {year} growth: ASEAN {a['gdp_growth_this_year'].median():.1f}% vs G7 {g['gdp_growth_this_year'].median():.1f}%. "
      f"Fastest in ASEAN: {name[a['gdp_growth_this_year'].idxmax()]} ({a['gdp_growth_this_year'].max():.1f}%).")

# %% [markdown]
# ## 3. Government debt since 2019
#
# General government gross debt (% of GDP) in 2019 and this year, for G20 countries the IMF covers.

# %%
g20 = areas[areas["g20"]]["area_code"].tolist()
debt = v[(v["indicator"] == "GGXWDG_NGDP") & v["area_code"].isin(g20)].pivot(index="area_code", columns="year", values="value")
d = pd.DataFrame({"2019": debt[2019], "now": debt[year]}).dropna()
d["change"] = d["now"] - d["2019"]
d = d.sort_values("change")
fig, ax = plt.subplots(figsize=(11, 6.5))
yy = np.arange(len(d))
ax.hlines(yy, d["2019"], d["now"], color=GRID, lw=6)
ax.scatter(d["2019"], yy, color=INK2, s=25, label="2019", zorder=3)
ax.scatter(d["now"], yy, color=["#e34948" if c > 0 else "#1baf7a" for c in d["change"]], s=32, label=str(year), zorder=3)
ax.set_yticks(yy, name.reindex(d.index).fillna(pd.Series(d.index, index=d.index))); ax.grid(axis="y", visible=False)
ax.set_xlabel("Government debt (% of GDP)"); ax.set_title(f"Government debt, 2019 vs {year}"); ax.legend(loc="lower right")
plt.show()
print(f"Largest increases (pp of GDP): " + ", ".join(f"{name.get(c, c)} {r.change:+.0f}" for c, r in d.iloc[::-1].head(4).iterrows()))
print(f"Largest falls: " + ", ".join(f"{name.get(c, c)} {r.change:+.0f}" for c, r in d.head(3).iterrows()))

# %% [markdown]
# ## 4. Indonesia's outlook
#
# Growth, inflation and the current account since 2000, with the IMF's forecast.

# %%
fig, axes = plt.subplots(1, 3, figsize=(13, 3.8))
for ax, (code, label) in zip(axes, (("NGDP_RPCH", "Real GDP growth (%)"), ("PCPIPCH", "Inflation (%)"),
                                     ("BCA_NGDPD", "Current account (% of GDP)"))):
    s = series(code, "IDN")
    s = s[s.index >= 2000]
    ax.plot(s[s.index < year].index, s[s.index < year].values, color="#2a78d6", lw=2)
    ax.plot(s[s.index >= year - 1].index, s[s.index >= year - 1].values, color="#eb6834", lw=2, ls="--")
    ax.axhline(0, color=INK2, lw=0.8); ax.set_title(label, fontsize=11)
plt.suptitle("Indonesia: history (blue) and IMF forecast (orange)", x=0.01, ha="left", fontweight="bold")
plt.tight_layout(); plt.show()
i = o.loc["IDN"]
print(f"IMF {edition}: Indonesia grows {i['gdp_growth_this_year']:.1f}% in {year} and {i['gdp_growth_next_year']:.1f}% in "
      f"{year + 1}; inflation {i['inflation_this_year']:.1f}%; government debt {i['gov_debt_pct_gdp_this_year']:.1f}% of GDP; "
      f"{i['world_ppp_share_this_year']:.2f}% of world GDP at PPP.")

# %% [markdown]
# ## 5. Forecast revisions
#
# Each new edition (April and October) is added to the dataset, and `forecast_revisions.csv` compares it with the
# edition before. With a single edition there is nothing to compare yet; the cell below fills in automatically.

# %%
if revisions.empty:
    print(f"Only the {edition} edition is held so far; revisions appear after the next WEO edition.")
else:
    r = revisions[(revisions["indicator"] == "NGDP_RPCH") & (revisions["years_ahead"].between(0, 1))]
    last = r[r["edition"] == r["edition"].max()]
    print(f"{last['edition'].iloc[0]} vs {last['previous_edition'].iloc[0]}: median revision to growth "
          f"{last['revision'].median():+.2f} pp across {last['area_code'].nunique()} economies")
    show = last[last["area_code"].isin(asean + g7 + ["WEOWORLD"]) & (last["years_ahead"] == 0)].sort_values("revision")
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.barh(name.reindex(show["area_code"]).fillna(show["area_code"]), show["revision"],
            color=["#e34948" if x < 0 else "#1baf7a" for x in show["revision"]])
    ax.set_xlabel("Revision to this year's growth forecast (pp)"); ax.set_title("How the latest edition changed the forecast")
    plt.show()

# %% [markdown]
# ## Takeaways
#
# - Section 1 sets the IMF's world growth forecast against history: the forecast sits close to the post-2000
#   average, with no recession built in (forecasts rarely include one).
# - ASEAN economies are expected to grow faster than the G7; section 2 prints the medians.
# - Government debt rose in most G20 economies after 2019; section 3 names the largest changes.
# - Section 5 will show how forecasts move once later editions are added.
#
# **Limits**: forecasts are the IMF staff's projections at the time of the edition, not outcomes; group aggregates
# use IMF weights; this is not investment advice.
