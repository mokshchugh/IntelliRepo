"""Streamlit workspace. All repository and source access goes through the API."""

import json
import os

import httpx
import streamlit as st


STYLE = """
<style>
[data-testid="stHeader"] {background: transparent;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(120,140,166,.22);}
.block-container {max-width: 1120px; padding-top: 2.6rem;}
h1, h2, h3 {letter-spacing: -.035em;}
[data-testid="stMetric"] {border-top: 2px solid #43a78c; padding-top: .75rem;}
[data-testid="stCode"] {font-family: "IBM Plex Mono", monospace;}
</style>
"""


def request(token, method, route, data=None):
    url = os.environ.get("INTELLIREPO_API_URL", "http://127.0.0.1:8000").rstrip("/")
    try:
        response = httpx.request(method, f"{url}{route}", headers={"Authorization": f"Bearer {token}"},
                                 json=data, timeout=75, trust_env=False)
        if response.is_error:
            st.text(response.json().get("detail", "Request failed"))
            return None
        return response.json() if response.content else {}
    except (httpx.HTTPError, ValueError):
        st.error("The IntelliRepo API is unavailable.")
        return None


def evidence_label(item):
    location = f":{item['start']}–{item['end']}" if item.get("start") is not None else ""
    return f"{item['id']} · {item['side']} · {item['path']}{location}"


def render_result(result, open_item):
    if result.get("finding"):
        st.text(result["finding"])
    for claim in result.get("claims") or []:
        markers = ", ".join(claim["evidence"])
        st.text(f"{claim['status'].capitalize()} · {claim['text']}")
        if markers:
            st.caption(markers)
    for limit in result["limits"]:
        st.caption(limit)
    with st.expander("Pinned revisions"):
        for revision in result["revisions"]:
            st.code(f"{revision['label']}  {revision['requested']}\n{revision['commit']}", language=None)
    if result.get("trace"):
        with st.expander(f"Retrieval run · {result['strategy']}"):
            st.json(result["trace"])
    st.subheader("Evidence")
    if not result["evidence"]:
        st.info("No evidence matched this revision scope.")
        return {}
    items = {item["id"]: item for item in result["evidence"]}
    selected = st.selectbox("Passage or change", options=list(items),
                            format_func=lambda key: evidence_label(items[key]))
    item = items[selected]
    meta = [f"Commit {item['commit'][:10]}", *item["origins"]]
    if item.get("rank") is not None:
        meta.append(f"Rank {item['rank']}")
    if item.get("parent"):
        meta.append(f"Parent {item['parent_number']} · {item['parent'][:10]}")
    st.caption(" · ".join(meta))
    if st.button("Open source or diff"):
        opened = open_item(selected)
        if opened:
            source = opened["evidence"]
            language = "diff" if source["kind"] == "diff" else ("python" if source["kind"] in {"python", "test"} else None)
            st.code(source["contents"], language=language)
            st.code(source["commit"], language=None)
    return items


def query_tab(token, route, detail):
    refs = list(detail["refs"])
    if not refs:
        st.info("Queue an index in the Index tab to make revisions available.")
        return
    ref_label = lambda ref: ref.removeprefix("refs/heads/").removeprefix("refs/tags/")
    view = st.radio("View", ("snapshot", "history", "comparison"), horizontal=True, format_func=str.capitalize)
    columns = st.columns(2)
    revision = columns[0].selectbox("Before revision" if view == "comparison" else "Revision", refs,
                                   format_func=ref_label)
    other = columns[1].selectbox("After revision", refs, index=min(1, len(refs) - 1),
                                 format_func=ref_label) if view == "comparison" else None
    if view == "history":
        ancestry = columns[1].selectbox("Ancestry", ("reachable", "first-parent"))
    else:
        ancestry = "reachable"
    strategies = detail.get("retrieval_strategies", ["R0"])
    strategy = st.selectbox("Retrieval", strategies) if len(strategies) > 1 else strategies[0]
    with st.form("question_form"):
        question = st.text_input("Question", placeholder="Where is should_retry implemented?")
        submitted = st.form_submit_button("Find evidence", type="primary")
    if submitted and question.strip():
        scope = {"revision": revision, "other": other, "view": view, "ancestry": ancestry,
                 "question": question, "snapshot": detail["published_snapshot"], "strategy": strategy}
        result = request(token, "POST", route + "/search", scope)
        if result is not None:
            st.session_state["query_result"] = (scope, result)
    if "query_result" not in st.session_state:
        return
    scope, result = st.session_state["query_result"]

    def open_item(evidence_id):
        body = {**scope, "evidence_id": evidence_id}
        trace = result.get("trace")
        if trace:
            body["run_key"] = trace["run_key"]
        return request(token, "POST", route + "/evidence", body)

    items = render_result(result, open_item)
    if items:
        with st.expander("Generate or save"):
            mode = st.selectbox("Inference", ("search", "local", "external"),
                                format_func={"search": "Search only", "local": "Local model", "external": "External provider"}.get)
            save = st.checkbox("Save response")
            body = {**scope, "mode": mode, "save": save}
            if mode == "external":
                body["run_key"] = result["trace"]["run_key"]
                st.caption("Choose which passages to send to the configured provider.")
                body["evidence_ids"] = st.multiselect("Approved passages", list(items),
                                                     format_func=lambda key: evidence_label(items[key]))
                patterns = st.text_area("Exclude paths", placeholder="One glob per line")
                literals = st.text_input("Redact additional text", type="password")
                body["excluded_paths"] = [pattern.strip() for pattern in patterns.splitlines() if pattern.strip()]
                body["redact_literals"] = [literals] if literals else []
            if st.button("Run", key="generate"):
                generated = request(token, "POST", route + "/ask", body)
                if generated:
                    st.session_state["query_result"] = (scope, generated)
                    st.rerun()


def index_tab(token, route, detail):
    left, right = st.columns(2)
    left.metric("Published snapshot", detail["published_snapshot"] or "Pending")
    right.metric("Indexed files", detail["coverage"].get("source_occurrences", 0))
    if detail["can_manage"]:
        preview, queue = st.columns(2)
        if preview.button("Preview scope"):
            result = request(token, "GET", route + "/plan")
            if result:
                st.json(result)
        if queue.button("Queue indexing", type="primary"):
            queued = request(token, "POST", route + "/jobs")
            if queued:
                st.success(f"Job {queued['id']} queued.")
    jobs = request(token, "GET", route + "/jobs") or []
    if jobs:
        selected = st.selectbox("Index job", {job["id"]: job for job in jobs},
                                format_func=lambda number: f"#{number}")
        job = request(token, "GET", f"{route}/jobs/{selected}")
        if job:
            st.write(f"**{job['state'].capitalize()}**")
            if job.get("error"):
                st.text(job["error"])
            st.json(job.get("coverage") or job["plan"])
    if detail["coverage"]:
        with st.expander("Published coverage"):
            st.json(detail["coverage"])


def saved_tab(token, route):
    saved = request(token, "GET", route + "/saved") or []
    if not saved:
        st.info("Save a response to reopen its original revisions later.")
        return
    labels = {item["id"]: item["question"] for item in saved}
    chosen = st.selectbox("Saved response", list(labels), format_func=labels.get)
    if st.button("Open saved response"):
        st.session_state["saved_selection"] = chosen
    if st.session_state.get("saved_selection") != chosen:
        return
    answer_route = f"{route}/saved/{chosen}"
    record = request(token, "GET", answer_route)
    if record is None:
        return
    with st.container(key="saved_result"):
        render_result(record["result"], lambda item: request(token, "GET", f"{answer_route}/evidence/{item}"))
    if st.button("Prepare export"):
        exported = request(token, "GET", answer_route + "/export")
        if exported:
            st.download_button("Download JSON", json.dumps(exported, indent=2),
                               file_name=f"intellirepo-{chosen}.json", mime="application/json")


def evaluation_tab(token, route):
    st.subheader("Retrieval evaluation")
    profiles = {
        "jina": "Jina Code 0.5B · TinyBERT",
        "jina05-qwen": "Jina Code 0.5B · Qwen3-Reranker 0.6B",
        "jina15": "Jina Code 1.5B · TinyBERT",
        "jina15-qwen": "Jina Code 1.5B · Qwen3-Reranker 0.6B",
        "minilm": "MiniLM · TinyBERT",
    }
    profile = st.selectbox("Embedding model and reranker", list(profiles), format_func=profiles.get)
    report = request(token, "GET", route + "/evaluation?profile=" + profile)
    if report is None:
        return
    st.caption("Public retry and Click benchmark · " + report["config"]["dataset"] +
               " · Fixed measurements. Your repository is not evaluated here.")
    left, right = st.columns(2)
    split = left.selectbox("Split", ["held_out", "development", "all"], format_func=lambda s: s.replace("_", " ").title())
    tables = report["tables"][split]
    category = right.selectbox("Category", list(tables), format_func=str.title)
    st.dataframe([{
        "Run": row["strategy"], "Cases": row["n"], "Recall@5": round(row["recall_at_5"], 3),
        "MRR": round(row["mrr"], 3), "nDCG@10": round(row["ndcg_at_10"], 3),
        "Median ms": row["median_ms"], "p95 ms": row["p95_ms"], "Scope violations": row["scope_violations"],
        "Invalid references": row["invalid_references"],
    } for row in tables[category]], hide_index=True)
    st.caption("R0 uses lexical search. R1 and R2 use dense search. R3 combines both channels. "
               "R4 reranks the shortlist. R5 also ranks changes directly.")
    cases = {key: c for key, c in report["cases"].items()
             if split in ("all", c["split"]) and category in ("all", c["category"])}
    selected = st.selectbox("Inspect case", list(cases), format_func=lambda key: cases[key]["question"])
    case = cases[selected]
    scope = report["scopes"][case["scope"]]
    st.caption(f"{scope['repository']} · {scope['view']} · {scope['revision']}" +
               (f" → {scope['other']}" if scope["other"] else ""))
    runs = {row["strategy"]: row for row in report["runs"] if row["case"] == selected}
    st.dataframe([{"Run": key, **{f"Evidence group {i}": str(rank or "Miss")
                                  for i, rank in enumerate(runs[key]["ranks"], 1)}}
                  for key in sorted(runs)], hide_index=True)
    strategy = st.selectbox("Inspect packet", sorted(runs))
    for rank, index in enumerate(runs[strategy]["packet"], 1):
        item = report["locations"][index]
        if "lines" in item:
            label = f"lines {item['lines'][0]}–{item['lines'][1]}"
        else:
            label = f"parent {item['parent_number']} · {item['parent'][:10]} · hunk {item.get('hunk', 'metadata')}"
        st.text(f"{rank}. {item['side']} · {item['commit'][:10]} · {item['path']} · {label}")
    with st.expander("Reference facts, judgments and Git scope"):
        st.json({"case": case, "scope": scope})
    with st.expander("Model versions and indexing costs"):
        st.json({key: report[key] for key in ("config", "runtime", "indexes")})
    if not report["pilots"]:
        st.caption("Retrieval results only. Select Jina Code 0.5B with TinyBERT to compare the 7B and 9B answer pilots.")
        return
    st.subheader("Answer pilot")
    st.caption("One case per category and repository · The retrieval filters above do not apply.")
    pilots = report["pilots"]
    pilot = pilots[st.selectbox("Generator and retrieval", list(pilots))]
    st.dataframe([{
        "Category": name, "Answered": f"{r['answered']}/{r['questions']}",
        "Facts": f"{r['correct']}/{r['facts']}", "Errors": r["errors"],
        "Supported citations": f"{r['supported']}/{r['citations']}",
        "Covered claims": f"{r['covered']}/{r['material']}",
        "Required declines": f"{r['declined']}/{r['required_declines']}",
        "Declines with evidence": r["declined_with_facts"],
    } for name, r in pilot["scores"].items()], hide_index=True)
    if selected in pilot["notes"]:
        st.text(pilot["notes"][selected])
    with st.expander("Answer configuration and counts"):
        st.json(pilot)


def main():
    st.set_page_config(page_title="IntelliRepo", page_icon=":material/account_tree:", layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    st.title("IntelliRepo")
    st.caption("Inspect code at a revision and trace the changes behind it.")
    with st.sidebar:
        token = st.text_input("Workspace access token", type="password")
    if not token:
        return
    repositories = request(token, "GET", "/repositories")
    if not repositories:
        st.session_state.pop("query_result", None)
        st.session_state.pop("saved_selection", None)
        if repositories is not None:
            st.info("This account has no connected repositories.")
        return
    with st.sidebar:
        name = st.selectbox("Repository", [row["name"] for row in repositories])
    if st.session_state.get("workspace_scope") != (token, name):
        st.session_state["workspace_scope"] = (token, name)
        st.session_state.pop("query_result", None)
        st.session_state.pop("saved_selection", None)
    route = f"/repositories/{name}"
    detail = request(token, "GET", route)
    if detail is None:
        st.session_state.pop("query_result", None)
        st.session_state.pop("saved_selection", None)
        return
    area = st.radio("Workspace", ("Investigate", "Index", "Saved", "Evaluation"), horizontal=True, label_visibility="collapsed")
    if area == "Investigate":
        query_tab(token, route, detail)
    elif area == "Index":
        index_tab(token, route, detail)
    elif area == "Evaluation":
        evaluation_tab(token, route)
    else:
        saved_tab(token, route)


main()
