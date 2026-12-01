"""Public HTTP schemas for LINE binding flows."""

from datetime import datetime

from pydantic import BaseModel


class LineGroupBindingStartRead(BaseModel):
    code: str
    command: str
    expires_at: datetime


class LineMemberLinkStartRead(BaseModel):
    code: str
    bot_url: str
    expires_at: datetime
