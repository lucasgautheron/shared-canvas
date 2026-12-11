"""Register the recorder's append-only table for PsyNet setup and export."""

from psynet.data import SQLBase, SQLMixin, register_table
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import DOUBLE_PRECISION
from sqlalchemy.sql import false, func


@register_table
class BotPosition(SQLBase, SQLMixin):
    __tablename__ = "bot_position"
    __table_args__ = (UniqueConstraint("session_id", "view_number", "driver_id"),)
    polymorphic_identity = "bot_position"

    # Inserts bypass the ORM, so standard PsyNet columns need server defaults.
    creation_time = Column(DateTime, nullable=False, server_default=func.now())
    failed = Column(Boolean, nullable=False, server_default=false())
    type = Column(Text, nullable=False, server_default=polymorphic_identity)

    # Join to realtime_session.id offline; do not lock session rows on insert.
    session_id = Column(Integer, nullable=False)
    view_number = Column(BigInteger, nullable=False)
    driver_id = Column(Text, nullable=False)
    world_id = Column(Text, nullable=False)
    session_time = Column(DOUBLE_PRECISION, nullable=False)
    started_at = Column(DOUBLE_PRECISION, nullable=False)
    duration = Column(DOUBLE_PRECISION, nullable=False)
    x = Column(DOUBLE_PRECISION, nullable=False)
    y = Column(DOUBLE_PRECISION, nullable=False)
