"""
Plumber — Cost & Observability Dashboard (Streamlit)

Reads directly from Postgres.  Refresh in the sidebar to pull latest data.

Sections:
  1. Summary metrics row
  2. Calls + cost over time (last 24h)
  3. Cost breakdown by model
  4. Latency distribution
  5. Recent call log
  6. Eval run history
"""

import os
import json
import psycopg2
import psycopg2.extras
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://plumber:plumber@localhost:5432/plumber"
)

st.set_page_config(
    page_title="Plumber · LLM Observability",
    page_icon="🔧",
    layout="wide",
)


@st.cache_resource
def get_conn():
    return psycopg2.connect(DATABASE_URL)


def query(sql: str, params=None) -> pd.DataFrame:
    conn = get_conn()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
        return pd.DataFrame([dict(r) for r in rows])
    except Exception:
        conn.rollback()
        raise


# ── Sidebar ───────────────────────────────────────────────────────────────────
st.sidebar.title("🔧 Plumber")
st.sidebar.caption("LLM Observability Dashboard")
if st.sidebar.button("↻ Refresh data"):
    st.cache_data.clear()
    st.rerun()

time_window = st.sidebar.selectbox(
    "Time window", ["Last 1h", "Last 6h", "Last 24h", "Last 7d", "All time"],
    index=2,
)
_window_map = {
    "Last 1h": "1 hour",
    "Last 6h": "6 hours",
    "Last 24h": "24 hours",
    "Last 7d": "7 days",
    "All time": "100 years",
}
interval = _window_map[time_window]

# ── Page title ─────────────────────────────────────────────────────────────────
st.title("🔧 Plumber — LLM Observability")
st.caption(f"Showing data for: {time_window}")

# ─────────────────────────────────────────────────────────────────────────────
# 1. Summary metrics
# ─────────────────────────────────────────────────────────────────────────────
try:
    summary = query(
        f"""
        SELECT
            COUNT(*)                                                        AS total_calls,
            COUNT(*) FILTER (WHERE status = 'success')                      AS successful,
            COUNT(*) FILTER (WHERE status IN ('error','timeout'))            AS failures,
            COUNT(*) FILTER (WHERE status = 'cached')                       AS cache_hits,
            ROUND(AVG(latency_ms) FILTER (WHERE status IN ('success','error')))
                                                                             AS avg_latency_ms,
            PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms)
                FILTER (WHERE status IN ('success','error'))                 AS p95_latency_ms,
            COALESCE(ROUND(SUM(estimated_cost_usd)::numeric, 6), 0)         AS total_cost_usd,
            SUM(total_tokens)                                                AS total_tokens
        FROM llm_calls
        WHERE timestamp > NOW() - INTERVAL '{interval}'
        """
    ).iloc[0]

    col1, col2, col3, col4, col5 = st.columns(5)
    total = int(summary["total_calls"] or 0)
    cache = int(summary["cache_hits"] or 0)

    col1.metric("Total Calls",     f"{total:,}")
    col2.metric("Total Cost",      f"${float(summary['total_cost_usd'] or 0):.4f}")
    col3.metric("Avg Latency",     f"{int(summary['avg_latency_ms'] or 0):,} ms")
    col4.metric("p95 Latency",     f"{int(summary['p95_latency_ms'] or 0):,} ms")

    error_rate = int(summary["failures"] or 0) / max(total, 1)
    cache_rate = cache / max(total, 1)
    col5.metric("Cache Hit Rate",  f"{cache_rate:.0%}")

    # Second row
    col6, col7, col8 = st.columns(3)
    col6.metric("Failures",        f"{int(summary['failures'] or 0):,}")
    col7.metric("Total Tokens",    f"{int(summary['total_tokens'] or 0):,}")
    col8.metric("Error Rate",      f"{error_rate:.1%}")

except Exception as exc:
    st.error(f"Could not load summary metrics: {exc}")

st.divider()

# ─────────────────────────────────────────────────────────────────────────────
# 2. Calls + cost over time
# ─────────────────────────────────────────────────────────────────────────────
st.subheader("Calls & Cost Over Time")

try:
    ts_df = query(
        f"""
        SELECT date_trunc('hour', timestamp) AS hour,
               COUNT(*)                       AS calls,
               ROUND(SUM(estimated_cost_usd)::numeric, 6) AS cost_usd,
               COUNT(*) FILTER (WHERE status IN ('error','timeout')) AS errors
        FROM llm_calls
        WHERE timestamp > NOW() - INTERVAL '{interval}'
        GROUP BY 1
        ORDER BY 1
        """
    )
    if not ts_df.empty:
        ts_df["hour"] = pd.to_datetime(ts_df["hour"])
        fig = go.Figure()
        fig.add_bar(x=ts_df["hour"], y=ts_df["calls"],   name="Calls",  yaxis="y")
        fig.add_scatter(x=ts_df["hour"], y=ts_df["cost_usd"],
                        name="Cost ($)", yaxis="y2", mode="lines+markers",
                        line=dict(color="orange"))
        fig.update_layout(
            yaxis=dict(title="Calls"),
            yaxis2=dict(title="Cost (USD)", overlaying="y", side="right"),
            legend=dict(orientation="h"),
            height=300,
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No data in this time window yet.")
except Exception as exc:
    st.error(f"Time series error: {exc}")

# ─────────────────────────────────────────────────────────────────────────────
# 3. Cost by model + 4. Latency distribution
# ─────────────────────────────────────────────────────────────────────────────
col_a, col_b = st.columns(2)

with col_a:
    st.subheader("Cost by Model")
    try:
        model_df = query(
            f"""
            SELECT model,
                   COUNT(*)                                              AS calls,
                   ROUND(SUM(estimated_cost_usd)::numeric, 6)           AS cost_usd
            FROM llm_calls
            WHERE timestamp > NOW() - INTERVAL '{interval}'
            GROUP BY model
            ORDER BY cost_usd DESC NULLS LAST
            """
        )
        if not model_df.empty:
            fig2 = px.bar(model_df, x="model", y="cost_usd",
                          color="model", text="calls",
                          labels={"cost_usd": "Cost (USD)", "model": "Model"})
            fig2.update_layout(showlegend=False, height=300)
            st.plotly_chart(fig2, use_container_width=True)
        else:
            st.info("No calls yet.")
    except Exception as exc:
        st.error(str(exc))

with col_b:
    st.subheader("Latency Distribution")
    try:
        lat_df = query(
            f"""
            SELECT latency_ms
            FROM llm_calls
            WHERE status IN ('success','error')
              AND latency_ms IS NOT NULL
              AND timestamp > NOW() - INTERVAL '{interval}'
            """
        )
        if not lat_df.empty:
            fig3 = px.histogram(lat_df, x="latency_ms", nbins=30,
                                labels={"latency_ms": "Latency (ms)"},
                                color_discrete_sequence=["steelblue"])
            fig3.update_layout(height=300)
            st.plotly_chart(fig3, use_container_width=True)
        else:
            st.info("No latency data yet.")
    except Exception as exc:
        st.error(str(exc))

st.divider()

# ─────────────────────────────────────────────────────────────────────────────
# 5. Recent calls
# ─────────────────────────────────────────────────────────────────────────────
st.subheader("Recent Calls")
try:
    log_df = query(
        """
        SELECT timestamp,
               model,
               status,
               latency_ms,
               input_tokens,
               output_tokens,
               ROUND(estimated_cost_usd::numeric, 8)    AS cost_usd,
               retry_count,
               left(user_input, 80)                     AS question,
               left(assistant_output, 100)               AS answer_preview,
               error_message
        FROM llm_calls
        ORDER BY timestamp DESC
        LIMIT 100
        """
    )
    if not log_df.empty:
        log_df["timestamp"] = pd.to_datetime(log_df["timestamp"]).dt.strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        st.dataframe(log_df, use_container_width=True, height=350)
    else:
        st.info("No calls logged yet. Try POST /ask first.")
except Exception as exc:
    st.error(str(exc))

st.divider()

# ─────────────────────────────────────────────────────────────────────────────
# 6. Eval run history
# ─────────────────────────────────────────────────────────────────────────────
st.subheader("Eval Run History")
try:
    eval_df = query(
        """
        SELECT timestamp, run_name, model,
               total_cases, passed, failed,
               ROUND(pass_rate * 100, 1) AS pass_rate_pct
        FROM eval_runs
        ORDER BY timestamp DESC
        LIMIT 20
        """
    )
    if not eval_df.empty:
        eval_df["timestamp"] = pd.to_datetime(eval_df["timestamp"]).dt.strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        st.dataframe(eval_df, use_container_width=True)

        # Drill-down into a specific run
        run_names = eval_df["run_name"].tolist()
        selected = st.selectbox("Drill into run:", run_names)
        if selected:
            detail = query(
                "SELECT results FROM eval_runs WHERE run_name = %s ORDER BY timestamp DESC LIMIT 1",
                (selected,),
            )
            if not detail.empty:
                results_json = detail.iloc[0]["results"]
                if isinstance(results_json, str):
                    results_json = json.loads(results_json)
                detail_df = pd.DataFrame(results_json)
                st.dataframe(detail_df, use_container_width=True)
    else:
        st.info("No eval runs yet. Try POST /evals/run first.")
except Exception as exc:
    st.error(str(exc))
