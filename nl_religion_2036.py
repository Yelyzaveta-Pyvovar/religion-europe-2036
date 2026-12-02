"""Religion in the Netherlands, 2036: believing / belonging / practice.
Data: NLD_raw_compact.csv (EVS/WVS Trend 1981-2022, Netherlands). Only numpy/pandas/matplotlib needed."""
import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

FILE = "NLD_raw_compact.csv"
OUT = Path("results"); OUT.mkdir(exist_ok=True)
TARGET, N_BOOT = 2036, 300

# ---------- 1. Дані й три виміри ----------
d = pd.read_csv(FILE, low_memory=False)
num = d.select_dtypes("number").columns
d[num] = d[num].mask(d[num] < 0)                       # -1..-5 = пропуски
d["year"], d["b"], d["w"] = d["S020"], d["X002"], d["S017"].fillna(1.0)
d["age"] = d["year"] - d["b"]
d = d[d["age"].between(18, 95)].copy()

def flag(s, cond): return np.where(s.isna(), np.nan, cond.astype(float))
d["believing"] = flag(d["F063"], d["F063"] >= 6)       # Бог важливий (шкала 1-10, >=6)
d["belonging"] = flag(d["F025"], d["F025"] > 0)        # має конфесію
d["practice"]  = flag(d["F028"], d["F028"] <= 3)       # служби щонайменше раз на місяць
DIMS = ["believing", "belonging", "practice"]

bins = [1900, 1940, 1950, 1960, 1970, 1980, 1990, 2010]
labs = ["<1940", "1940s", "1950s", "1960s", "1970s", "1980s", "1990+"]
d["cohort"] = pd.cut(d["b"], bins=bins, labels=labs, right=False)

def wmean(g, c, min_n=30):
    x = g[[c, "w"]].dropna()
    return np.average(x[c], weights=x["w"]) if len(x) >= min_n else np.nan

# ---------- 2. Таблиці ----------
n_tab = d.groupby(["year", "cohort"], observed=True).size().unstack()
n_tab.to_csv(OUT / "n_by_cohort_wave.csv")
tot = pd.DataFrame({c: d.groupby("year").apply(lambda g: wmean(g, c)) for c in DIMS})
tot.round(3).to_csv(OUT / "shares_by_wave.csv"); print("Частки по хвилях:\n", tot.round(3))
fig, ax = plt.subplots(1, 3, figsize=(16, 4.5), sharey=True)
for a, c in zip(ax, DIMS):
    t = d.groupby(["year", "cohort"], observed=True).apply(lambda g: wmean(g, c)).unstack()
    t.round(3).to_csv(OUT / f"{c}_by_cohort_wave.csv")
    t.plot(ax=a, marker="o"); a.set_title(c); a.set_ylim(0, 1); a.set_xticks(sorted(d["year"].unique()))
ax[0].set_ylabel("частка"); plt.tight_layout(); plt.savefig(OUT / "cohort_by_wave.png", dpi=150); plt.close()

# ---------- 3. Зважений логіт (IRLS, без statsmodels) ----------
def X(b, age): return np.column_stack([np.ones(len(b)), (np.asarray(b)-1960)/10, (np.asarray(age)-45)/10])
def logit(Xm, y, w, it=50):
    beta = np.zeros(Xm.shape[1])
    for _ in range(it):
        p = 1/(1+np.exp(-Xm@beta)); W = w*p*(1-p)+1e-9
        step = np.linalg.solve(Xm.T@(Xm*W[:, None]) + 1e-8*np.eye(Xm.shape[1]), Xm.T@(w*(y-p)))
        beta += step
        if np.abs(step).max() < 1e-8: break
    return beta
def pred(beta, ref, year, cap=None):
    b = year - ref["age"].values
    if cap is not None: b = np.minimum(b, cap)
    return np.average(1/(1+np.exp(-X(b, ref["age"].values)@beta)), weights=ref["w"].values)

def forecast(train, c, year, n_boot=N_BOOT, seed=1):
    t = train[["year", "b", "age", "w", c]].dropna()
    ref = t[t["year"] == t["year"].max()]; cap = t["b"].max()
    fit = lambda s: logit(X(s["b"], s["age"]), s[c].values, s["w"].values)
    base = fit(t); pt = {"trend": pred(base, ref, year), "frozen": pred(base, ref, year, cap)}
    rng, dr = np.random.default_rng(seed), {"trend": [], "frozen": []}
    for _ in range(n_boot):
        s = t.groupby("year", group_keys=False).apply(lambda g: g.sample(len(g), replace=True, random_state=int(rng.integers(1e9))))
        bt = fit(s)
        dr["trend"].append(pred(bt, ref, year)); dr["frozen"].append(pred(bt, ref, year, cap))
    return [{"dimension": c, "scenario": k, "point": pt[k], "lo": np.percentile(dr[k], 2.5), "hi": np.percentile(dr[k], 97.5)} for k in dr]

# ---------- 4. Прогноз 2036 ----------
fc = pd.DataFrame([r for c in DIMS for r in forecast(d, c, TARGET)])
fc.round(3).to_csv(OUT / "forecast_2036.csv", index=False)
sm = fc.groupby("dimension").agg(low=("lo", "min"), high=("hi", "max"), pmin=("point", "min"), pmax=("point", "max"))
sm.round(3).to_csv(OUT / "forecast_2036_summary.csv"); print(f"\nПрогноз {TARGET}:\n", fc.round(3).to_string(index=False)); print(sm.round(3))

# ---------- 5. Back-cast: навчання на 2006+2012, прогноз 2022 ----------
rows = []
for c in DIMS:
    L = int(d["year"].max()); tr = d[d["year"] < L]
    actual = wmean(d[d["year"] == L], c); naive = wmean(tr[tr["year"] == tr["year"].max()], c)
    for r in forecast(tr, c, L):
        r.update(year=L, actual=actual, naive_2012=naive, error_pp=(r["point"]-actual)*100,
                 naive_error_pp=(naive-actual)*100, actual_in_range=bool(r["lo"] <= actual <= r["hi"])); rows.append(r)
bc = pd.DataFrame(rows); bc.round(3).to_csv(OUT / "backcast.csv", index=False)
print("\nBack-cast (2006+2012 -> 2022):\n", bc.round(3).to_string(index=False))

# ---------- 6. Графік ----------
fig, ax = plt.subplots(1, 3, figsize=(15, 4.5), sharey=True)
for a, c in zip(ax, DIMS):
    a.plot(tot.index, tot[c], marker="o", label="спостереження")
    a.vlines(TARGET, sm.loc[c, "low"], sm.loc[c, "high"], color="tab:red", lw=7, alpha=.5, label="діапазон 2036")
    a.scatter([TARGET]*2, [sm.loc[c, "pmin"], sm.loc[c, "pmax"]], color="tab:red", zorder=3)
    a.set_title(c); a.set_ylim(0, 1)
ax[0].legend(); plt.tight_layout(); plt.savefig(OUT / "forecast_2036.png", dpi=150)

# ---------- 7. Чутливість: належність без 2006 (розрив у вимірюванні між 2006 і 2012) ----------
s = pd.DataFrame(forecast(d[d["year"] >= 2012], "belonging", TARGET)); s.round(3).to_csv(OUT / "forecast_2036_belonging_no2006.csv", index=False)
print("\nНалежність 2036 без хвилі 2006:\n", s.round(3).to_string(index=False))
