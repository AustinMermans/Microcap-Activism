"""RawItem -> Extraction via Claude structured output.

Claude reads the stored raw text and judges it. It does not supply the ticker,
CIK, cap or date; those come from the RawItem and UniverseRow.
"""

from __future__ import annotations

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import Candidate, Extraction, RawItem, UniverseRow
from src_capstone.state import stub_hit
from src_capstone.store import audit

# PLACEHOLDER. The real prompt must demand exact spans (no paraphrase, no ellipses),
# list the GrievanceCategory values, and define specificity 1-5 with anchors.
EXTRACTION_PROMPT = "TODO: extraction prompt for {ticker} ({issuer_name})."

EXTRACTION_SCHEMA = Extraction.model_json_schema()


def extract(raw: RawItem, row: UniverseRow, clients: Clients, cfg: RunConfig) -> Extraction:
    """One Claude call (``cfg.claude_extract_model``) returning an ``Extraction``. STUB."""
    raise NotImplementedError("extract.extract")


def extract_node(state: dict, *, ctx) -> dict:
    items = {i.item_id: i for i in state.get("stored_items", [])}
    rows = {r.cik: r for r in state.get("universe", [])}
    candidates: list[Candidate] = []
    errors: list[str] = []
    for res in state.get("resolved", []):
        raw, row = items[res.item_id], rows[res.cik]
        try:
            ex = extract(raw, row, ctx.clients, ctx.cfg)
        except NotImplementedError as exc:
            return {"candidates": [], "stubbed": [stub_hit("extract", exc)]}
        except Exception as exc:
            errors.append(f"extract[{res.item_id}]: {type(exc).__name__}: {exc}")
            continue
        audit("extract.result", ctx.run_id, item_id=raw.item_id, ticker=row.ticker)
        candidates.append(Candidate(raw=raw, row=row, extraction=ex))
    return {"candidates": candidates, "errors": errors}
