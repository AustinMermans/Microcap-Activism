"""Independent verification of gated candidates.

The verifier is a separate Claude call (``cfg.claude_verify_model``) that
re-fetches ``post_url`` with web_fetch and judges, without seeing the extractor's
reasoning, whether the live page still supports the quote and grievance. Code then
re-runs ``quote_in_raw_text`` against the re-fetched text.
"""

from __future__ import annotations

from typing import Protocol

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import Candidate, Verification
from src_capstone.state import stub_hit
from src_capstone.store import audit

VERIFIER_PROMPT = "TODO: independent verifier prompt."


class Verifier(Protocol):
    def verify(self, candidate: Candidate, clients: Clients, cfg: RunConfig) -> Verification:
        """confirmed | weakened | refuted | inaccessible."""
        ...


class ClaudeVerifier:
    def verify(self, candidate: Candidate, clients: Clients, cfg: RunConfig) -> Verification:
        raise NotImplementedError("verify.ClaudeVerifier")


def verify_node(state: dict, *, ctx, verifier: Verifier | None = None) -> dict:
    verifier = verifier or ClaudeVerifier()
    results: dict[str, Verification] = {}
    errors: list[str] = []
    for cand in state.get("gated", []):
        item_id = cand.raw.item_id
        try:
            results[item_id] = verifier.verify(cand, ctx.clients, ctx.cfg)
        except NotImplementedError as exc:
            return {"verifications": {}, "stubbed": [stub_hit("verify", exc)]}
        except Exception as exc:  # unreachable page/API failure: never "confirmed"
            results[item_id] = "inaccessible"
            errors.append(f"verify[{item_id}]: {type(exc).__name__}: {exc}")
        audit("verify.result", ctx.run_id, item_id=item_id, result=results[item_id])
    return {"verifications": results, "errors": errors}
