import os
from pydantic import BaseModel, Field
from typing import Any, Optional

from langchain_core.runnables import RunnableConfig

class Configuration(BaseModel):
    """Configuration for the node"""

    retrieve_node: str = Field(
        default="gpt-4o",
        metadata={"description": "The model to use for the retrieve node"}
    )
    
    reasoning_node: str = Field(
        default="gpt-4o",
        metadata={"description": "The model to use for the reasoning node"}
    )
    
    review_node: str = Field(
        default="gpt-4o",
        metadata={"description": "The model to use for the review node"}
    )
    
    act_node: str = Field(
        default="gpt-4o",
        metadata={"description": "The model to use for the act node"}
    )
    
    verify_node: str = Field(
        default="gpt-4o",
        metadata={"description": "The model to use for the verify node"}
    )
    
    navigation_node: str = Field(
        default="gpt-4o",
        metadata={"description": "The model to use for the navigation node"}
    )

    platform: str = Field(
        default="generic",
        metadata={"description": "Platform template to use (e.g., 'gitlab', 'generic')"}
    )

    @classmethod
    def from_runnable_config(
        cls, config: Optional[RunnableConfig] = None
    ) -> "Configuration":
        """Create a Configuration instance from a RunnableConfig."""
        configurable = (
            config["configurable"] if config and "configurable" in config else {}
        )

        # Get raw values from environment or config
        raw_values: dict[str, Any] = {
            name: os.environ.get(name.upper(), configurable.get(name))
            for name in cls.model_fields.keys()
        }

        # Filter out None values
        values = {k: v for k, v in raw_values.items() if v is not None}
        return cls(**values)