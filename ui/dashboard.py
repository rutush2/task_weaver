import html
import pandas as pd
import requests
import streamlit as st

API_BASE = "http://127.0.0.1:8000"

st.set_page_config(page_title="Task Weaver", layout="wide")
st.title("Task Weaver - Incremental Dependency Resolver")


def extract_error(res: requests.Response, fallback: str) -> str:
    try:
        return str(res.json().get("detail", fallback))
    except ValueError:
        return f"HTTP {res.status_code}: {res.text or fallback}"


def fetch_graph() -> dict | None:
    try:
        res = requests.get(f"{API_BASE}/graph", timeout=5)
        if res.status_code == 200:
            return res.json()
        st.error(extract_error(res, "Failed to load graph"))
    except requests.RequestException:
        st.error("Cannot reach FastAPI backend at http://127.0.0.1:8000. Start Uvicorn first.")
    return None


def fetch_runs() -> list[dict]:
    try:
        res = requests.get(f"{API_BASE}/runs", timeout=5)
        if res.status_code == 200:
            return res.json()
    except requests.RequestException:
        pass
    return []


def style_status(val: str) -> str:
    colors = {
        "RECOMPUTED": "background-color: #fde8e8; color: #9b1c1c; font-weight: bold;",
        "EARLY_CUTOFF": "background-color: #fef3c7; color: #92400e; font-weight: bold;",
        "CACHE_HIT": "background-color: #def7ec; color: #03543f; font-weight: bold;",
        "UNAFFECTED": "background-color: #e1effe; color: #1e429f; font-weight: bold;",
    }
    return colors.get(val, "")


def render_stage_cards(
    nodes: list[dict],
    edges: list[list[str]],
    topo_order: list[str],
    status_map: dict[str, str],
) -> None:
    node_lookup = {n["node_id"]: n for n in nodes}
    upstream_map: dict[str, list[str]] = {n["node_id"]: [] for n in nodes}
    for src, dst in edges:
        if dst in upstream_map:
            upstream_map[dst].append(src)

    levels: dict[str, int] = {}
    for nid in topo_order:
        sources = upstream_map.get(nid, [])
        levels[nid] = 0 if not sources else max(levels.get(s, 0) + 1 for s in sources)

    stages: dict[int, list[str]] = {}
    for nid in topo_order:
        stages.setdefault(levels.get(nid, 0), []).append(nid)

    badge_styles = {
        "RECOMPUTED": ("#fde8e8", "#9b1c1c", "#f8b4b4"),
        "EARLY_CUTOFF": ("#fef3c7", "#92400e", "#fcd34d"),
        "CACHE_HIT": ("#def7ec", "#03543f", "#84e1bc"),
        "UNAFFECTED": ("#e1effe", "#1e429f", "#a4cafe"),
    }

    stage_cols = st.columns(len(stages))
    for stage_idx, (lvl, stage_nodes) in enumerate(sorted(stages.items())):
        with stage_cols[stage_idx]:
            st.markdown(f"**Stage {lvl + 1}**")
            for nid in stage_nodes:
                info = node_lookup[nid]
                status = status_map.get(nid, "READY")
                bg, fg, border = badge_styles.get(status, ("#f1f5f9", "#334155", "#cbd5e1"))
                sources = upstream_map.get(nid, [])
                sources_text = ", ".join(sources) if sources else "None (Root)"
                out_val = info.get("latest_output")
                out_display = html.escape(str(out_val)) if out_val is not None else "Not evaluated"

                card_html = f"""
                <div style="
                    border: 1.5px solid {border};
                    border-left: 5px solid {fg};
                    border-radius: 8px;
                    padding: 10px 12px;
                    margin-bottom: 10px;
                    background-color: #ffffff;
                    box-shadow: 0 1px 2px rgba(0,0,0,0.04);
                ">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
                        <span style="font-weight:700; font-size:14px; color:#0f172a;">{html.escape(nid)}</span>
                        <span style="background:{bg}; color:{fg}; font-size:11px; font-weight:600; padding:2px 7px; border-radius:999px;">{status}</span>
                    </div>
                    <div style="font-size:12px; color:#475569; margin-bottom:3px;">
                        Op: <b>{html.escape(info['operation'])}</b> &bull; Output: <b>{out_display}</b>
                    </div>
                    <div style="font-size:11px; color:#64748b;">
                        Inputs: {html.escape(sources_text)}
                    </div>
                </div>
                """
                st.markdown(card_html, unsafe_allow_html=True)


graph_data = fetch_graph()
if graph_data is None:
    st.stop()

existing_nodes = [n["node_id"] for n in graph_data["nodes"]]

col_left, col_mid, col_right = st.columns(3)

with col_left:
    st.subheader("1. Create or Update Node")
    node_id = st.text_input("Node ID", placeholder="e.g. node_a or 2.2")
    operation = st.selectbox(
        "Operation",
        options=["constant", "add", "multiply", "clamp", "threshold_flag", "format_summary"],
    )

    payload: dict = {"node_id": node_id.strip(), "operation": operation}

    if operation == "constant":
        payload["value"] = st.number_input("Value", value=10.0)
    elif operation == "add":
        payload["offset"] = st.number_input("Offset", value=0.0)
    elif operation == "multiply":
        payload["factor"] = st.number_input("Factor", value=2.0)
    elif operation == "clamp":
        payload["min_val"] = st.number_input("Min Value", value=0.0)
        payload["max_val"] = st.number_input("Max Value", value=100.0)
    elif operation == "threshold_flag":
        payload["threshold"] = st.number_input("Threshold", value=50.0)
    elif operation == "format_summary":
        payload["label"] = st.text_input("Summary Label", value="result")

    if st.button("Save Node", use_container_width=True):
        if not payload["node_id"]:
            st.warning("Enter a Node ID first.")
        else:
            res = requests.post(f"{API_BASE}/nodes", json=payload, timeout=5)
            if res.status_code == 201:
                st.success(f"Saved {payload['node_id']}")
                st.rerun()
            else:
                st.error(extract_error(res, "Validation error"))

with col_mid:
    st.subheader("2. Connect Nodes")
    if len(existing_nodes) < 2:
        st.info("Create at least two distinct nodes to connect an edge.")
    else:
        source_id = st.selectbox("Source Node (Upstream)", options=existing_nodes, key="src_select")
        available_targets = [n for n in existing_nodes if n != source_id]
        target_id = st.selectbox("Target Node (Dependent)", options=available_targets, key="dst_select")
        if st.button("Add Dependency Edge", use_container_width=True):
            res = requests.post(
                f"{API_BASE}/edges",
                json={"source_id": source_id, "target_id": target_id},
                timeout=5,
            )
            if res.status_code == 201:
                st.success(f"Connected {source_id} -> {target_id}")
                st.rerun()
            else:
                st.error(extract_error(res, "Failed to add edge"))

with col_right:
    st.subheader("3. Execute Solve")
    if not existing_nodes:
        st.info("Add nodes to run the solver.")
    else:
        updated_selection = st.multiselect(
            "Modified Nodes (leave empty to evaluate full graph)",
            options=existing_nodes,
        )
        if st.button("Run Incremental Solve", type="primary", use_container_width=True):
            res = requests.post(
                f"{API_BASE}/solve",
                json={"updated_nodes": updated_selection},
                timeout=5,
            )
            if res.status_code == 200:
                solve_result = res.json()
                st.session_state["last_solve"] = solve_result
                st.rerun()
            else:
                st.error(extract_error(res, "Solve failed"))

st.divider()

latest_status_map: dict[str, str] = {}
if "last_solve" in st.session_state:
    last = st.session_state["last_solve"]
    latest_status_map = {r["node_id"]: r["status"] for r in last["results"]}

st.subheader("Dependency Stages & Node Status")
if graph_data["nodes"]:
    render_stage_cards(
        nodes=graph_data["nodes"],
        edges=graph_data["edges"],
        topo_order=graph_data["topological_order"],
        status_map=latest_status_map,
    )
else:
    st.info("No nodes saved yet.")

if "last_solve" in st.session_state:
    last = st.session_state["last_solve"]
    st.divider()
    st.subheader(f"Latest Run Breakdown ({last['run_id']})")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total Nodes", last["total_nodes"])
    m2.metric("Recomputed", last["recomputed_count"])
    m3.metric("Cache Hits / Unaffected", last["cache_hit_count"])
    m4.metric("Early Cutoffs", last["cutoff_count"])

    df_results = pd.DataFrame(last["results"])
    if not df_results.empty and "status" in df_results.columns:
        styled_results = df_results.style.map(style_status, subset=["status"])
        st.dataframe(styled_results, use_container_width=True, hide_index=True)
    else:
        st.dataframe(df_results, use_container_width=True, hide_index=True)

st.divider()
st.subheader("Saved Nodes & Cached State")
if graph_data["nodes"]:
    st.dataframe(graph_data["nodes"], use_container_width=True, hide_index=True)
else:
    st.info("No nodes saved yet.")

st.divider()
st.subheader("Execution History")
runs = fetch_runs()
if runs:
    st.dataframe(runs, use_container_width=True, hide_index=True)
else:
    st.info("No runs recorded yet.")