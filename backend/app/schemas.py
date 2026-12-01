"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)


class WorkflowPayload(BaseModel):
    """火险结案工作流专用入参：回执号、关联事件/回执等流转依据。"""
    fire_id: int | None = None
    incident_id: int | None = None
    release_id: int | None = None
    origin_release_id: int | None = None
    receipt_no: str | None = None
    operator: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)
