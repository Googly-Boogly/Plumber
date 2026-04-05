"""
Plumber — Chat page

A simple chat UI that sends questions to the RAG API and displays
answers with per-message metadata (model, cost, latency, cache, sources).
"""

import os
import uuid

import httpx
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000")

st.set_page_config(
    page_title="Plumber · Chat",
    page_icon="💬",
    layout="centered",
)

# ── Session state ─────────────────────────────────────────────────────────────

if "messages" not in st.session_state:
    st.session_state.messages = []      # list of {role, content, meta}

if "session_id" not in st.session_state:
    st.session_state.session_id = f"chat-{uuid.uuid4().hex[:8]}"

# ── Sidebar ───────────────────────────────────────────────────────────────────

st.sidebar.title("💬 Chat")
st.sidebar.caption(f"Session: `{st.session_state.session_id}`")
st.sidebar.divider()

top_k = st.sidebar.slider("KB chunks retrieved (top_k)", min_value=1, max_value=10, value=3)

if st.sidebar.button("🗑️ Clear conversation"):
    st.session_state.messages = []
    st.session_state.session_id = f"chat-{uuid.uuid4().hex[:8]}"
    st.rerun()

st.sidebar.divider()
st.sidebar.caption(f"API: `{API_URL}`")

# ── Page ──────────────────────────────────────────────────────────────────────

st.title("💬 Ask Plumber")
st.caption("Answers come from the internal knowledge base via RAG. Only information in the KB will be answered.")

# Render conversation history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant" and msg.get("meta"):
            meta = msg["meta"]
            cols = st.columns(4)
            cols[0].caption(f"**Model:** {meta['model']}")
            cols[1].caption(f"**Latency:** {meta['latency_ms']} ms")
            cols[2].caption(f"**Cost:** ${meta['cost_usd']:.6f}" if not meta['from_cache'] else "**Cost:** $0 (cached)")
            cols[3].caption(f"**Cache:** {'hit' if meta['from_cache'] else 'miss'}")

            if meta.get("sources"):
                with st.expander("Sources", expanded=False):
                    for s in meta["sources"]:
                        st.markdown(
                            f"- **{s.get('category', 'KB')}** — {s['question']} "
                            f"*(score: {s['score']:.3f})*"
                        )

# ── Input ─────────────────────────────────────────────────────────────────────

if question := st.chat_input("Ask a question about company policy..."):
    # Show user message immediately
    st.session_state.messages.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)

    # Call API
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                resp = httpx.post(
                    f"{API_URL}/ask",
                    json={
                        "question": question,
                        "session_id": st.session_state.session_id,
                        "top_k": top_k,
                    },
                    timeout=60.0,
                )
                resp.raise_for_status()
                data = resp.json()

                answer = data["answer"]
                meta = {
                    "model":       data["model"],
                    "latency_ms":  data["latency_ms"],
                    "cost_usd":    data["cost_usd"],
                    "from_cache":  data["from_cache"],
                    "retry_count": data["retry_count"],
                    "sources":     data.get("sources", []),
                }

                st.markdown(answer)
                cols = st.columns(4)
                cols[0].caption(f"**Model:** {meta['model']}")
                cols[1].caption(f"**Latency:** {meta['latency_ms']} ms")
                cols[2].caption(f"**Cost:** ${meta['cost_usd']:.6f}" if not meta['from_cache'] else "**Cost:** $0 (cached)")
                cols[3].caption(f"**Cache:** {'hit' if meta['from_cache'] else 'miss'}")

                if meta["sources"]:
                    with st.expander("Sources", expanded=False):
                        for s in meta["sources"]:
                            st.markdown(
                                f"- **{s.get('category', 'KB')}** — {s['question']} "
                                f"*(score: {s['score']:.3f})*"
                            )

                st.session_state.messages.append({
                    "role": "assistant",
                    "content": answer,
                    "meta": meta,
                })

            except httpx.HTTPStatusError as exc:
                error = f"API error {exc.response.status_code}: {exc.response.text}"
                st.error(error)
                st.session_state.messages.append({"role": "assistant", "content": error, "meta": None})

            except httpx.RequestError as exc:
                error = f"Could not reach API at `{API_URL}`: {exc}"
                st.error(error)
                st.session_state.messages.append({"role": "assistant", "content": error, "meta": None})
