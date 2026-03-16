from __future__ import annotations

from typing import List, Optional
from pydantic import AliasChoices, BaseModel, Field

class QuestionItem(BaseModel):
    """A single quiz question item."""
    question: str = Field(..., description="The text of the question")
    type: str = Field("single_choice", description="Question type: single_choice or true_false")
    options: List[str] = Field(..., description="List of options (empty for true_false)")
    answer: str = Field(..., description="The correct answer text or True/False")
    explanation: Optional[str] = Field(None, description="Explanation for the answer")
    difficulty: Optional[str] = Field(None, description="Difficulty level")
    tags: List[str] = Field(default_factory=list, description="Relevant tags")

class QuestionGenerationResponse(BaseModel):
    """Response format for question generation task."""
    items: List[QuestionItem] = Field(..., validation_alias=AliasChoices("items", "quiz_items", "questions"))

class GradingResponse(BaseModel):
    """Response format for AI grading of short-answer questions."""
    is_correct: bool
    score: float = Field(..., ge=0, le=1.0)
    feedback: str
    correct_answer: str

class HintResponse(BaseModel):
    """Response format for hint generation."""
    hint: str
    hint_level: int
