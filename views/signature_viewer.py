"""Signature Viewer page: draw, navigate and compare the generated data models."""
import html
import re
import shutil

import pandas as pd

import streamlit as st

from pathlib import Path

from lib.constants import INPUT_DIR, OUTPUT_DIR, PROFILES_DIR
from lib.costs import COSTS_FILE, costs_at, from_frame, load_costs, model_key
from lib.data_loading import get_active_dms_dir, load_live_data
from lib.parse_costs import build_costs_dataframe
from lib.signatures import Nested, build_context, describe, load_models
from lib.stats import (MONGO_LIMIT, concept_copies, counts_at, largest_document, load_stats, model_stats,
                       nesting, with_overrides)

# one light colour per concept, given in schema order, so any input schema works
PALETTE = ["#D6E4FF", "#CDEFE3", "#FFE3B8", "#F6D5E5", "#E6DDF7", "#FFF3B0", "#D5F0F4", "#EADBC8"]
HEADER = "#1F2A44"
SAME_KEY = "#2F7D6D"
ENTITY_COLORS: dict = {}
PRIMARY_KEYS: dict = {}


def esc(s: str) -> str:
    return html.escape(s, quote=True)


class Drawing:
    """Builds the Graphviz source and remembers where each concept instance is drawn."""

    def __init__(self, model):
        self.model = model
        self.instances = []   # (node, port, entity, attributes, path of enclosing ports)
        self.n = 0

    def port(self):
        self.n += 1
        return f"p{self.n}"

    def fields_table(self, fields, entity, node, port, ancestors):
        color = ENTITY_COLORS.get(entity, "#EEEEEE")
        attrs = [f for f in fields if isinstance(f, str)]
        self.instances.append((node, port, entity, set(attrs), ancestors))
        rows = []
        for f in fields:
            if not isinstance(f, Nested):
                rows.append(f'<TR><TD ALIGN="LEFT" BGCOLOR="{color}">{esc(f)}</TD></TR>')
                continue
            inner = ENTITY_COLORS.get(f.entity, "#EEEEEE")
            p = self.port()
            if f.multiplicity == "list":
                title = f"[ {esc(f.entity)} ]"
                frame = f'<TABLE BORDER="3" CELLBORDER="0" CELLSPACING="0" COLOR="#444444" STYLE="rounded">'
            else:
                title = f"{{ {esc(f.entity)} }}"
                frame = f'<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" COLOR="#444444">'
            rows.append(
                f'<TR><TD PORT="{p}" BGCOLOR="{inner}" CELLPADDING="4">{frame}'
                f'<TR><TD BGCOLOR="{inner}"><B>{title}</B></TD></TR>'
                f'{self.fields_table(f.fields, f.entity, node, p, ancestors + [port])}</TABLE></TD></TR>'
            )
        return "".join(rows)

    def dot(self):
        out = [
            "digraph G {",
            'graph [rankdir=LR, bgcolor="white", pad=0.3, nodesep=0.6, ranksep=1.0];',
            'node [shape=plaintext, fontname="Helvetica", fontsize=11];',
            'edge [fontname="Helvetica", fontsize=10, color="#555555", fontcolor="#333333"];',
        ]
        for c in self.model.collections:
            cols = []
            for i, part in enumerate(c.parts):
                p = self.port()
                head = f'<TR><TD BGCOLOR="#E9ECF2"><FONT POINT-SIZE="9">part {i + 1}</FONT></TD></TR>' if len(c.parts) > 1 else ""
                cols.append(
                    f'<TD PORT="{p}" VALIGN="TOP"><TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="5">'
                    f"{head}{self.fields_table(part, c.name, c.name, p, [])}</TABLE></TD>"
                )
            note = f' <FONT POINT-SIZE="9">split in {len(c.parts)}</FONT>' if len(c.parts) > 1 else ""
            out.append(
                f'"{c.name}" [label=<<TABLE BORDER="2" CELLBORDER="0" CELLSPACING="6" COLOR="{HEADER}">'
                f'<TR><TD COLSPAN="{len(c.parts)}" BGCOLOR="{HEADER}"><FONT COLOR="white"><B>{esc(c.name)}</B>{note}</FONT></TD></TR>'
                f'<TR>{"".join(cols)}</TR></TABLE>>];'
            )
        out += self.links()
        out += self.copy_links()
        out.append("}")
        return "\n".join(out)

    def links(self):
        edges, seen = [], set()
        for r in self.model.references:
            left = [i for i in self.instances if r.left in i[3]]
            right = [i for i in self.instances if r.right in i[3]]
            for a in left:
                for b in right:
                    if a[0] == b[0] and (a[1] in b[4] or b[1] in a[4] or a[1] == b[1]):
                        continue  # same instance, or one nested in the other
                    # one edge per pair of concept instances, even if the concept is split
                    pair = (a[0], a[2], tuple(a[4]), b[0], b[2], tuple(b[4]))
                    if pair in seen:
                        continue
                    seen.add(pair)
                    edges.append(
                        f'"{a[0]}":{a[1]} -> "{b[0]}":{b[1]} '
                        f'[label="{esc(r.name)}\\n{esc(r.left)} → {esc(r.right)}"];'
                    )
        return edges


    def copy_links(self):
        """Dashed link between copies of the same concept, through its primary key.

        A merge can leave a concept in two places (e.g. Customer top-level and
        nested in Warehouse): the copies share the key, so the link stays visible.
        """
        edges = []
        for entity, pk in PRIMARY_KEYS.items():
            copies = {}
            for inst in self.instances:
                if inst[2] == entity and pk in inst[3]:
                    copies.setdefault((inst[0], tuple(inst[4])), inst)  # split parts of one copy count once
            groups = list(copies.values())
            if len(groups) < 2:
                continue
            main = next((g for g in groups if not g[4]), groups[0])  # prefer the top-level copy
            for g in groups:
                if g is main or (g[0] == main[0] and (main[1] in g[4] or g[1] in main[4])):
                    continue
                edges.append(
                    f'"{g[0]}":{g[1]} -> "{main[0]}":{main[1]} '
                    f'[style=dashed, color="{SAME_KEY}", fontcolor="{SAME_KEY}", arrowhead=none, '
                    f'label="same {esc(entity)}\n{esc(pk)}"];'
                )
        return edges


def model_to_dot(model) -> str:
    return Drawing(model).dot()


@st.cache_data
def get_models():
    return load_models()


@st.cache_data
def _stats(config: str, keys: str, _mtimes: tuple):
    return load_stats(config, keys)


def get_stats(folder: Path):
    """Reloaded whenever config.txt or keys.txt changes (Input Configuration edits them)."""
    cfg, keys = folder / "config.txt", folder / "keys.txt"
    return _stats(str(cfg), str(keys), (cfg.stat().st_mtime, keys.stat().st_mtime))


@st.cache_data(show_spinner="Reading archived costs…")
def _archived_costs(folder: str, _newest: float):
    return from_frame(build_costs_dataframe(Path(folder)))


def contexts() -> dict:
    """Where the numbers come from: label -> (folder with config.txt/keys.txt, folder with costs.txt)."""
    out = {"Current input (active run)": (INPUT_DIR, None)}
    for d in sorted(PROFILES_DIR.glob("profile_*")):
        if (d / "config.txt").exists():
            out[f"Profile {d.name[8:]}"] = (d, OUTPUT_DIR / d.name)
    for run in sorted((PROFILES_DIR / "sweep_runs").glob("*"), reverse=True):
        for d in sorted(run.glob("profile_*")):
            if (d / "config.txt").exists():
                out[f"Sweep {run.name[:15]} · {d.name[8:]}"] = (d, OUTPUT_DIR / "sweep_runs" / run.name / d.name)
    return out


def get_costs(cost_dir: Path | None):
    if cost_dir is None:  # same data as the Cost Analysis page
        df, _ = load_live_data(st.session_state.get("data_bust", ""), str(get_active_dms_dir()))
        live = from_frame(df)
        return (live, "active run") if live is not None else (load_costs(), f"{COSTS_FILE} (export)")
    files = list(cost_dir.rglob("costs.txt")) if cost_dir.exists() else []
    if not files:
        return None, "no run archived for this profile"
    return _archived_costs(str(cost_dir), max(f.stat().st_mtime for f in files)), f"archive {cost_dir.name}"


def save_profile(name: str, src: Path, counts: dict, sizes: dict) -> Path:
    """Write a profile (config, keys and the other input files) with the what-if values."""
    dst = PROFILES_DIR / f"profile_{name}"
    dst.mkdir(parents=True, exist_ok=True)
    for f in ("index.txt", "queries.txt", "queries_dmg.txt"):
        if (src / f).exists():
            shutil.copy2(src / f, dst / f)
    lines, section = [], None
    for line in (src / "config.txt").read_text(encoding="utf-8").splitlines():
        cols = line.split()
        if len(cols) == 1:
            section = cols[0]
        elif section == "Data" and cols and cols[0] in counts:
            old = [int(x) for x in cols[1:]]
            factor = counts[cols[0]] / old[0]
            cols = [cols[0]] + [str(round(x * factor)) for x in old]
        lines.append("\t".join(cols))  # the JAR splits on tabs only
    (dst / "config.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = []
    for line in (src / "keys.txt").read_text(encoding="utf-8").splitlines():
        parts = line.strip().split(",")
        if len(parts) > 1 and parts[0] in sizes:
            parts[1] = str(int(sizes[parts[0]]))
        if line.strip():
            out.append(",".join(parts))
    (dst / "keys.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    return dst


def goto(i):
    st.session_state.sv_sel = i
    st.session_state.sv_query = ""
    st.session_state.sv_kind = "All"


def open_cost_analysis(labels):
    """Jump to Cost Analysis, Compare tab, with these models selected (labels like "M99")."""
    st.session_state["active_page"] = "Cost Analysis"
    st.session_state["nav_radio"] = "Cost Analysis"   # the sidebar menu itself must switch, or it sends us back
    st.session_state["cmp_models"] = labels
    st.session_state["pills_cost_tab"] = "Compare"
    st.query_params["cost_tab"] = "Compare"
    st.toast(f"Comparing {' and '.join(labels)} in Cost Analysis")


def heading(text):
    st.markdown(f'<div class="section-heading">{esc(text)}</div>', unsafe_allow_html=True)


def short(x):
    """29321000 -> 29.32 M, keeps small values readable."""
    for limit, div, unit in ((1e12, 1e12, " T"), (1e9, 1e9, " B"), (1e6, 1e6, " M"), (1e4, 1e3, " k")):
        if abs(x) >= limit:
            return f"{x / div:,.2f}{unit}"
    return f"{x:,.4g}"


def size(b):
    for div, unit in ((1e12, "TB"), (1e9, "GB"), (1e6, "MB"), (1e3, "KB")):
        if b >= div:
            return f"{b / div:,.2f} {unit}"
    return f"{b:,.0f} B"


def change(new, old):
    """Relative change; ×N when a model is ten times or more above its reference."""
    if not old:
        return "n/a"
    r = new / old
    return f"×{r:,.0f}" if r >= 10 else f"{(r - 1) * 100:+.1f}%"


def nav_row(title, items):
    if not items:
        return
    st.caption(f"{title} ({len(items)}), hover for the transformation step")
    cols = st.columns(min(len(items), 8))
    for k, m in enumerate(items):
        cols[k % len(cols)].button(f"M{m.index}", key=f"sv_{title}{m.index}", on_click=goto, args=(m.index,),
                                   help=m.steps[-1], use_container_width=True)


FILTERS = ["All", "Splits only", "Merges only", "Splits + merges"]
METRICS = [("Time", "s"), ("Carbon", "kg CO2e"), ("Financial", "€")]


def render() -> None:
    models = get_models()
    ctx = build_context(models[0].signature)
    PRIMARY_KEYS.update(ctx.primary_keys)
    for i, c in enumerate(ctx.concepts):
        ENTITY_COLORS[c] = PALETTE[i % len(PALETTE)]
    by_path = {m.path: m for m in models}
    children = {}
    for m in models:
        if m.parent_path:
            children.setdefault(m.parent_path, []).append(m)
    if "sv_sel" not in st.session_state:
        st.session_state.sv_sel = 0

    # ---- controls -------------------------------------------------------
    ctxs = contexts()
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([3, 2, 3, 3], vertical_alignment="bottom")
        query = c1.text_input("Search", key="sv_query", placeholder="M42, w_c_ID_cv, Merge_c_o_ID…")
        kind = c2.selectbox("Filter", FILTERS, key="sv_kind")
        q = query.strip().lower().lstrip("m")
        pool = [
            m for m in models
            if (kind == "All"
                or (kind == "Splits only" and m.n_splits and not m.n_merges)
                or (kind == "Merges only" and m.n_merges and not m.n_splits)
                or (kind == "Splits + merges" and m.n_splits and m.n_merges))
            and (not q
                 or (q.isdigit() and m.index == int(q))
                 or (not q.isdigit() and (query.lower() in m.signature.lower() or query.lower() in m.path.lower())))
        ]
        if not pool:
            st.warning("No model matches this search.")
            return
        ids = [m.index for m in pool]
        if st.session_state.sv_sel not in ids:
            st.session_state.sv_sel = ids[0]
        c3.selectbox(
            f"Model ({len(pool)}/{len(models)})", ids, key="sv_sel",
            format_func=lambda i: f"M{i}  ({models[i].n_splits} split, {models[i].n_merges} merge)",
        )
        other_choice = c4.selectbox(
            "Compare with", ["None", "Parent"] + [m.index for m in models], key="sv_cmp",
            format_func=lambda v: v if isinstance(v, str) else f"M{v}  ({models[v].n_splits} split, {models[v].n_merges} merge)",
        )

        x1, x2, x3 = st.columns([3, 3, 3])
        ctx_label = x1.selectbox("Context (config and costs)", list(ctxs), key="sv_ctx",
                                 help="Saved profiles and Profile Sweep profiles change the row counts and sizes")
        cfg_dir, cost_dir = ctxs[ctx_label]
        stats = get_stats(cfg_dir)
        varying = [c for c, v in stats.volumes.items() if len(v) > 1]
        n_steps = max(len(v) for v in stats.volumes.values())
        if st.session_state.get("sv_step", 0) >= n_steps:
            st.session_state.sv_step = 0
        step = x2.select_slider(
            "Volume", range(n_steps), key="sv_step",
            format_func=lambda k: ", ".join(f"{counts_at(stats, k)[c]:,.0f} {c}" for c in varying) or str(k),
        )
        if st.session_state.get("sv_servers") not in stats.servers:
            st.session_state.sv_servers = stats.servers[0]
        servers = x3.select_slider("Servers", stats.servers, key="sv_servers")

    # ---- what if: vary row counts and attribute sizes ---------------------
    base_stats = stats
    with st.expander("What if: vary document sizes", expanded=st.session_state.get("sv_wi_on", False)):
        st.caption("Change row counts or attribute sizes: volumes, document sizes and the 16 MB check update at once. "
                   "Costs only change after a pipeline run with these values (save them as a profile to run them).")
        on = st.toggle("Use these values", key="sv_wi_on")
        w1, w2 = st.columns([2, 3])
        counts_df = w1.data_editor(
            pd.DataFrame([{"Concept": c, "Rows (first volume)": int(v[0])} for c, v in base_stats.volumes.items()]),
            key="sv_wi_counts", hide_index=True, disabled=["Concept"], use_container_width=True,
        )
        sizes_df = w2.data_editor(
            pd.DataFrame([{"Attribute": a, "Concept": ctx.field_owner.get(a, ""), "Bytes": int(b)}
                          for a, b in base_stats.sizes.items()]),
            key="sv_wi_sizes", hide_index=True, disabled=["Attribute", "Concept"], use_container_width=True,
        )
        wi_counts = {r["Concept"]: int(r["Rows (first volume)"]) for _, r in counts_df.iterrows()
                     if pd.notna(r["Rows (first volume)"]) and int(r["Rows (first volume)"]) > 0
                     and int(r["Rows (first volume)"]) != int(base_stats.volumes[r["Concept"]][0])}
        wi_sizes = {r["Attribute"]: int(r["Bytes"]) for _, r in sizes_df.iterrows()
                    if pd.notna(r["Bytes"]) and int(r["Bytes"]) >= 0
                    and int(r["Bytes"]) != base_stats.sizes[r["Attribute"]]}
        s1, s2 = st.columns([2, 3], vertical_alignment="bottom")
        pname = s1.text_input("Save as profile", key="sv_wi_name", placeholder="e.g. BIG_CUSTOMERS")
        if s2.button("Save profile", key="sv_wi_save", disabled=not (wi_counts or wi_sizes)):
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", pname or ""):
                st.error("Use letters, digits, - or _ for the profile name.")
            elif (PROFILES_DIR / f"profile_{pname}").exists():
                st.error(f"profile_{pname} already exists: pick another name.")
            else:
                dst = save_profile(pname, cfg_dir, wi_counts, wi_sizes)
                st.success(f"Saved {dst.relative_to(PROFILES_DIR.parent.parent)}. Activate it in Input Configuration, "
                           "then run the pipeline to get its costs.")
    if on and (wi_counts or wi_sizes):
        stats = with_overrides(base_stats, wi_counts, wi_sizes)
        changed = [f"{c} {n:,}" for c, n in wi_counts.items()] + [f"{a} {b} B" for a, b in wi_sizes.items()]
        st.info("What-if values in use: " + ", ".join(changed) + ". Costs below are still from the last run.")

    costs, cost_source = get_costs(cost_dir)
    volume_key = counts_at(stats, step)[varying[0]] if varying else None
    cost_table = costs_at(costs, volume_key, servers) if costs is not None else None
    if cost_table is not None and cost_table.empty:
        cost_table = None

    model = models[st.session_state.sv_sel]
    parent = by_path.get(model.parent_path) if model.parent_path else None
    other = parent if other_choice == "Parent" else (models[other_choice] if isinstance(other_choice, int) else None)
    if other is model:
        other = None
    kids = children.get(model.path, [])
    siblings = [m for m in children.get(model.parent_path, []) if m.index != model.index] if parent else []
    ref = other or parent          # what the deltas are measured against
    ref_name = f"M{ref.index}" if ref else ""

    # ---- path from M0 ---------------------------------------------------
    crumbs, p = [], model
    while p is not None:
        crumbs.insert(0, p)
        p = by_path.get(p.parent_path) if p.parent_path else None
    bc = st.columns(max(len(crumbs), 10))
    for col, m in zip(bc, crumbs):
        col.button(f"M{m.index}", key=f"sv_bc{m.index}", on_click=goto, args=(m.index,), use_container_width=True,
                   disabled=m.index == model.index, help=m.steps[-1] if m.steps else "base model")
    st.caption(" › ".join(["M0"] + model.steps) if model.steps else "M0, the base model")

    # ---- key figures ----------------------------------------------------
    rows = model_stats(model, stats, step)
    volume = sum(r["Volume (GB)"] for r in rows) * 1e9
    ref_volume = sum(r["Volume (GB)"] for r in model_stats(ref, stats, step)) * 1e9 if ref else None
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Model", f"M{model.index}")
    c2.metric("Collections", len(model.collections))
    c3.metric("References", len(model.references))
    c4.metric("Depth", len(model.steps))
    c5.metric("Volume", size(volume), f"{change(volume, ref_volume)} vs {ref_name}" if ref else None,
              delta_color="inverse")

    if cost_table is None:
        st.caption(f"No costs for this context ({cost_source}). Run the pipeline, or the profile in Profile Sweep.")
    else:
        here = cost_table.loc[model_key(model)]
        before = cost_table.loc[model_key(ref)] if ref else None
        ranks = cost_table.rank()
        for col, (name, unit) in zip(st.columns(3), METRICS):
            delta = f"{change(here[name], before[name])} vs {ref_name}" if before is not None else None
            col.metric(f"{name} · rank {ranks.loc[model_key(model), name]:.0f}/{len(cost_table)}",
                       f"{short(here[name])} {unit}", delta, delta_color="inverse")
        b1, b2 = st.columns([3, 9], vertical_alignment="center")
        b1.button("Open in Cost Analysis", key="sv_to_ca", on_click=open_cost_analysis,
                  args=([f"M{model.index}"] + ([f"M{other.index}"] if other else []),),
                  help="Opens the Cost Analysis page with these models selected for comparison")
        b2.caption(f"Costs from {cost_source}, same source as Cost Analysis.")

    # ---- drawing --------------------------------------------------------
    heading("Structure")
    if other:
        left, right = st.columns(2)
        with left:
            st.caption(f"M{model.index}")
            st.graphviz_chart(model_to_dot(model), use_container_width=True)
        with right:
            st.caption(f"M{other.index}" + (" (parent)" if other is parent else ""))
            st.graphviz_chart(model_to_dot(other), use_container_width=True)
    else:
        st.graphviz_chart(model_to_dot(model), use_container_width=True)
    st.caption("[ list ] thick rounded frame · { single } thin frame · dashed line: same concept, linked by its key")

    # ---- side-by-side figures ------------------------------------------
    if other:
        heading(f"M{model.index} vs M{other.index}")
        orows = model_stats(other, stats, step)
        table = [
            {"": "Collections", f"M{model.index}": len(model.collections), f"M{other.index}": len(other.collections)},
            {"": "References", f"M{model.index}": len(model.references), f"M{other.index}": len(other.references)},
            {"": "Splits / merges", f"M{model.index}": f"{model.n_splits} / {model.n_merges}",
             f"M{other.index}": f"{other.n_splits} / {other.n_merges}"},
            {"": "Volume", f"M{model.index}": size(volume), f"M{other.index}": size(ref_volume),
             "Change": change(volume, ref_volume)},
        ]
        if cost_table is not None:
            for name, unit in METRICS:
                a, b = cost_table.loc[model_key(model), name], cost_table.loc[model_key(other), name]
                table.append({"": f"{name} ({unit})", f"M{model.index}": short(a), f"M{other.index}": short(b),
                              "Change": change(a, b)})
                table.append({"": f"{name} rank", f"M{model.index}": f"{ranks.loc[model_key(model), name]:.0f}",
                              f"M{other.index}": f"{ranks.loc[model_key(other), name]:.0f}"})
        st.dataframe([{k: str(v) for k, v in r.items()} for r in table], hide_index=True, use_container_width=True)
        with st.expander(f"Statistics of M{other.index}"):
            st.dataframe(
                [{"Collection": r["Collection"], "Part": r["Part"], "Documents": f"{r['Documents']:,.0f}",
                  "Doc size": size(r["Doc size (B)"]), "Volume": size(r["Volume (GB)"] * 1e9)} for r in orows],
                hide_index=True, use_container_width=True,
            )

    # ---- neighbours -----------------------------------------------------
    heading("Parent, children and siblings")
    nav_row("Children", kids)
    nav_row("Siblings", siblings)
    if cost_table is not None and (kids or siblings or parent):
        here = cost_table.loc[model_key(model)]
        near = [("parent", parent)] * bool(parent) + [("child", m) for m in kids] + [("sibling", m) for m in siblings]
        st.dataframe(
            [{"Model": f"M{m.index}", "Relation": rel, "Step": m.steps[-1] if m.steps else "base model",
              **{f"{k} vs M{model.index}": change(cost_table.loc[model_key(m), k], here[k])
                 for k in ("Time", "Carbon", "Financial")}}
             for rel, m in near],
            hide_index=True, use_container_width=True,
        )
    elif not (kids or siblings or parent):
        st.caption("No parent, children or siblings.")

    # ---- statistics -----------------------------------------------------
    heading("Statistics")
    m0_volume = sum(r["Volume (GB)"] for r in model_stats(models[0], stats, step)) * 1e9
    big_name, big_size = largest_document(model, stats, step)
    copies = concept_copies(model, stats, step)
    dup = max(copies, key=lambda r: r["Duplication"]) if copies else None
    k1, k2, k3 = st.columns(3)
    k1.metric("Redundancy vs M0", f"×{volume / m0_volume:,.2f}" if m0_volume else "n/a",
              help="Volume of this model divided by the volume of M0, the base model")
    k2.metric("Largest document", size(big_size), big_name,
              delta_color="off", help="Average size of the heaviest document; MongoDB refuses documents over 16 MB")
    if dup and dup["Duplication"] > 1.0001:
        k3.metric("Most duplicated", f"{dup['Concept']} ×{short(dup['Duplication'])}", dup["Stored in"], delta_color="off",
                  help="How many times more copies are stored than real entities exist")
    else:
        k3.metric("Most duplicated", "none", "each entity stored once", delta_color="off")
    if big_size > MONGO_LIMIT:
        st.error(f"{big_name} documents average {size(big_size)}: over MongoDB's 16 MB limit. "
                 "This model can't be stored as is with these row counts.")

    t1, t2, t3, t4 = st.tabs(["Collections", "Copies of each concept", "Nested lists", "Volume chart"])
    with t1:
        st.dataframe(
            [{"Collection": r["Collection"], "Part": r["Part"], "Documents": f"{r['Documents']:,.0f}",
              "Doc size": size(r["Doc size (B)"]), "Volume": size(r["Volume (GB)"] * 1e9)} for r in rows],
            hide_index=True, use_container_width=True,
        )
    with t2:
        st.dataframe(
            [{"Concept": r["Concept"], "Stored in": r["Stored in"], "As": r["As"],
              "Stored copies": f"{r['Stored copies']:,.0f}", "Real entities": f"{r['Real entities']:,.0f}",
              "Duplication": f"×{short(r['Duplication'])}", "Bytes": size(r["Bytes"])} for r in copies],
            hide_index=True, use_container_width=True,
        )
        st.caption("A single document nested in a parent is copied once per parent: "
                   "that duplication is what makes some merges heavy.")
    with t3:
        nest = nesting(model, stats, step)
        if nest:
            st.dataframe(
                [{"Nested": r["Nested"], "In": r["In"], "As": r["As"],
                  "Items per parent doc": f"{r['Items per parent doc']:,.2f}",
                  "Item size": size(r["Item size (B)"]), "Weight per parent doc": size(r["Weight per parent doc (B)"])}
                 for r in nest],
                hide_index=True, use_container_width=True,
            )
        else:
            st.caption("No nested concepts in this model.")
    with t4:
        def bars(m):
            rs = model_stats(m, stats, step)
            many = {r["Collection"]: sum(x["Collection"] == r["Collection"] for x in rs) for r in rs}
            return {(r["Collection"] + (f" p{r['Part']}" if many[r["Collection"]] > 1 else "")): r["Volume (GB)"]
                    for r in rs}
        chart = pd.DataFrame({f"M{model.index}": bars(model)})
        if other:
            chart = chart.join(pd.DataFrame({f"M{other.index}": bars(other)}), how="outer").fillna(0)
        st.bar_chart(chart, y_label="GB", stack=False)

    counts = counts_at(stats, step)
    st.caption("Row counts: " + ", ".join(f"{c} {n:,.0f}" for c, n in counts.items())
               + ("  ·  what-if values" if on and (wi_counts or wi_sizes) else f"  ·  from {cfg_dir.name}/config.txt"))
    if costs is not None and "data_model_size" in costs.columns and not (on and (wi_counts or wi_sizes)):
        jar = costs[(costs.xml_file == model_key(model)) & (costs.data_volume == volume_key)]["data_model_size"]
        if len(jar):
            jar = float(jar.iloc[0])
            if abs(jar - volume) <= 1e-6 * max(jar, 1):
                st.caption(f"Check: same total as CostCalculation.jar ({size(jar)}).")
            else:
                st.warning(f"CostCalculation.jar reports {size(jar)} for this model, the config gives {size(volume)}. "
                           "The config changed since the last run: rerun the pipeline to update the costs.")

    with st.expander("Signature"):
        st.code(model.signature, language="text")
        st.code(describe(model), language="text")
