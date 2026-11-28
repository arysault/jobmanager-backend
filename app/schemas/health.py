from typing import Literal

from pydantic import BaseModel, Field


class HealthRead(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]
    version: str = Field(max_length=32)
