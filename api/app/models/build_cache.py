"""One row per build cache pool slot (build-cache-volumes).

A slot names two volumes, its current one and a spare, as
``buildkit-cache-{slot}-g{generation}``. Every new name is drawn from
``next_generation``, so a volume name never comes back for different content.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Uuid
from sqlmodel import Field, SQLModel
from uuid import UUID

SPARE_PENDING = "pending"
SPARE_SEEDING = "seeding"
SPARE_SEEDED = "seeded"
SPARE_FAILED = "failed"


class BuildCacheVolumeORM(SQLModel, table=True):
    __tablename__ = "build_cache_volume"

    slot: int = Field(sa_column=Column(Integer(), primary_key=True, autoincrement=False))
    next_generation: int = Field(sa_column=Column(Integer(), nullable=False))
    generation: int = Field(sa_column=Column(Integer(), nullable=False))
    spare_generation: int = Field(sa_column=Column(Integer(), nullable=False))
    owner_id: Optional[int] = Field(default=None, sa_column=Column(Integer(), nullable=True))
    deployment_id: Optional[UUID] = Field(default=None, sa_column=Column(Uuid(), nullable=True))
    last_used_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(), nullable=True)
    )
    clean: bool = Field(default=False, sa_column=Column(Boolean(), nullable=False))
    retired: bool = Field(default=False, sa_column=Column(Boolean(), nullable=False))
    spare_state: str = Field(default=SPARE_PENDING, sa_column=Column(String(), nullable=False))
    spare_builder: Optional[str] = Field(default=None, sa_column=Column(String(), nullable=True))
    spare_attempted_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime(), nullable=True)
    )

    def mint(self) -> int:
        generation = self.next_generation
        self.next_generation += 1
        return generation
