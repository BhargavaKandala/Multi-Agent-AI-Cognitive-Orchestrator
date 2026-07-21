from pydantic import BaseModel, Field
from typing import List, Optional, TypedDict

# 1. Processed Article Data Object
class ProcessedArticle(BaseModel):
    title: str
    source: str
    url: str
    published_at: str
    content: str

# 2. Research Output Schema
class ResearchNotes(BaseModel):
    identified_trends: List[str] = Field(description="Key educational trends mentioned or implied.")
    involved_institutions: List[str] = Field(description="Recurring or key institutions/organizations mentioned.")
    policy_implications: Optional[str] = Field(description="Any direct or underlying policy changes or impacts.")
    hidden_relationships: List[str] = Field(description="Connections to broader events or recurring educational themes.")

# 3. LangGraph Shared State Schema
class EngineState(TypedDict):
    article: ProcessedArticle
    research_notes: Optional[ResearchNotes]
    final_analysis: Optional[str]