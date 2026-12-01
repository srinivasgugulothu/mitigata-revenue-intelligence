"""Matplotlib charts -> PNG (deck/PDF) and SVG (dashboard). Offline, deterministic."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from core.analytics.common import cr  # noqa: E402

INK, MUTED, GRID = "#1f2937", "#6b7280", "#e5e7eb"
C1, C2, C3, C4, NEG = "#2563eb", "#0d9488", "#d97706", "#7c3aed", "#dc2626"
plt.rcParams.update({"font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK, "xtick.color": MUTED,
                     "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
                     "svg.fonttype": "none", "svg.hashsalt": "revintel"})


def _save(fig, out, name):
    fig.tight_layout()
    fig.savefig(out / f"{name}.png", dpi=160)
    fig.savefig(out / f"{name}.svg", metadata={"Date": None})
    plt.close(fig)


def bridge(R, out):
    lines = R["reconciliation"]["bridge"]
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    run = 0
    labels = []
    for i, l in enumerate(lines):
        v = cr(l["paise"])
        if l["kind"] in ("start", "end"):
            ax.barh(i, v, color=C1)
            run = v if l["kind"] == "start" else run
        else:
            left = run if v >= 0 else run + v
            ax.barh(i, abs(v), left=left, color=C2 if v >= 0 else NEG)
            run += v
        ax.text(max(run, v) + 2 if l["kind"] != "adj" else max(left + abs(v), 0) + 2, i, f"{v:+.1f}" if l["kind"] == "adj" else f"{v:.1f}",
                va="center", fontsize=7, color=INK)
        labels.append(l["label"].replace("Less: ", "− ").replace("Add: ", "+ ")[:52] + f" (n={l['count']})")
    ax.set_yticks(range(len(lines)), labels, fontsize=7)
    ax.invert_yaxis()
    ax.set_xlabel("₹ Cr")
    ax.grid(axis="x", color=GRID)
    _save(fig, out, "bridge")


def pods(R, out):
    pods_ = {p: v for p, v in R["kpis"]["pods"].items() if v["bookings_paise"] or v["pipeline_open_paise"]}
    names = list(pods_)
    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    x = range(len(names))
    ax.bar([i - 0.2 for i in x], [cr(pods_[p]["bookings_paise"]) for p in names], 0.4, color=C1, label="Bookings YTD")
    ax.bar([i + 0.2 for i in x], [cr(pods_[p]["pipeline_weighted_paise"]) for p in names], 0.4, color=C2,
           label="Weighted open pipeline")
    for i, p in enumerate(names):
        wr = pods_[p]["win_rate_count"]["value"]
        ax.text(i, max(cr(pods_[p]["bookings_paise"]), cr(pods_[p]["pipeline_weighted_paise"])) + 1,
                f"win {wr:.0%}" if wr is not None else "win n/a", ha="center", fontsize=7, color=MUTED)
    ax.set_xticks(list(x), names)
    ax.set_ylabel("₹ Cr")
    ax.legend(frameon=False, fontsize=7)
    ax.grid(axis="y", color=GRID)
    _save(fig, out, "pods")


def scenarios(R, out):
    fc = R["forecast"]
    names = list(fc["scenarios"])
    comps = [("ytd", "YTD actual", C1), ("c_pending_booking", "Pending booking", "#93c5fd"),
             ("a_open_pipeline", "Open pipeline", C2), ("b_new_pipeline", "New pipeline", C3),
             ("d_automation", "Automation", C4)]
    fig, ax = plt.subplots(figsize=(7.2, 3.8))
    for i, n in enumerate(names):
        s = fc["scenarios"][n]
        bottom = 0
        for key, lab, col in comps:
            v = cr(fc["ytd_actual_paise"]) if key == "ytd" else cr(s["by_component"].get(key, 0))
            if v:
                ax.bar(i, v, bottom=bottom, color=col, label=lab if i == 0 or key == "d_automation" else None)
                bottom += v
        ax.text(i, bottom + 4, f"₹{bottom:.0f} Cr", ha="center", fontsize=8, color=INK)
    t = R["rules"]["target"]["amount_cr"]
    ax.axhline(t, color=NEG, ls="--", lw=1)
    ax.text(len(names) - 0.5, t + 4, f"Target ₹{t} Cr", color=NEG, fontsize=8, ha="right")
    ax.set_xticks(range(len(names)), [n.title() for n in names])
    ax.set_ylabel("₹ Cr (FY27)")
    h, l = ax.get_legend_handles_labels()
    seen = {}
    for hh, ll in zip(h, l):
        seen.setdefault(ll, hh)
    ax.legend(seen.values(), seen.keys(), frameon=False, fontsize=7, loc="lower right")
    ax.grid(axis="y", color=GRID)
    _save(fig, out, "scenarios")


def monthly(R, out):
    s = R["forecast"]["scenarios"]["base"]
    months = R["forecast"]["months"]
    pods_ = sorted({r["pod"] for r in s["by_month_pod"]})
    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    bottom = [0.0] * len(months)
    for j, p in enumerate(pods_):
        vals = [cr(sum(r["paise"] for r in s["by_month_pod"] if r["pod"] == p and r["month"] == m)) or 0 for m in months]
        ax.bar(range(len(months)), vals, bottom=bottom, color=[C1, C2, C3, C4, MUTED][j % 5], label=p)
        bottom = [a + b for a, b in zip(bottom, vals)]
    for i, b in enumerate(bottom):
        ax.text(i, b + 0.5, f"{b:.1f}", ha="center", fontsize=8)
    ax.set_xticks(range(len(months)), [m[:7] for m in months])
    ax.set_ylabel("₹ Cr (base)")
    ax.legend(frameon=False, fontsize=7, ncol=4)
    ax.grid(axis="y", color=GRID)
    _save(fig, out, "monthly")


def capacity(R, out):
    s = R["forecast"]["scenarios"]["base"]
    capd = s["capacity_by_pod"]
    proj = {}
    for r in s["by_month_pod"]:
        proj[r["pod"]] = proj.get(r["pod"], 0) + r["paise"]
    names = sorted(set(capd) | set(proj))
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    x = range(len(names))
    ax.bar([i - 0.2 for i in x], [cr(capd.get(p, 0)) for p in names], 0.4, color=MUTED, label="Commit capacity Nov–Mar")
    ax.bar([i + 0.2 for i in x], [cr(proj.get(p, 0) + s["capacity_reduction_by_pod"].get(p, 0)) for p in names], 0.4,
           color=C3, label="Projected demand (uncapped)")
    ax.set_xticks(list(x), names)
    ax.set_ylabel("₹ Cr")
    ax.legend(frameon=False, fontsize=7)
    ax.grid(axis="y", color=GRID)
    _save(fig, out, "capacity")


def backtest(R, out):
    b = R["backtests"]
    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    motions = [m for m in b if b[m].get("available")]
    width = 0.25
    for j, m in enumerate(motions):
        ks = [x["k"] for x in b[m]["at_k"]]
        ax.bar([i + (j - 1) * width for i in range(len(ks))], [x["precision"] for x in b[m]["at_k"]], width,
               color=[C1, C2, C4][j % 3], label=f"{m} (base rate {b[m]['base_rate']:.0%})")
    ax.set_xticks(range(3), ["top 10", "top 20", "top 50"])
    ax.set_ylabel("precision (hit rate)")
    ax.legend(frameon=False, fontsize=7)
    ax.grid(axis="y", color=GRID)
    _save(fig, out, "backtest")


def build_all(R, out):
    out.mkdir(parents=True, exist_ok=True)
    for f in (bridge, pods, scenarios, monthly, capacity, backtest):
        f(R, out)
