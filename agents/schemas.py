from typing import List
from pydantic import BaseModel, Field

class RetrieveInfo(BaseModel):
    retrieved_info: str = Field(..., description="The retrieved information")

class GenerateText(BaseModel):
    generated_text: str = Field(..., description="The generated text")

class ReviewText(BaseModel):
    reviewed_text: str = Field(..., description="The reviewed text")

class ActActions(BaseModel):
    actions: List[str] = Field(..., description="The actions to be taken")

class VerifyResult(BaseModel):
    verified: bool = Field(..., description="The verification result")

class NodeJudgeResult(BaseModel):
    success: bool = Field(..., description="Whether the node subtask was successfully completed")