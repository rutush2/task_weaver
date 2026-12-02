from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, field_validator


NODE_ID_PATTERN = r"^[a-zA-Z0-9 ._+-]+$"


class ConstantNodeRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "node_id": "node_a",
                "operation": "constant",
                "value": 100,
            }
        }
    )

    node_id: str = Field(..., min_length=1, pattern=NODE_ID_PATTERN)
    operation: Literal["constant"] = "constant"
    value: float | int = Field(...)


class AddNodeRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "node_id": "sum_node",
                "operation": "add",
                "offset": 0,
            }
        }
    )

    node_id: str = Field(..., min_length=1, pattern=NODE_ID_PATTERN)
    operation: Literal["add"] = "add"
    offset: float | int = Field(default=0)


class MultiplyNodeRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "node_id": "scaled_node",
                "operation": "multiply",
                "factor": 2,
            }
        }
    )

    node_id: str = Field(..., min_length=1, pattern=NODE_ID_PATTERN)
    operation: Literal["multiply"] = "multiply"
    factor: float | int = Field(default=1)


class ClampNodeRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "node_id": "bounded_node",
                "operation": "clamp",
                "min_val": 0,
                "max_val": 100,
            }
        }
    )

    node_id: str = Field(..., min_length=1, pattern=NODE_ID_PATTERN)
    operation: Literal["clamp"] = "clamp"
    min_val: float | int = Field(...)
    max_val: float | int = Field(...)


class ThresholdFlagNodeRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "node_id": "limit_check",
                "operation": "threshold_flag",
                "threshold": 50,
            }
        }
    )

    node_id: str = Field(..., min_length=1, pattern=NODE_ID_PATTERN)
    operation: Literal["threshold_flag"] = "threshold_flag"
    threshold: float | int = Field(...)


class FormatSummaryNodeRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "node_id": "final_report",
                "operation": "format_summary",
                "label": "system_output",
            }
        }
    )

    node_id: str = Field(..., min_length=1, pattern=NODE_ID_PATTERN)
    operation: Literal["format_summary"] = "format_summary"
    label: str = Field(default="result")


NodeCreateRequest = Annotated[
    Union[
        ConstantNodeRequest,
        AddNodeRequest,
        MultiplyNodeRequest,
        ClampNodeRequest,
        ThresholdFlagNodeRequest,
        FormatSummaryNodeRequest,
    ],
    Field(discriminator="operation"),
]


class EdgeCreateRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "source_id": "node_a",
                "target_id": "sum_node",
            }
        }
    )

    source_id: str = Field(..., min_length=1)
    target_id: str = Field(..., min_length=1)


class SolveRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "updated_nodes": [],
            }
        }
    )

    updated_nodes: list[str] = Field(default_factory=list)

    @field_validator("updated_nodes", mode="before")
    @classmethod
    def coerce_node_ids(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, list):
            return [str(item) for item in value]
        return [str(value)]


class NodeResponse(BaseModel):
    node_id: str
    operation: str
    params: dict[str, Any]
    updated_at: str
    latest_output: Any = None
    latest_output_hash: str | None = None


class GraphStateResponse(BaseModel):
    nodes: list[NodeResponse]
    edges: list[tuple[str, str]]
    topological_order: list[str]
    available_operations: list[str]