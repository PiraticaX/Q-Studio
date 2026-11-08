"""Server-side scientific rendering for exports (SVG / PNG / PDF).

All colours come from packages/design-system/tokens.json via the central
visualisation theme — no Matplotlib default colours or colour maps are used.
"""
from __future__ import annotations

import io
import json
import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, FancyBboxPatch  # noqa: E402

from ..config import REPO_ROOT  # noqa: E402

_TOKENS = json.loads((REPO_ROOT / "packages" / "design-system" / "tokens.json").read_text())
THEME_VERSION = _TOKENS["version"]


def viz_theme(mode: str = "light") -> dict[str, Any]:
    v = _TOKENS["viz"][mode]
    ui = _TOKENS["themes"][mode]
    return {**v, "panel": ui["panel"], "border": ui["border"], "accent": ui["accent"]}


def _rc(th: dict) -> dict:
    return {"font.family": ["Inter", "DejaVu Sans"], "font.size": 9, "axes.facecolor": th["background"],
            "figure.facecolor": th["background"], "axes.edgecolor": th["axis"], "axes.labelcolor": th["text"],
            "xtick.color": th["text"], "ytick.color": th["text"], "text.color": th["textStrong"],
            "axes.grid": True, "grid.color": th["grid"], "grid.linewidth": 0.6, "axes.prop_cycle":
            matplotlib.cycler(color=th["series"]), "savefig.facecolor": th["background"], "image.cmap": "gray"}


def _save(fig, fmt: str, dpi: int = 200) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format=fmt, dpi=dpi, bbox_inches="tight", metadata={"Creator": "Q-Studio by QIRIS"}
                if fmt in ("pdf", "svg") else None)
    plt.close(fig)
    return buf.getvalue()


def circuit_figure(qsir: dict, mode: str = "light", title: str | None = None):
    from qstudio_quantum.qsir import Circuit, layers
    th = viz_theme(mode)
    c = Circuit.from_dict(qsir)
    lay = layers(c)
    ops = {o.id: o for o in c.operations}
    n, m = c.num_qubits, c.num_clbits
    cols = max(len(lay), 1)
    w = 1.1 + cols * 0.75
    h = 0.6 + (n + (1 if m else 0)) * 0.55
    with plt.rc_context(_rc(th)):
        fig, ax = plt.subplots(figsize=(max(w, 3), max(h, 1.6)))
        ax.set_axis_off()
        ax.set_xlim(-0.9, cols * 0.75 + 0.3)
        rows = n + (1 if m else 0)
        ax.set_ylim(rows - 0.3, -0.7 if title else -0.4)
        for q in range(n):
            ax.plot([-0.2, cols * 0.75 + 0.2], [q, q], color=th["axis"], lw=1.1, zorder=1)
            ax.text(-0.35, q, f"q{q}", ha="right", va="center", fontsize=9, color=th["text"], family="monospace")
        if m:
            y = n
            ax.plot([-0.2, cols * 0.75 + 0.2], [y - 0.04, y - 0.04], color=th["axis"], lw=0.8)
            ax.plot([-0.2, cols * 0.75 + 0.2], [y + 0.04, y + 0.04], color=th["axis"], lw=0.8)
            ax.text(-0.35, y, f"c[{m}]", ha="right", va="center", fontsize=9, color=th["text"], family="monospace")
        box = dict(fc=th["panel"], ec=th["textStrong"], lw=1.0)
        for col, ids in enumerate(lay):
            x = col * 0.75 + 0.3
            for oid in ids:
                o = ops[oid]
                g = o.gate
                if g == "barrier":
                    lo, hi = min(o.qubits), max(o.qubits)
                    ax.plot([x, x], [lo - 0.35, hi + 0.35], color=th["series"][2], lw=1, ls=(0, (3, 3)))
                    continue
                if g == "measure":
                    q = o.qubits[0]
                    ax.add_patch(FancyBboxPatch((x - 0.22, q - 0.22), 0.44, 0.44, boxstyle="round,pad=0,rounding_size=0.05", **box, zorder=3))
                    ax.add_patch(matplotlib.patches.Arc((x, q + 0.08), 0.28, 0.24, theta1=0, theta2=180, color=th["textStrong"], lw=0.9, zorder=4))
                    ax.plot([x, x + 0.11], [q + 0.08, q - 0.1], color=th["textStrong"], lw=0.9, zorder=4)
                    ax.plot([x - 0.02, x - 0.02], [q + 0.22, n], color=th["series"][1], lw=0.8, zorder=2)
                    ax.plot([x + 0.02, x + 0.02], [q + 0.22, n], color=th["series"][1], lw=0.8, zorder=2)
                    ax.text(x + 0.06, n + 0.28, str(o.clbits[0]), fontsize=6.5, color=th["text"], ha="left")
                    continue
                from qstudio_quantum.gates import GATES
                spec = GATES[g]
                nc = spec.num_controls
                qs = o.qubits
                if len(qs) > 1:
                    ax.plot([x, x], [min(qs), max(qs)], color=th["textStrong"], lw=1.1, zorder=2)
                for cq in qs[:nc]:
                    ax.add_patch(Circle((x, cq), 0.07, color=th["textStrong"], zorder=4))
                targets = qs[nc:]
                if g in ("cx", "ccx"):
                    t_ = targets[0]
                    ax.add_patch(Circle((x, t_), 0.17, fc=th["panel"], ec=th["textStrong"], lw=1.1, zorder=4))
                    ax.plot([x - 0.17, x + 0.17], [t_, t_], color=th["textStrong"], lw=1.1, zorder=5)
                    ax.plot([x, x], [t_ - 0.17, t_ + 0.17], color=th["textStrong"], lw=1.1, zorder=5)
                elif g == "cz":
                    ax.add_patch(Circle((x, targets[0]), 0.07, color=th["textStrong"], zorder=4))
                elif g in ("swap", "cswap"):
                    for t_ in targets:
                        ax.plot([x - 0.12, x + 0.12], [t_ - 0.12, t_ + 0.12], color=th["textStrong"], lw=1.2, zorder=5)
                        ax.plot([x - 0.12, x + 0.12], [t_ + 0.12, t_ - 0.12], color=th["textStrong"], lw=1.2, zorder=5)
                else:
                    lo, hi = min(targets), max(targets)
                    label = spec.label if nc == 0 else GATES[g].label.lstrip("C") or spec.label
                    if g in ("cy", "ch", "crx", "cry", "crz", "cp"):
                        label = {"cy": "Y", "ch": "H", "crx": "RX", "cry": "RY", "crz": "RZ", "cp": "P"}[g]
                    ax.add_patch(FancyBboxPatch((x - 0.27, lo - 0.25), 0.54, hi - lo + 0.5,
                                                boxstyle="round,pad=0,rounding_size=0.06", **box, zorder=3))
                    ax.text(x, (lo + hi) / 2 - (0.06 if o.params else 0), label, ha="center", va="center", fontsize=8.5,
                            color=th["textStrong"], weight="semibold", zorder=6)
                    if o.params:
                        ptxt = ",".join(_fmt(p) for p in o.params)
                        ax.text(x, (lo + hi) / 2 + 0.14, ptxt[:14], ha="center", va="center", fontsize=5.5,
                                color=th["text"], zorder=6, family="monospace")
                if o.condition is not None:
                    ax.text(x, max(qs) + 0.38, f"c{o.condition.clbits}={o.condition.value}", ha="center", fontsize=6,
                            color=th["highlight"], zorder=6)
        if title:
            ax.text(-0.85, -0.55, title, fontsize=11, weight="semibold", color=th["textStrong"])
    return fig


def _fmt(p: Any) -> str:
    if isinstance(p, (int, float)):
        for k, s in ((1, "π"), (0.5, "π/2"), (0.25, "π/4"), (-1, "-π"), (-0.5, "-π/2"), (-0.25, "-π/4")):
            if abs(p - k * math.pi) < 1e-9:
                return s
        return f"{p:.3g}"
    return str(p)


def circuit_image(qsir: dict, fmt: str = "svg", mode: str = "light", title: str | None = None) -> bytes:
    return _save(circuit_figure(qsir, mode, title), fmt)


def histogram_figure(counts: dict[str, int], mode: str = "light", title: str = "Measurement counts", top: int = 32):
    th = viz_theme(mode)
    items = sorted(counts.items(), key=lambda kv: kv[0])
    if len(items) > top:
        items = sorted(counts.items(), key=lambda kv: -kv[1])[:top]
        items.sort()
    total = sum(counts.values()) or 1
    with plt.rc_context(_rc(th)):
        fig, ax = plt.subplots(figsize=(max(4, 0.42 * len(items) + 1.5), 3.0))
        xs = range(len(items))
        vals = [v / total for _, v in items]
        mx = max(vals) if vals else 0
        colors = [th["highlight"] if v == mx else th["series"][0] for v in vals]
        ax.bar(xs, vals, color=colors, width=0.65, edgecolor=th["axis"], linewidth=0.5)
        ax.set_xticks(list(xs))
        ax.set_xticklabels([k for k, _ in items], rotation=60 if len(items) > 8 else 0, fontsize=7, family="monospace")
        ax.set_ylabel("Probability (counts / shots)")
        ax.set_title(f"{title} · {total} shots", fontsize=10, loc="left", color=th["textStrong"])
        for x, v, (_, cnt) in zip(xs, vals, items):
            ax.text(x, v, str(cnt), ha="center", va="bottom", fontsize=6.5, color=th["text"])
        ax.spines[["top", "right"]].set_visible(False)
    return fig


def report_pdf(job: dict, result: dict, project: dict, experiment: dict | None, logs: list[dict]) -> bytes:
    """Multi-page scientific report for a job (light theme for print)."""
    from matplotlib.backends.backend_pdf import PdfPages
    th = viz_theme("light")
    buf = io.BytesIO()
    logo = REPO_ROOT / "brand" / "qiris-mark.png"
    with PdfPages(buf, metadata={"Title": f"Q-Studio report {job['id']}", "Creator": "Q-Studio by QIRIS"}) as pdf:
        with plt.rc_context(_rc(th)):
            fig = plt.figure(figsize=(8.27, 11.69))
            if logo.exists():
                img = plt.imread(str(logo))
                ax_logo = fig.add_axes([0.07, 0.905, 0.07, 0.05])
                ax_logo.imshow(img)
                ax_logo.set_axis_off()
            fig.text(0.16, 0.935, "Q-Studio by QIRIS — Execution report", fontsize=15, weight="semibold", color=th["textStrong"])
            fig.text(0.16, 0.915, "Aion-IA Quantum Research Company · QIRIS Quantum Sensing and Communication Division",
                     fontsize=7.5, color=th["text"])
            r = result.get("result") or {}
            lines = [
                ("Project", project["name"]), ("Experiment", (experiment or {}).get("name", "—")),
                ("Job ID", str(job["id"])), ("Status", job["status"]), ("Backend", f"{job['provider_id']} / {job['backend']}"),
                ("Method", r.get("method", "—")), ("Shots", str(r.get("shots", job.get("shots")))), ("Seed", str(r.get("seed", "—"))),
                ("Qubits / clbits", f"{r.get('num_qubits', '—')} / {r.get('num_clbits', '—')}"),
                ("Circuit hash", result.get("circuit_hash") or "—"), ("Source hash", result.get("source_hash") or "—"),
                ("Runtime", f"{job.get('runtime_ms') or 0:.1f} ms"), ("Submitted", str(job["created_at"])[:19] + " UTC"),
                ("Noise model", json.dumps(r.get("noise")) if r.get("noise") else "none (ideal)"),
                ("Engine", f"{r.get('engine', '—')} {r.get('engine_version', '')}"),
            ]
            y = 0.87
            for k, v in lines:
                fig.text(0.08, y, k, fontsize=8.5, color=th["text"])
                fig.text(0.32, y, str(v)[:90], fontsize=8.5, color=th["textStrong"], family="monospace")
                y -= 0.022
            m = r.get("metrics") or {}
            fig.text(0.08, y - 0.01, "Circuit metrics", fontsize=11, weight="semibold")
            y -= 0.035
            for k in ("depth", "size", "two_qubit_gates", "t_count", "measurements"):
                fig.text(0.08, y, k.replace("_", " "), fontsize=8.5, color=th["text"])
                fig.text(0.32, y, str(m.get(k, "—")), fontsize=8.5, family="monospace")
                y -= 0.02
            fig.text(0.08, 0.06, "Measurement counts are sampled statistics. Statevector, density-matrix and Bloch data are "
                                 "simulator-only and are never inferred from hardware counts.", fontsize=7, color=th["text"])
            fig.text(0.08, 0.045, f"Theme tokens v{THEME_VERSION}. Generated by Q-Studio.", fontsize=7, color=th["text"])
            pdf.savefig(fig)
            plt.close(fig)
        if result.get("circuit"):
            fig = circuit_figure(result["circuit"], "light", "Circuit")
            pdf.savefig(fig, bbox_inches="tight")
            plt.close(fig)
        if r.get("counts"):
            fig = histogram_figure(r["counts"], "light")
            pdf.savefig(fig, bbox_inches="tight")
            plt.close(fig)
        if r.get("qubit_states"):
            with plt.rc_context(_rc(th)):
                fig, ax = plt.subplots(figsize=(7, 0.5 + 0.3 * len(r["qubit_states"])))
                ax.set_axis_off()
                rows = [[f"q{s['qubit']}", *(f"{v:+.4f}" for v in s["bloch"]), f"{s['purity']:.4f}"] for s in r["qubit_states"]]
                tbl = ax.table(cellText=rows, colLabels=["qubit", "⟨X⟩", "⟨Y⟩", "⟨Z⟩", "purity"], loc="center")
                tbl.auto_set_font_size(False)
                tbl.set_fontsize(8)
                for cell in tbl.get_celld().values():
                    cell.set_edgecolor(th["axis"])
                ax.set_title("Reduced single-qubit states (simulator only)", loc="left", fontsize=10)
                pdf.savefig(fig, bbox_inches="tight")
                plt.close(fig)
        if logs:
            with plt.rc_context(_rc(th)):
                fig = plt.figure(figsize=(8.27, 11.69))
                fig.text(0.06, 0.96, "Execution log (secrets redacted)", fontsize=11, weight="semibold")
                yy = 0.94
                for ln in logs[:90]:
                    fig.text(0.06, yy, f"[{ln['stream']}] {ln['line'][:120]}", fontsize=6.5, family="monospace")
                    yy -= 0.0098
                pdf.savefig(fig)
                plt.close(fig)
    return buf.getvalue()


_ = Path
