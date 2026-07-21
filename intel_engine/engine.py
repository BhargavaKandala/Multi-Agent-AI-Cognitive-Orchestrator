import os

from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import StateGraph, START, END
from schema import EngineState, ResearchNotes
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Provider factory — the single seam where the cognitive layer's model is
# chosen. Architectural Rule #4 (model-agnostic) is enforced here: swapping
# Gemini for Sarvam, a fine-tuned checkpoint, or an on-prem open-weights model
# is a config change, not a code change. The graph below never knows which
# model it is talking to.
# ---------------------------------------------------------------------------

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-flash-latest")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))


def get_llm():
    """Return a chat model for the configured provider."""
    if LLM_PROVIDER == "gemini":
        return ChatGoogleGenerativeAI(model=LLM_MODEL, temperature=LLM_TEMPERATURE)
    # NEXT: "sarvam" slots in here — same interface, no downstream changes.
    raise ValueError(
        f"Unsupported LLM_PROVIDER {LLM_PROVIDER!r}. Set it in the project .env"
    )


llm = get_llm()

#SarvamLLM can be used instead

def _as_text(content):
    """Normalize an LLM message's content to a plain string.

    Newer Gemini models return content as a list of typed blocks
    (e.g. [{'type': 'text', 'text': '...'}]) rather than a bare string.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                parts.append(block.get("text", ""))
        return "".join(parts)
    return str(content)

# Node 1: Step 3 — Intelligent Research
def research_node(state: EngineState) -> dict:
    article = state["article"]
    
    # Force the LLM to output according to the strict ResearchNotes structure
    structured_llm = llm.with_structured_output(ResearchNotes)
    
    prompt = f"""
    You are an elite AI Educational Researcher. Do not summarize the following article. Instead, read deep between the lines to uncover context, implicit impacts, and underlying trends.
    
    Article Title: {article.title}
    Source: {article.source}
    Content: {article.content}
    """
    
    notes = structured_llm.invoke(prompt)
    return {"research_notes": notes}

# Node 2: Step 4 — Meaningful Analysis
def analysis_node(state: EngineState) -> dict:
    article = state["article"]
    notes = state["research_notes"]
    
#Analysis can be open,,,
    
    prompt = f"""
    You are a Senior Strategic AI Analyst. Synthesize the provided raw news and the deep research notes to generate a high-level actionable intelligence brief.
    
    Focus explicitly on explaining:
    1. What actually happened
    2. Why it matters critically
    3. Future strategic implications and recurring patterns
    
    Raw Data:
    Title: {article.title}
    Content: {article.content}
    
    Research Insights:
    Trends: {notes.identified_trends}
    Institutions: {notes.involved_institutions}
    Policy Context: {notes.policy_implications}
    Hidden Links: {notes.hidden_relationships}
    
    Format the output cleanly in Markdown with bold headers.
    """
    
    response = llm.invoke(prompt)
    return {"final_analysis": _as_text(response.content)}

# Compiling the Graph
workflow = StateGraph(EngineState)

# Add Nodes
workflow.add_node("intelligent_research", research_node)
workflow.add_node("insight_analysis", analysis_node)

# Set Linear Flow (Can easily become cyclic later)
workflow.add_edge(START, "intelligent_research")
workflow.add_edge("intelligent_research", "insight_analysis")
workflow.add_edge("insight_analysis", END)

research_engine = workflow.compile()