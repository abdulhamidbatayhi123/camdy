"""
Conversation loop models for dynamic iterative Q&A with agents.

Handles the streaming of single questions one-at-a-time and captures user answers
to build context incrementally (e.g., for Planner agent).
"""

from typing import Optional, List

from pydantic import BaseModel, Field, field_validator


class SingleQuestionResponse(BaseModel):
    """Strict schema for one and only one clarification question."""
    question_text: str = Field(..., description="Exactly one concise clarification question")

    @field_validator("question_text")
    @classmethod
    def validate_single_question(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("question_text must not be empty")

        if "\n" in normalized:
            raise ValueError("question_text must be a single line")

        forbidden_markers = ("\n", "- ", "* ", "1.", "2.", "3.", "4.", "5.")
        if any(marker in normalized for marker in forbidden_markers):
            raise ValueError("question_text must not contain lists or bullet points")

        if normalized.count("?") != 1:
            raise ValueError("question_text must contain exactly one question mark")

        return normalized


class AgentQuestion(BaseModel):
    """A single question emitted by an agent during conversation loop."""
    question_id: str = Field(..., description="Unique ID for this question")
    question_text: str = Field(..., description="The question to ask the user")
    context_category: str = Field(
        ..., 
        description="E.g., 'material', 'geometry', 'constraints', 'performance'"
    )
    required: bool = Field(default=True, description="Whether answer is required to proceed")
    placeholder: Optional[str] = Field(default=None, description="UI hint/placeholder text")
    suggestions: List[str] = Field(
        default_factory=list, 
        description="Smart recommended answers for the user (chips)"
    )


class UserAnswer(BaseModel):
    """User's response to an agent question."""
    question_id: str = Field(..., description="Matches AgentQuestion.question_id")
    answer_text: str = Field(..., description="User's answer")
    timestamp: float = Field(..., description="Unix timestamp when answer was submitted")


class ConversationState(BaseModel):
    """Tracks the state of an iterative Q&A conversation with an agent."""
    session_id: str = Field(..., description="Unique conversation session ID")
    agent_name: str = Field(..., description="E.g., 'PlannerAgent', 'DesignerAgent'")
    question_history: List[AgentQuestion] = Field(
        default_factory=list,
        description="All questions asked so far in this conversation"
    )
    answer_history: List[UserAnswer] = Field(
        default_factory=list,
        description="All answers provided by user"
    )
    current_question: Optional[AgentQuestion] = Field(
        default=None,
        description="The question currently awaiting user response"
    )
    is_active: bool = Field(default=True, description="Whether conversation is still ongoing")
    is_complete: bool = Field(default=False, description="Whether agent has all info it needs")
    completion_summary: Optional[str] = Field(
        default=None,
        description="Final summary or output when conversation completes"
    )
    vision_summary: Optional[dict] = Field(
        default=None,
        description="Structured extraction from initial image (Vision Anchoring)"
    )


class ConversationInitInput(BaseModel):
    """Initialize a conversation with an agent (sent from frontend)."""
    initial_context: Optional[str] = Field(
        default=None,
        description="Initial user prompt describing the design"
    )
    image_base64: Optional[str] = Field(
        default=None,
        description="Optional base64-encoded image for multimodal context"
    )


class ConversationAnswerInput(BaseModel):
    """Submit an answer to the current question (sent from frontend)."""
    question_id: str = Field(..., description="Which question this answers")
    answer_text: str = Field(..., description="User's answer")
    timestamp: Optional[float] = Field(default=None, description="Unix timestamp when submitted")


class ConversationEvent(BaseModel):
    """WebSocket event for conversation updates."""
    event_type: str = Field(
        ...,
        description="'question', 'answer_ack', 'conversation_complete', 'error'"
    )
    session_id: str = Field(..., description="Conversation session ID")
    payload: dict = Field(
        ...,
        description="Event-specific data (e.g., AgentQuestion for 'question' events)"
    )


class VisionSummary(BaseModel):
    """Structured extraction from a technical drawing or reference image."""
    part_type: str = Field(..., description="Type of part (e.g., bracket, gear, shaft)")
    key_features: List[str] = Field(..., description="Main geometric features identified")
    constraints: List[str] = Field(..., description="Manufacturing or design constraints")
    dimensions_found: dict = Field(..., description="Map of feature names to identified values")
