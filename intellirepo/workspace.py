"""Streamlit workspace. All repository and source access goes through the API."""

from base64 import b64encode
import json
import os

import httpx
import streamlit as st


STYLE = """
<style>
[data-testid="stHeader"] {background:transparent;height:2.8rem;}
.block-container {max-width:1160px; padding:3.6rem 4% 5rem;}
[data-testid="stSidebar"] {background:#fff;border-right:1px solid #dce5ec;}
[data-testid="stSidebarUserContent"] {padding-top:2rem;}
[data-testid="stSidebar"] [role="radiogroup"] {gap:5px;}
[data-testid="stSidebar"] [role="radiogroup"] label {
 width:100%;border-radius:9px;padding:10px 14px;margin:0;color:#42556a;}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {background:#f1f6f8;}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {background:#def5ee;color:#056759;}
[data-testid="stSidebar"] [role="radiogroup"] label:focus-within {outline:2px solid #08796c;}
[data-testid="stSidebar"] [role="radiogroup"] label>div:has(input), [data-testid="stSidebar"] [role="radiogroup"] label>div:first-child,
[data-testid="stSidebar"] [role="radiogroup"] label>span+div:not(:has(p)) {position:absolute;opacity:0;}
[data-testid="stSidebar"] [role="radiogroup"] p {font-weight:600;}
[data-testid="stSidebar"] [role="radiogroup"] span {margin-right:8px;}
[data-testid="stForm"],[class*="st-key-panel_"],[data-testid="stMetric"] {
 background:white;border:1px solid #dce5ec;border-radius:15px;padding:1.25rem;}
[data-testid="stMetric"] {padding:1rem 1.25rem;}
[data-testid="stMetricValue"] {font-weight:650;letter-spacing:-.04em;}
h1,h2,h3 {letter-spacing:-.035em;}
h1 {font-size:2rem!important;padding:0 0 .25rem!important;}
h3 {font-size:1.18rem!important;padding:.25rem 0!important;}
[data-testid="stCaptionContainer"] p, .stCaption p, [data-testid="stCaption"] p, [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] * {
 color:#486077!important;font-size:.94rem!important;}
button[kind] {border-radius:9px;font-weight:600;}
.ir-brand {display:flex;align-items:center;gap:11px;font-size:23px;letter-spacing:-1px;font-weight:750;margin-bottom:12px;}
.ir-brand img {background:#08796c;border-radius:10px;padding:7px;}
.ir-hero {position:relative;overflow:hidden;border-radius:18px;background:linear-gradient(110deg,#10273f,#15455a);
 color:white;padding:30px 34px;}
.ir-hero img {position:absolute;right:0;top:0;width:40%;height:100%;}
.ir-hero strong {display:block;font-size:clamp(25px,3vw,38px);letter-spacing:-1.2px;line-height:1.2;margin:10px 0;}
.ir-hero p {color:#d0e2ec;max-width:60%;margin:0;line-height:1.5;}
.ir-kicker {font-size:12px;font-weight:700;letter-spacing:1.6px;color:#08796c;text-transform:uppercase;}
.ir-hero .ir-kicker {color:#81e6ce;}
@media(max-width:760px){.ir-hero img{display:none}.ir-hero p{max-width:100%}.ir-hero{padding:22px}}
</style>
"""

def illustration(svg):
    encoded = b64encode(svg.encode()).decode()
    return f'<img alt="" src="data:image/svg+xml;base64,{encoded}">'


LOGO = illustration("""<svg xmlns="http://www.w3.org/2000/svg" width="38" height="38" viewBox="0 0 24 24" fill="none"
 stroke="white" stroke-width="2"><path d="M6 6v12M18 6q0 6-6 6t-6 6"/>
 <circle cx="6" cy="4" r="2.3"/><circle cx="18" cy="4" r="2.3"/><circle cx="6" cy="20" r="2.3"/>
 </svg>""")
BRAND = f'<div class="ir-brand">{LOGO}IntelliRepo</div>'

STRATEGIES = {
    "R0": "Keyword search", "R1": "Semantic search · fixed passages",
    "R2": "Semantic search · code structure", "R3": "Keywords + semantic search",
    "R4": "Hybrid search with reranking", "R5": "Reranking with change history",
}
PAGES = {"Overview": "space_dashboard", "Investigate": "search", "Saved": "bookmarks",
         "Index": "database", "Evaluation": "bar_chart"}


def hero(label, title, description):
    graph = illustration("""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 175" preserveAspectRatio="xMidYMid slice" fill="none">
    <defs><pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse">
    <circle cx="8" cy="8" r="1" fill="#9cc9da" opacity=".3"/></pattern></defs>
    <rect width="360" height="175" fill="url(#dots)"/>
    <g stroke-width="3"><path stroke="#66dfc3" d="M30 88H380"/>
    <path stroke="#a0b9ff" d="M70 88C110 88 98 34 140 34H202C245 34 230 88 274 88"/>
    <path stroke="#f9bf75" d="M135 88C177 88 165 142 207 142H375"/></g>
    <g fill="#15394e" stroke-width="4" stroke="#66dfc3">
    <circle cx="70" cy="88" r="7"/><circle cx="135" cy="88" r="7"/><circle cx="274" cy="88" r="7"/>
    <circle cx="202" cy="34" r="7" stroke="#a0b9ff"/><circle cx="230" cy="142" r="7" stroke="#f9bf75"/>
    <circle cx="324" cy="88" r="9" fill="#66dfc3"/></g></svg>""")
    st.html(f"""<div class="ir-hero"><div class="ir-kicker">{label}</div>
    <strong>{title}</strong><p>{description}</p>{graph}</div>""")


def go(page, example=None):
    st.session_state.page = page
    if example:
        st.session_state.pop("query_result", None)
        st.session_state.example = example


def overview(detail):
    ready = bool(detail["refs"])
    hero("Repository overview", "Explore your codebase",
         "Find a function, trace a change or compare two releases. Every result links back to a Git commit.")
    a, b, c = st.columns(3)
    a.metric("Search status", "Ready" if ready else "Pending")
    b.metric("Branches & tags", len(detail["refs"]))
    c.metric("Published snapshot", detail.get("published_snapshot") or "Pending",
             help="The last successful index job. Each snapshot can cover several Git revisions.")
    if not ready:
        st.info("Search needs a published index. Open Index to check progress or request a refresh.")
        st.button("Check indexing", on_click=go, args=("Index",), type="primary")
        return
    st.subheader("Start an investigation")
    demo = st.session_state.workspace_scope == "retry" and all(
        "refs/tags/" + tag in detail["refs"] for tag in ("v1.0", "v1.1"))
    tasks = [
        ("snapshot", "Find code", "Where is should_retry implemented?", "Look up a function or file in one revision.", "search"),
        ("history", "Trace history", "When did POST retries stop?", "Follow a change back through earlier commits.", "history"),
        ("comparison", "Compare releases", "What changed about POST timeout retries?", "See what changed between two revisions.", "compare_arrows"),
    ]
    for col, (view, title, question, hint, icon) in zip(st.columns(3), tasks):
        with col.container(key="panel_" + view):
            st.markdown(f"**:material/{icon}:  {title}**")
            st.write(question if demo else hint)
            st.button("Try example" if demo else "Open " + view, key="start_" + view,
                      on_click=go, args=("Investigate", (view, question if demo else "")),
                      use_container_width=True, type="primary" if view == "snapshot" else "secondary")
    if demo:
        st.caption("These examples fill in the question and release for you. Select Find evidence to run the search.")
    with st.container(key="panel_refs"):
        st.subheader("Available revisions")
        st.caption("A branch can move. Each commit ID identifies the exact code currently indexed.")
        st.dataframe([{"Revision": ref.split("/", 2)[-1], "Type": "Tag" if ref.startswith("refs/tags/") else "Branch",
                       "Commit": commit[:12]} for ref, commit in detail["refs"].items()],
                     hide_index=True)


def request(token, method, route, data=None):
    url = os.environ.get("INTELLIREPO_API_URL", "http://127.0.0.1:8000").rstrip("/")
    try:
        response = httpx.request(method, f"{url}{route}", headers={"Authorization": f"Bearer {token}"},
                                 json=data, timeout=75, trust_env=False)
        if response.status_code == 401:
            if "access_token" in st.session_state:
                st.session_state.clear()
                st.session_state["signed_out"] = True
                st.rerun()
            st.error("Invalid access token. Check the token and try again.")
            return None
        if response.is_error:
            if response.status_code == 429:
                st.warning("Too many requests. Wait a minute and try again.")
            else:
                st.error(response.json().get("detail", "Request failed"))
            return None
        return response.json() if response.content else {}
    except (httpx.HTTPError, ValueError):
        st.error("The IntelliRepo API is unavailable.")
        return None


def evidence_label(item):
    location = f":{item['start']}–{item['end']}" if item.get("start") is not None else ""
    kind = {"test": "Test", "diff": "Change", "python": "Source", "markdown": "Documentation"}.get(item.get("kind"), "File")
    return f"{item['id']} · {item['path']}{location} · {kind} ({item['side']})"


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
    st.markdown(f"**Matching passages and changes ({len(result['evidence'])})**")
    st.caption("Choose a citation such as E1 to check the exact source lines or change behind it.")
    if not result["evidence"]:
        st.info("No evidence matched this revision scope.")
        render_metadata(result)
        return {}
    items = {item["id"]: item for item in result["evidence"]}
    selected = st.radio("Passage or change", options=list(items),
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
    render_metadata(result)
    return items


def render_metadata(result):
    with st.expander("Pinned revisions"):
        st.caption("Each revision is locked to the commit shown below, even if the branch moves.")
        for revision in result["revisions"]:
            st.code(f"{revision['label']}  {revision['requested']}\n{revision['commit']}", language=None)
    if result.get("trace"):
        with st.expander(f"Retrieval run · {result['strategy']}"):
            st.json(result["trace"])


def query_tab(token, route, detail):
    refs = list(detail["refs"])
    if not refs:
        st.info("Open Index to check when the first searchable snapshot will be ready.")
        st.button("Check indexing", on_click=go, args=("Index",))
        return
    example = st.session_state.get("example")
    previous = st.session_state.get("query_result", ({},))[0]
    default_view, prompt = example or (previous.get("view", "snapshot"), previous.get("question", ""))
    modes = {"snapshot": "Inspect the code at one branch or tag.",
             "history": "Follow changes leading up to the selected revision.",
             "comparison": "Compare two versions and inspect the changes between them."}
    with st.container(key="panel_search"):
        st.subheader("1 · Choose what to search")
        view = st.radio("View", list(modes), index=list(modes).index(default_view),
                        horizontal=True, format_func=str.capitalize, label_visibility="collapsed")
        st.caption(modes[view])
        def pick(label, column, field, index):
            ref = previous.get(field)
            if example and prompt:
                ref = "refs/tags/" + ("v1.0" if view == "comparison" and field == "revision" else "v1.1")
            return column.selectbox(label, refs, index=refs.index(ref) if ref in refs else min(index, len(refs)-1),
                                    format_func=lambda value: value.removeprefix("refs/heads/").removeprefix("refs/tags/"))

        left, right = st.columns(2) if view != "snapshot" else (st, None)
        revision = pick("Before revision" if view == "comparison" else "Revision", left, "revision", 0)
        other = pick("After revision", right, "other", 1) if view == "comparison" else None
        ancestry = "reachable"
        if view == "history":
            ancestry = right.selectbox("Ancestry", ("reachable", "first-parent"),
                                       index=int(previous.get("ancestry") == "first-parent"),
                                       format_func={"reachable": "Include merged branches",
                                                    "first-parent": "Mainline only"}.get)
        strategies = detail.get("retrieval_strategies") or ["R0"]
        strategy = strategies[0]
        if len(strategies) > 1:
            st.caption("Keyword search matches names. Semantic search finds related meanings. Reranking sorts the shortlist again.")
            strategy = st.selectbox("Retrieval", strategies, format_func=lambda key: f"{key} · {STRATEGIES[key]}",
                                    index=strategies.index(previous["strategy"]) if previous.get("strategy") in strategies else 0)
        else:
            st.caption("Keyword search · Use names from the code, such as a function, file or error message.")
    with st.form("question_form"):
        st.subheader("2 · Ask a question")
        question = st.text_input("Question", value=prompt, placeholder="Where is the retry policy implemented?",
                                 label_visibility="collapsed", max_chars=4000)
        submitted = st.form_submit_button("Find evidence", type="primary")
    scope = {"revision": revision, "other": other, "view": view, "ancestry": ancestry,
             "question": question.strip(), "snapshot": detail["published_snapshot"], "strategy": strategy}
    if submitted:
        st.session_state.pop("query_result", None)
        if not question.strip():
            st.warning("Enter a question or a symbol to search for.")
            return
        if revision == other:
            st.warning("Choose two different revisions to compare.")
            return
        with st.spinner("Searching the selected revisions…"):
            result = request(token, "POST", route + "/search", scope)
        if result is not None:
            st.session_state.pop("example", None)
            st.session_state["query_result"] = (scope, result)
    if "query_result" not in st.session_state:
        return
    searched, result = st.session_state["query_result"]
    if searched != scope:
        st.info("Your search settings changed. Select Find evidence to update the results.")
        return
    st.divider()
    st.subheader("3 · Review the evidence")
    st.text(searched["question"])
    st.caption(f"{view.capitalize()} · {revision}" + (f" → {other}" if other else "") +
               f" · {STRATEGIES[strategy]} · Snapshot #{scope['snapshot']}")
    if result.get("saved_id"):
        st.success(f"Response #{result['saved_id']} is available in Saved.")

    def open_item(evidence_id):
        body = {**scope, "evidence_id": evidence_id}
        trace = result.get("trace")
        if trace:
            body["run_key"] = trace["run_key"]
        return request(token, "POST", route + "/evidence", body)

    items = render_result(result, open_item)
    if items:
        with st.expander("Generate or save"):
            st.caption("To keep this evidence without a model, choose Search only, select Save response and press Run. Local generation needs a configured model.")
            mode = st.selectbox("Inference", ("search", "local", "external"),
                                format_func={"search": "Search only", "local": "Local model", "external": "External provider"}.get)
            save = st.checkbox("Save response")
            body = {**scope, "mode": mode, "save": save}
            if mode == "external":
                st.warning("Your question and approved passages will be sent to the configured external provider.")
                if result.get("trace"):
                    body["run_key"] = result["trace"]["run_key"]
                st.caption("Choose which passages to send to the configured provider.")
                body["evidence_ids"] = st.multiselect("Approved passages", list(items),
                                                     format_func=lambda key: evidence_label(items[key]))
                patterns = st.text_area("Exclude paths", placeholder="One glob per line")
                literals = st.text_input("Redact additional text", type="password")
                body["excluded_paths"] = [pattern.strip() for pattern in patterns.splitlines() if pattern.strip()]
                body["redact_literals"] = [literals] if literals else []
            if st.button("Run", key="generate", disabled=mode == "external" and not body["evidence_ids"]):
                generated = request(token, "POST", route + "/ask", body)
                if generated:
                    st.session_state["query_result"] = (scope, generated)
                    st.rerun()


def index_tab(token, route, detail):
    left, right = st.columns(2)
    left.metric("Published snapshot", detail["published_snapshot"] or "Pending")
    right.metric("Indexed files", detail["coverage"].get("source_occurrences", 0))
    st.caption("Indexed files counts each version of a file separately across the indexed revisions.")
    if detail["can_manage"]:
        st.subheader("Update the index")
        st.caption("Preview the scope first. Queue indexing asks the worker to build a new snapshot.")
        preview, queue = st.columns(2)
        if preview.button("Preview scope"):
            result = request(token, "GET", route + "/plan")
            if result:
                st.json(result)
        if queue.button("Queue indexing", type="primary"):
            queued = request(token, "POST", route + "/jobs")
            if queued:
                st.success(f"Job {queued['id']} queued.")
    st.subheader("Indexing activity")
    st.button("Refresh status", icon=":material/refresh:")
    jobs = request(token, "GET", route + "/jobs")
    if jobs is None:
        return
    if jobs:
        states = {job["id"]: job["state"] for job in jobs}
        selected = st.selectbox("Index job", list(states),
                                format_func=lambda number: f"#{number} · {states[number].capitalize()}")
        job = request(token, "GET", f"{route}/jobs/{selected}")
        if job:
            st.write({"published": "Published · This build completed successfully.",
                      "queued": "Queued · Waiting for a worker.",
                      "running": "Running · Building the searchable snapshot.",
                      "failed": "Failed · Check the error before trying again."}[job["state"]])
            if job.get("error"):
                st.text(job["error"])
            with st.expander("Job details"):
                st.json(job.get("coverage") or job["plan"])
    else:
        st.info("No indexing jobs yet.")
    if detail["coverage"]:
        with st.expander("Published coverage"):
            st.json(detail["coverage"])


def saved_tab(token, route):
    saved = request(token, "GET", route + "/saved")
    if saved is None:
        return
    if not saved:
        st.info("No saved responses yet. After a search, open Generate or save, select Save response and press Run.")
        st.button("Start investigating", on_click=go, args=("Investigate",), type="primary")
        return
    labels = {item["id"]: f"#{item['id']} · {item['question']} · {item['created_at'][:10]}" for item in saved}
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
    st.subheader("1 · Choose an experiment")
    st.caption("The embedding model finds related passages. The reranker reorders candidates before the answer is written.")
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
    rows = tables[category]
    best = max(rows, key=lambda row: row["recall_at_5"])
    st.subheader("2 · Compare search methods")
    a, b, c = st.columns(3)
    a.metric("Questions", best["n"])
    b.metric("Highest Recall@5", f"{best['recall_at_5']:.1%}")
    c.metric("Fastest median", f"{min(row['median_ms'] for row in rows):.1f} ms")
    st.caption("Recall@5 measures how much required evidence appeared in the first five results. Higher is better.")
    with st.expander("How to read the scores and search methods"):
        st.write("MRR rewards an early first match. nDCG@10 rewards relevant results near the top. Both are better when higher.")
        st.write("Median and p95 are the typical and slower search times in milliseconds. Lower is faster. Scope violations and invalid references should both be zero.")
        for code, description in STRATEGIES.items():
            st.markdown(f"**{code}** · {description}")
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
    st.subheader("3 · Inspect one question")
    st.caption("Each column shows the first rank where a required evidence group appeared. Miss means the method did not find it.")
    selected = st.selectbox("Inspect case", list(cases), format_func=lambda key: cases[key]["question"])
    case = cases[selected]
    scope = report["scopes"][case["scope"]]
    st.caption(f"{scope['repository']} · {scope['view']} · {scope['revision']}" +
               (f" → {scope['other']}" if scope["other"] else ""))
    runs = {row["strategy"]: row for row in report["runs"] if row["case"] == selected}
    st.dataframe([{"Run": key, **{f"Evidence group {i}": str(rank or "Miss")
                                  for i, rank in enumerate(runs[key]["ranks"], 1)}}
                  for key in sorted(runs)], hide_index=True)
    strategy = st.selectbox("Inspect packet", sorted(runs), format_func=lambda code: f"{code} · {STRATEGIES[code]}",
                            help="A packet is the ordered set of source locations returned by one search method.")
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
    st.subheader("4 · Answer pilot")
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


def sign_in():
    """Validate credentials before rendering any repository controls."""
    with st.columns([1, 6, 1])[1]:
        st.html(BRAND)
        hero("Code investigation", "Explore code across time", "Search a repository, compare releases and verify answers against the original source.")
        with st.form("sign_in", clear_on_submit=True):
            st.subheader("Sign in to your workspace")
            if st.session_state.pop("signed_out", False):
                st.warning("Your token is no longer valid. Sign in again.")
            st.caption("Use the token from your operator. For the demo, copy the value of `INTELLIREPO_DEMO_TOKEN` from `.env`.")
            token = st.text_input("Workspace access token", type="password").strip()
            submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
            if submitted:
                if not token:
                    st.error("Enter your workspace access token.")
                elif request(token, "GET", "/repositories") is not None:
                    st.session_state["access_token"] = token
                    st.rerun()


def main():
    st.set_page_config(page_title="IntelliRepo", page_icon=":material/account_tree:", layout="wide")
    st.markdown(STYLE, unsafe_allow_html=True)
    token = st.session_state.get("access_token")
    if not token:
        sign_in()
        return
    with st.sidebar:
        st.html(BRAND)
    repositories = request(token, "GET", "/repositories")
    if not repositories:
        st.session_state.pop("query_result", None)
        st.session_state.pop("saved_selection", None)
        if repositories is not None:
            st.info("This account has no connected repositories. Ask your operator to grant access.")
        st.sidebar.button("Sign out", on_click=st.session_state.clear)
        return
    with st.sidebar:
        name = st.selectbox("Repository", [row["name"] for row in repositories])
        if st.session_state.get("workspace_scope") != name:
            st.session_state["workspace_scope"] = name
            for key in ("query_result", "saved_selection", "page", "example"):
                st.session_state.pop(key, None)
        st.divider()
        st.html('<div class="ir-kicker">Workspace</div>')
        area = st.radio("Workspace", list(PAGES), key="page", label_visibility="collapsed",
                        format_func=lambda page: f":material/{PAGES[page]}:  {page}")
        st.divider()
        st.caption("Start with Investigate to search code. Open Index to check which revisions are ready.")
        st.button("Sign out", icon=":material/logout:", on_click=st.session_state.clear, use_container_width=True)
    route = f"/repositories/{name}"
    detail = request(token, "GET", route)
    if detail is None:
        st.session_state.pop("query_result", None)
        st.session_state.pop("saved_selection", None)
        return
    if area == "Overview":
        overview(detail)
        return
    st.html('<div class="ir-kicker">Published benchmark</div>' if area == "Evaluation"
            else '<div class="ir-kicker">Repository workspace</div>')
    st.title(area)
    st.caption({"Investigate": "Search a revision, open the source and check what supports each answer.",
                "Index": "An index is a searchable copy of selected Git revisions. A refresh keeps the last successful copy available.",
                "Evaluation": "Compare recorded experiments on public code. These filters never change your live search settings.",
                "Saved": "Revisit your last 50 saved responses for this repository, including the exact commits you searched."}[area])
    if area == "Investigate":
        query_tab(token, route, detail)
    elif area == "Index":
        index_tab(token, route, detail)
    elif area == "Evaluation":
        evaluation_tab(token, route)
    else:
        saved_tab(token, route)


main()
