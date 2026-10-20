"""One-button UI for the dissent-lead sweep.

Keys are typed into password fields, wrapped in ``Keys`` and passed to
``run_sweep``. They are not written to os.environ, disk or logs.
"""

from __future__ import annotations

import streamlit as st

from src_capstone.config import RunConfig
from src_capstone.graph import STAGES, run_sweep
from src_capstone.keys import Keys

st.set_page_config(page_title="Microcap dissent leads", layout="wide")
st.title("Microcap dissent leads")
st.caption("Shareholders publicly saying: I own X, and the board has a problem because Y.")

with st.sidebar:
    st.header("API keys")
    anthropic_key = st.text_input("Anthropic API key", type="password")
    xai_key = st.text_input("xAI API key", type="password")
    st.header("Settings")
    lookback = st.number_input("Lookback (days)", min_value=1, max_value=365, value=90)
    max_leads = st.number_input("Max leads", min_value=1, max_value=500, value=100)

keys = Keys(anthropic=anthropic_key or None, xai=xai_key or None)
if not keys.complete():
    st.info(f"Enter keys to enable the run: {', '.join(keys.missing())}.")

if st.button("Run sweep", type="primary", disabled=not keys.complete()):
    cfg = RunConfig(lookback_days=int(lookback), max_leads=int(max_leads))
    bar = st.progress(0.0, text="Starting...")

    def on_progress(stage: str, frac: float) -> None:
        bar.progress(min(frac, 1.0), text=f"{stage} ({STAGES.index(stage) + 1}/{len(STAGES)})")

    df = run_sweep(keys, cfg, on_progress=on_progress)
    bar.progress(1.0, text="Done")

    if df.attrs.get("stubbed"):
        st.warning(
            "Pipeline stubbed: these stages are not implemented yet, so results are empty.\n\n"
            + "\n".join(f"- {s}" for s in df.attrs["stubbed"])
        )
    for err in df.attrs.get("errors", []):
        st.error(err)

    st.caption(f"Run `{df.attrs.get('run_id')}`: {len(df)} confirmed leads")
    st.dataframe(df, width="stretch", hide_index=True)
    st.download_button(
        "Download CSV",
        df.to_csv(index=False).encode("utf-8"),
        file_name=f"leads_{df.attrs.get('run_id')}.csv",
        mime="text/csv",
    )
