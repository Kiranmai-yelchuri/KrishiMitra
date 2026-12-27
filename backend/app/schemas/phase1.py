from typing import Optional

from pydantic import BaseModel, Field


class TreatmentScheduleOption(BaseModel):
    purpose: str = ""
    recommended_input: str = ""
    duration_and_interval: str = ""


class TreatmentSchedule(BaseModel):
    spray_effective: bool = False
    spray_note: str = ""
    options: list[TreatmentScheduleOption] = Field(default_factory=list)


class TechnicalDetails(BaseModel):
    growth_stage_note: str = ""
    alternative_causes: list[str] = Field(default_factory=list)
    disclaimer: str = ""


class UploadResponse(BaseModel):
    # Legacy Phase 1 fields (kept for full backward compatibility)
    crop: str
    visible_symptoms: list[str] = Field(default_factory=list)
    possible_diseases: list[str] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    image_quality: str
    advisory_summary: str
    disclaimer: str
    # Structured Phase 2 diagnosis fields (optional)
    condition_name: Optional[str] = None
    confidence_percent: Optional[int] = Field(default=None, ge=0, le=100)
    confidence_label: Optional[str] = None
    severity: Optional[str] = None
    one_line_summary: Optional[str] = None
    what_we_see: list[str] = Field(default_factory=list)
    immediate_actions: list[str] = Field(default_factory=list)
    prevention_steps: list[str] = Field(default_factory=list)
    treatment_schedule: Optional[TreatmentSchedule] = None
    technical_details: Optional[TechnicalDetails] = None


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    language: str = "en"
    crop: Optional[str] = None
    disease_context: Optional[str] = None


class ChatResponse(BaseModel):
    answer: str
    language: str
    sources: list[str] = Field(default_factory=list)


class TranscribeResponse(BaseModel):
    transcript: str
    language: str


class ReportRequest(BaseModel):
    crop: str = Field(..., min_length=1)
    growth_stage: Optional[str] = None
    visible_symptoms: list[str] = Field(default_factory=list)
    possible_diseases: list[str] = Field(default_factory=list)
    preventive_advice: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    language: str = "en"
    # Optional structured diagnosis fields for richer PDF reports
    condition_name: Optional[str] = None
    confidence_percent: Optional[int] = Field(default=None, ge=0, le=100)
    confidence_label: Optional[str] = None
    severity: Optional[str] = None
    one_line_summary: Optional[str] = None
    what_we_see: list[str] = Field(default_factory=list)
    immediate_actions: list[str] = Field(default_factory=list)
    prevention_steps: list[str] = Field(default_factory=list)
    treatment_schedule: Optional[TreatmentSchedule] = None
    technical_details: Optional[TechnicalDetails] = None
