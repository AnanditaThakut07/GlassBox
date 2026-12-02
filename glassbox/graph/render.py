"""Interactive HTML rendering of an evidence graph (pyvis / vis-network)."""

from __future__ import annotations

from pathlib import Path

import networkx as nx
from pyvis.network import Network

COLORS = {
    "Source": "#64748B", "Fact": "#38BDF8", "Field": "#2563EB", "Feature": "#A855F7", "Model": "#C8A870",
    "Conflict": "#F59E0B", "MissingGap": "#94A3B8", "PolicyRule": "#22C55E", "Decision": "#F8FAFC",
    "Outcome": "#EF4444",
}
LEVEL = {"Source": 0, "Fact": 1, "Conflict": 2, "MissingGap": 2, "Field": 3, "Feature": 4,
         "PolicyRule": 4, "Model": 5, "Decision": 6, "Outcome": 7}
EDGE_COLORS = {"CONTRADICTS": "#F59E0B", "BLAMED_FOR": "#EF4444", "PENALISES": "#F97316",
               "CONSTRAINS": "#22C55E", "SCORES": "#A855F7"}


def render_html(g: nx.DiGraph, path: Path | None = None, height: str = "720px") -> str:
    net = Network(height=height, width="100%", directed=True, bgcolor="#070B14", font_color="#E2E8F0",
                  cdn_resources="remote")
    for n, d in g.nodes(data=True):
        t = d.get("type", "")
        color = COLORS.get(t, "#94A3B8")
        if t == "PolicyRule" and d.get("effect") not in (None, "NONE"):
            color = "#EF4444" if d.get("result") == "FAIL" else "#F59E0B"
        if t == "Fact" and d.get("role") == "REJECTED":
            color = "#F87171"
        border = "#EF4444" if d.get("blamed") else color
        title = "\n".join(f"{k}: {v}" for k, v in d.items() if k not in ("label",) and v is not None)
        net.add_node(n, label=d.get("label", n), title=title, level=LEVEL.get(t, 3),
                     color={"background": color, "border": border},
                     borderWidth=5 if d.get("blamed") else 1,
                     shape="box" if t in ("Decision", "Model", "Outcome") else "dot",
                     size=12 + 30 * min(abs(float(d.get("weight") or d.get("contribution") or 0)), 1))
    for a, b, d in g.edges(data=True):
        t = d.get("type", "")
        net.add_edge(a, b, title=t, color=EDGE_COLORS.get(t, "#334155"),
                     dashes=t in ("CONTRADICTS", "MISSING_FOR"), width=3 if t == "BLAMED_FOR" else 1)
    net.set_options("""{"layout":{"hierarchical":{"enabled":true,"direction":"LR","sortMethod":"directed",
      "levelSeparation":210,"nodeSpacing":70}},"physics":{"enabled":false},
      "interaction":{"hover":true,"navigationButtons":true}}""")
    html = net.generate_html(notebook=False)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html)
    return html
