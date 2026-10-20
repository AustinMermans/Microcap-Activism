"""SEC EDGAR: shareholder-authored filings (e.g. PX14A6G exempt solicitations,
SC 13D letters, DEFA14A from dissidents) for each CIK in the batch."""

from __future__ import annotations

from src_capstone.clients import Clients
from src_capstone.config import RunConfig
from src_capstone.schema import RawItem, UniverseRow


class EdgarCollector:
    """Pure HTTP against EDGAR with ``settings.sec_user_agent``; no model involved."""

    name = "edgar"

    def collect(
        self,
        universe_batch: list[UniverseRow],
        cfg: RunConfig,
        clients: Clients,
        *,
        run_id: str,
    ) -> list[RawItem]:
        # Planned: per CIK, read submissions JSON, filter form types and filing date
        # within lookback, fetch the primary document text.
        raise NotImplementedError("collectors.edgar")
