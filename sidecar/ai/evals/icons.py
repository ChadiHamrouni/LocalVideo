"""Icon matching eval (no chat model): for each labelled thing (cases/icons.json), the best film icon and its
similarity; then the match threshold swept: a wrong icon costs twice a missing one.
    uv run python app.py eval-icons            (add --model to also run the chat model's confirm step)"""

from __future__ import annotations

import json
from pathlib import Path

from ..context import icons

CASES = Path(__file__).resolve().parent / "cases" / "icons.json"


def run() -> dict:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    pool = icons.film_set()
    unknown = sorted({n for c in cases for n in c["ok"] if n not in pool})
    rows = []
    for c in cases:
        top = icons.ranked(c["thing"], 8, pool)
        first, sim = top[0] if top else ("", 0.0)
        rank = next((i + 1 for i, (n, _) in enumerate(top) if n in c["ok"]), None)
        rows.append({"thing": c["thing"], "concrete": bool(c["ok"]), "top": first, "sim": round(sim, 3), "right": first in c["ok"], "rank": rank, "top3": [n for n, _ in top[:3]]})
    concrete = [r for r in rows if r["concrete"]]
    print(f"{len(concrete)} things, {len(rows) - len(concrete)} moods; {sum(r['right'] for r in concrete)}/{len(concrete)} right at 1, "
          f"{sum(1 for r in concrete if r['rank'])}/{len(concrete)} with a right icon in the top 8")
    for r in rows:
        mark = "ok " if r["right"] else ("-- " if not r["concrete"] else ("~8 " if r["rank"] else "XX "))
        print(f"  {mark}{r['thing'][:30]:30} {r['sim']:.3f} {r['top3']}")
    print("\nthreshold  shown-right  shown-wrong  refused  score(right - 2*wrong)")
    best = (None, -1e9)
    for t in [x / 100 for x in range(50, 80, 2)]:
        right = sum(1 for r in rows if r["sim"] >= t and r["right"])
        wrong = sum(1 for r in rows if r["sim"] >= t and not r["right"])
        refused = sum(1 for r in rows if r["sim"] < t)
        score = right - 2 * wrong
        best = max(best, (t, score), key=lambda x: x[1])
        print(f"  {t:.2f}      {right:3}          {wrong:3}         {refused:3}      {score}{'  <- MATCH_MIN' if abs(t - icons.MATCH_MIN) < 1e-9 else ''}")
    print(f"best threshold {best[0]:.2f}" + (f"; unknown icon names in cases: {unknown}" if unknown else ""))
    return {"rows": rows, "best": best[0]}


def run_model() -> None:
    """The films' full step: per request, the model confirms one of each thing's 8 best icons or says none
    (agents/film/icon_shots.confirm_icons); then the similarity bar for confirmed icons is swept."""
    import sys

    from ..agents.film.icon_shots import confirm_icons

    d = json.loads(CASES.read_text(encoding="utf-8"))
    rows = []
    for g, request in d["requests"].items():
        group = [c for c in d["cases"] if c.get("group") == g]
        for i in range(0, len(group), 8):
            chunk = group[i : i + 8]
            got = confirm_icons([c["thing"] for c in chunk], request)
            for c in chunk:
                icon, sim, rank = got[c["thing"]]
                rows.append({"thing": c["thing"], "concrete": bool(c["ok"]), "icon": icon, "sim": sim, "rank": rank, "right": bool(icon) and icon in c["ok"]})
    concrete = [r for r in rows if r["concrete"]]
    print(f"model: {sum(r['right'] for r in concrete)}/{len(concrete)} things right, "
          f"{sum(1 for r in concrete if r['icon'] and not r['right'])} wrong; moods given an icon: "
          f"{sum(1 for r in rows if not r['concrete'] and r['icon'])}/{len(rows) - len(concrete)}")
    for r in rows:
        mark = "ok " if r["right"] else "XX "
        shown = "shown" if r["icon"] and icons.agreed(r["sim"], r["rank"]) else "     "
        print(f"  {mark}{shown} {r['thing'][:28]:28} {r['sim']:.3f} #{r['rank']} {r['icon']}{'' if r['concrete'] else '   (a mood)'}")
    print("\ngate: model's pick in code's top r, similarity >= t     shown-right  shown-wrong  score(right - 2*wrong)")
    for r_max in (1, 2, 3, 4, 8):
        for t in (0.0, 0.5, 0.55, 0.6, 0.64):
            ok = [r for r in rows if r["icon"] and r["rank"] <= r_max and r["sim"] >= t]
            right, wrong = sum(r["right"] for r in ok), sum(not r["right"] for r in ok)
            now = r_max == icons.AGREE_RANK and abs(t - icons.AGREE_MIN) < 1e-9
            print(f"  top {r_max}, >= {t:.2f}                                    {right:3}          {wrong:3}        {right - 2 * wrong}{'  <- in use' if now else ''}")
    sys.stdout.flush()



def main(args: list[str]) -> None:
    run_model() if "--model" in args else run()
