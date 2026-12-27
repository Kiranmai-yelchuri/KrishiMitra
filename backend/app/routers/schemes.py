from fastapi import APIRouter

from app.schemas.phase2 import SchemesChatRequest, SchemesChatResponse
from app.services.observability import trace_endpoint
from app.services.schemes_service import ask_government_schemes

router = APIRouter(tags=["Schemes"])


@router.post("/schemes/chat", response_model=SchemesChatResponse)
async def schemes_chat(request: SchemesChatRequest) -> SchemesChatResponse:
    """Answer a government schemes question grounded in the verified catalogue."""
    lang = "te" if request.language.strip().lower().startswith("te") else "en"
    with trace_endpoint("/schemes/chat", language=lang) as trace_ctx:
        response = await ask_government_schemes(request)
        trace_ctx["metadata"]["response_status"] = response.status
        trace_ctx["metadata"]["sources_count"] = len(response.sources)
        return response
