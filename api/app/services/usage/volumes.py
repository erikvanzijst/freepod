"""Persistent volume sizes, read from Prometheus, as a usage source.

The volume size exporter in each environment's namespace (`daemons/volume-exporter/`)
lists that environment's Ceph pool through the Ceph dashboard and publishes
`caelus_volume_bytes{pv, claim, claim_namespace}` for every claimed volume, mounted or
not and zeros included, and `caelus_volume_exporter_volumes` once a listing has
succeeded. A window's byte-hours are a volume's average over the window times the
window's length.

Attribution is the claim's namespace, confirmed against the `deployment` table a chunk
at a time. Platform namespaces hold no deployment and drop out. A deployment's power
state is not consulted, so a stopped deployment's volumes keep accruing.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta
from decimal import Decimal
import logging

from sqlalchemy import text
from sqlmodel import Session

from app.config import CaelusSettings
from app.models.usage import SubjectKind
from app.services.usage.batching import batched
from app.services.usage.ledger import Observation
from app.services.usage.prometheus import PrometheusClient, PrometheusException
from app.services.usage.subjects import SubjectSpec

logger = logging.getLogger(__name__)

# Published by daemons/volume-exporter.
SIZE_SERIES = "caelus_volume_bytes"
LIVENESS_SERIES = "caelus_volume_exporter_volumes"

SIZE_METRIC = "volume_byte_hours"

SECONDS_PER_HOUR = Decimal(3600)

# One chunk of measured sizes, kept to the volumes whose claim namespace holds a
# deployment of this environment that was not deleted before the window ended. The join
# is both the attribution and the deletion cutoff. A namespace belongs to one deployment
# for good (`uq_deployment_namespace` keeps deleted rows), so a volume matches at most one.
_KNOWN_VOLUMES = text(
    """
    SELECT u.pv, u.claim_namespace, d.id, u.size_bytes
    FROM unnest(CAST(:pvs AS text[]), CAST(:namespaces AS text[]),
                CAST(:sizes AS numeric[])) AS u(pv, claim_namespace, size_bytes)
    JOIN deployment d ON d.namespace = u.claim_namespace
    WHERE d.deleted_at IS NULL OR d.deleted_at >= :window_end
    """
)


class VolumeSizeSource:
    """Claimed volumes on one environment's Ceph pool."""

    name = "volumes"
    position_metrics = frozenset({SIZE_METRIC})

    def __init__(self, prometheus: PrometheusClient, *, namespace: str) -> None:
        if not namespace:
            # Unscoped, the other environment's exporter would vouch for this one.
            raise ValueError("the volume exporter's namespace is required")
        self.prometheus = prometheus
        self.namespace = namespace

    @classmethod
    def from_settings(cls, settings: CaelusSettings) -> "VolumeSizeSource":
        return cls(
            PrometheusClient(
                settings.prometheus_base_url,
                timeout_seconds=settings.opencost_timeout_seconds,
            ),
            namespace=settings.usage_volume_namespace,
        )

    def covers(self, window_start: datetime, window_seconds: int) -> bool:
        """Whether this environment's exporter had listed its pool at any point in the
        window.

        Its volume count, not any volume's size: an environment with no volumes still
        has usable windows. The exporter publishes the count only after a successful
        listing, so a restart during a dashboard outage doesn't count.
        """
        end = window_start + timedelta(seconds=window_seconds)
        return bool(
            self.prometheus.query(
                f'count(count_over_time({LIVENESS_SERIES}{{namespace="{self.namespace}"}}'
                f"[{window_seconds}s]))",
                end,
            )
        )

    def average_sizes(
        self, window_start: datetime, window_seconds: int
    ) -> Iterator[tuple[str, str, Decimal]]:
        """Every non-empty volume's average size over the window, in bytes, with its
        claim's namespace.

        Averaged over every sample of the volume rather than per series: an exporter
        restart mid-window publishes the same volume from a new `instance`. A volume
        measured for only part of the window is averaged over that part.
        """
        end = window_start + timedelta(seconds=window_seconds)
        selector = f'{SIZE_SERIES}{{namespace="{self.namespace}"}}[{window_seconds}s]'
        result = self.prometheus.query(
            f"sum by (pv, claim_namespace) (sum_over_time({selector}))"
            f" / sum by (pv, claim_namespace) (count_over_time({selector}))",
            end,
        )
        for series in result:
            labels = series.get("metric", {})
            pv, claim_namespace = labels.get("pv", ""), labels.get("claim_namespace", "")
            size = Decimal(series["value"][1])
            if pv and claim_namespace and size > 0:
                yield pv, claim_namespace, size

    def read(
        self, session: Session, window_start: datetime, *, window_seconds: int
    ) -> Iterator[Observation] | None:
        """None when the window is unusable; otherwise its observations, lazily."""
        try:
            if not self.covers(window_start, window_seconds):
                logger.warning(
                    "Window %s not recorded for volumes: the exporter in %s "
                    "published nothing over it",
                    window_start.isoformat(),
                    self.namespace,
                )
                return None
            sizes = list(self.average_sizes(window_start, window_seconds))
        except PrometheusException as exc:
            logger.warning(
                "Window %s not recorded for volumes: %s", window_start.isoformat(), exc
            )
            return None
        return self._observations(
            session,
            sizes,
            window_end=window_start + timedelta(seconds=window_seconds),
            hours=Decimal(window_seconds) / SECONDS_PER_HOUR,
        )

    def _observations(
        self,
        session: Session,
        sizes: Iterable[tuple[str, str, Decimal]],
        *,
        window_end: datetime,
        hours: Decimal,
    ) -> Iterator[Observation]:
        for chunk in batched(sizes):
            pvs, namespaces, values = zip(*chunk)
            rows = session.execute(
                _KNOWN_VOLUMES,
                {
                    "pvs": list(pvs),
                    "namespaces": list(namespaces),
                    "sizes": list(values),
                    "window_end": window_end,
                },
            ).all()
            for pv, claim_namespace, deployment_id, size_bytes in rows:
                yield Observation(
                    subject=SubjectSpec(
                        kind=SubjectKind.PV,
                        ref=pv,
                        namespace=claim_namespace,
                        deployment_id=deployment_id,
                    ),
                    quantities={SIZE_METRIC: size_bytes * hours},
                )
