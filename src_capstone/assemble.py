"""Build Leads from verified candidates. Pure code: every field comes from stored data.

``author_posts_on_ticker`` and ``corroborating_authors`` are counted here across
the run, so persistence and breadth are measured, not guessed.
"""

from __future__ import annotations

from collections import defaultdict

from src_capstone.schema import Candidate, Lead, RawItem, ResolvedItem, Verification

_CONTACT = {
    "x": "X profile (public DM/reply)",
    "reddit": "Reddit user message",
    "web": "Board profile",
    "edgar": "Filer contact in filing",
}


def _author_key(raw: RawItem) -> tuple[str, str] | None:
    return (raw.venue, raw.author_handle.lower()) if raw.author_handle else None


def posts_per_author_ticker(
    items: list[RawItem], resolved: list[ResolvedItem]
) -> dict[tuple[str, str, str], int]:
    """(venue, handle, ticker) -> number of distinct stored posts."""
    by_id = {i.item_id: i for i in items}
    seen: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for res in resolved:
        raw = by_id.get(res.item_id)
        key = _author_key(raw) if raw else None
        if key:
            seen[(*key, res.ticker)].add(res.item_id)
    return {k: len(v) for k, v in seen.items()}


def authors_per_ticker(candidates: list[Candidate]) -> dict[str, set[tuple[str, str]]]:
    out: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for cand in candidates:
        key = _author_key(cand.raw)
        if key:
            out[cand.row.ticker].add(key)
    return out


def build_leads(
    gated: list[Candidate],
    verifications: dict[str, Verification],
    items: list[RawItem],
    resolved: list[ResolvedItem],
) -> list[Lead]:
    """One Lead per verified, gated candidate (any verification status)."""
    posts = posts_per_author_ticker(items, resolved)
    authors = authors_per_ticker(gated)
    leads: list[Lead] = []
    for cand in gated:
        raw, row, ex = cand.raw, cand.row, cand.extraction
        key = _author_key(raw)
        status = verifications.get(raw.item_id)
        if key is None or status is None or raw.post_date is None:
            continue
        leads.append(
            Lead(
                lead_id=Lead.make_id(raw.venue, key[1], raw.url),
                handle=raw.author_handle,
                profile_url=raw.author_profile_url,
                venue=raw.venue,
                ticker=row.ticker,
                issuer_name=row.issuer_name,
                cik=row.cik,
                market_cap_usd=row.market_cap_usd,
                market_cap_asof=row.market_cap_asof,
                post_url=raw.url,
                post_date=raw.post_date,
                retrieved_at=raw.retrieved_at,
                quote_verbatim=ex.quote_verbatim,
                holding_claim=ex.holding_claim,
                holding_quote=ex.holding_quote,
                grievance_target=ex.grievance_target,
                grievance_category=ex.grievance_category,
                grievance_summary=ex.grievance_summary,
                specificity=ex.specificity,
                escalation=ex.escalation,
                author_posts_on_ticker=posts.get((*key, row.ticker), 1),
                promoter_flag=ex.promoter_flag,
                corroborating_authors=len(authors[row.ticker] - {key}),
                verification=status,
                contact_route=_CONTACT.get(raw.venue),
            )
        )
    return leads
