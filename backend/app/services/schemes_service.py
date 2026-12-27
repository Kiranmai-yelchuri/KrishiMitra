import logging
import os
import re
from typing import Any

from fastapi.concurrency import run_in_threadpool

from app.config import settings
from app.schemas.phase2 import SchemesChatRequest, SchemesChatResponse

logger = logging.getLogger("uvicorn.error")

_VERIFIED_SCHEMES: tuple[dict[str, Any], ...] = (
    {
        "id": "pm-kisan",
        "title": "PM-KISAN",
        "title_te": "పిఎం-కిసాన్ (PM-KISAN)",
        "url": "https://pmkisan.gov.in/",
        "keywords": ("pm-kisan", "pm kisan", "pmkisan", "6000", "2000", "పిఎం-కిసాన్", "కిసాన్"),
        "en": (
            "PM-KISAN: Central direct income support scheme providing ₹6,000 per year in 3 equal "
            "installments of ₹2,000 directly into the bank account. Eligible: landholding farmer "
            "families with cultivable land recorded in state land records (excluding income tax payers "
            "and institutional landholders). Documents: Aadhaar, land ownership records (Pattadar Passbook), "
            "bank passbook, linked mobile number."
        ),
        "te": (
            "పిఎం-కిసాన్ (PM-KISAN): భూమి కలిగిన రైతు కుటుంబాలకు సంవత్సరానికి ₹6,000 (3 సమాన వాయిదాలలో "
            "₹2,000 చొప్పున) నేరుగా బ్యాంకు ఖాతాలో జమ చేసే కేంద్ర ప్రభుత్వ పథకం. "
            "పత్రాలు: ఆధార్ కార్డు, పట్టాదార్ పాస్‌బుక్, బ్యాంకు ఖాతా పాస్‌బుక్, లింక్ చేసిన మొబైల్ నంబర్."
        ),
    },
    {
        "id": "pmfby",
        "title": "PMFBY — Pradhan Mantri Fasal Bima Yojana",
        "title_te": "PMFBY — ప్రధానమంత్రి ఫసల్ బీమా యోజన",
        "url": "https://pmfby.gov.in/",
        "keywords": ("pmfby", "fasal bima", "insurance", "crop insurance", "బీమా", "ఫసల్"),
        "en": (
            "PMFBY (Pradhan Mantri Fasal Bima Yojana): Affordable crop insurance covering yield losses "
            "from drought, floods, pests, diseases, and unseasonal weather. Farmer premium: 2% Kharif, "
            "1.5% Rabi, 5% commercial/horticultural crops. Eligible: all farmers including tenant farmers "
            "and sharecroppers growing notified crops in notified areas. Documents: Aadhaar, bank details, "
            "land records/tenancy agreement, sowing certificate."
        ),
        "te": (
            "PMFBY (ప్రధానమంత్రి ఫసల్ బీమా యోజన): వరదలు, కరువు, తెగుళ్లు, అకాల వర్షాల వల్ల పంట నష్టానికి "
            "రక్షణ కల్పించే బీమా పథకం. రైతు ప్రీమియం: ఖరీఫ్ 2%, రబీ 1.5%, వాణిజ్య/ఉద్యాన పంటలకు 5%. "
            "నోటిఫై చేసిన ప్రాంతాల్లో పంట సాగు చేసే రైతులు, కౌలు రైతులు అర్హులు."
        ),
    },
    {
        "id": "annadata-sukhibhava",
        "title": "Annadata Sukhibhava / Rythu Bharosa",
        "title_te": "అన్నదాత సుఖీభవ / రైతు భరోసా",
        "url": "https://annadathasukhibhava.ap.gov.in/",
        "keywords": (
            "annadata",
            "sukhibhava",
            "rythu bharosa",
            "andhra",
            "ap ",
            "అన్నదాత",
            "సుఖీభవ",
            "రైతు భరోసా",
        ),
        "en": (
            "Annadata Sukhibhava / Rythu Bharosa: Andhra Pradesh state farmer investment support "
            "programme supplementing central income support to cover seeds, fertilizers, and cultivation "
            "expenses (check the official portal for current-year installment schedule). Eligible: AP "
            "landholding and qualifying tenant farmer families with verified e-KYC and state records. "
            "Documents: e-KYC Aadhaar, Pattadar Passbook / CCRC Card, Aadhaar-linked bank account, Rice/Family card if required."
        ),
        "te": (
            "అన్నదాత సుఖీభవ / రైతు భరోసా: ఆంధ్రప్రదేశ్ రాష్ట్ర ప్రభుత్వ రైతు పెట్టుబడి మద్దతు పథకం. "
            "విత్తనాలు, ఎరువులు మరియు సాగు ఖర్చుల కోసం కేంద్ర సహాయానికి అదనంగా రాష్ట్ర సహాయం అందిస్తుంది "
            "(ప్రస్తుత వాయిదాల షెడ్యూల్ కోసం అధికారిక పోర్టల్ చూడండి). పత్రాలు: e-KYC ఆధార్, పట్టాదార్ పాస్‌బుక్/CCRC కార్డు, "
            "ఆధార్ లింక్ చేసిన బ్యాంకు ఖాతా."
        ),
    },
    {
        "id": "soil-health-card",
        "title": "Soil Health Card Scheme",
        "title_te": "మట్టి ఆరోగ్య కార్డు పథకం (Soil Health Card)",
        "url": "https://soilhealth.dac.gov.in/",
        "keywords": ("soil", "health card", "shc", "npk", "fertilizer", "మట్టి", "భూసార"),
        "en": (
            "Soil Health Card Scheme: Free/subsidized crop-wise soil testing covering 12 parameters "
            "(N, P, K, pH, micronutrients) with tailored fertilizer dosage recommendations. Eligible: all "
            "farmers across India via local Rythu Bharosa Kendra / agriculture office or online portal. "
            "Documents: Farmer ID/Aadhaar, land survey number details, mobile number."
        ),
        "te": (
            "మట్టి ఆరోగ్య కార్డు పథకం: 12 పోషక అంశాల (N, P, K, pH, సూక్ష్మ పోషకాలు) మట్టి పరీక్ష మరియు పంట వారీగా "
            "ఎరువుల సిఫార్సులు అందిస్తుంది. స్థానిక రైతు భరోసా కేంద్రం/వ్యవసాయ కార్యాలయం ద్వారా రైతులందరూ పొందవచ్చు."
        ),
    },
    {
        "id": "pm-kusum",
        "title": "PM-KUSUM",
        "title_te": "పిఎం-కుసుమ్ (PM-KUSUM)",
        "url": "https://pmkusum.mnre.gov.in/",
        "keywords": ("kusum", "pm-kusum", "solar", "pump", "కుసుమ్", "సౌర"),
        "en": (
            "PM-KUSUM: Promotes solar-powered agricultural irrigation pumps and clean farm energy, "
            "offering up to 60% combined central/state capital subsidy for standalone solar pumps and "
            "feeder solarization. Eligible: individual farmers, farmer groups, FPOs, and cooperatives "
            "as notified by the state nodal agency. Documents: Aadhaar, land ownership records, bank passbook, "
            "water source/borewell details."
        ),
        "te": (
            "పిఎం-కుసుమ్ (PM-KUSUM): డీజిల్, విద్యుత్ ఖర్చులను తగ్గించేందుకు సౌరశక్తి ఆధారిత నీటి పంపులకు "
            "కేంద్ర/రాష్ట్ర ప్రభుత్వాల ద్వారా 60% వరకు సబ్సిడీ అందించే పథకం. పత్రాలు: ఆధార్, భూ పత్రాలు, బ్యాంకు పాస్‌బుక్, బోరుబావి వివరాలు."
        ),
    },
    {
        "id": "kcc",
        "title": "Kisan Credit Card (KCC)",
        "title_te": "కిసాన్ క్రెడిట్ కార్డు (KCC)",
        "url": "https://www.myscheme.gov.in/schemes/kcc",
        "keywords": ("kcc", "credit", "loan", "interest", "కిసాన్ క్రెడిట్", "రుణ"),
        "en": (
            "Kisan Credit Card (KCC): Timely short-term revolving credit for seeds, fertilizers, and "
            "allied farm needs at concessional interest (effectively ~4% p.a. with timely repayment incentive). "
            "Eligible: owner-cultivators, tenant farmers, oral lessees, sharecroppers, and SHG/JLG groups. "
            "Documents: KCC application form, Aadhaar/Voter ID/PAN, land records/crop details, passport photos."
        ),
        "te": (
            "కిసాన్ క్రెడిట్ కార్డు (KCC): విత్తనాలు, ఎరువులు మరియు వ్యవసాయ అవసరాల కోసం సకాలంలో చెల్లిస్తే "
            "తక్కువ వడ్డీ (~4% వరకు) తో స్వల్పకాలిక రుణ సదుపాయం కల్పిస్తుంది. రైతులు, కౌలు రైతులు, వాటాదారులు అర్హులు."
        ),
    },
)

_CATALOGUE_TEXT = "\n\n".join(
    f"- {s['title']} ({s['url']})\n  {s['en']}" for s in _VERIFIED_SCHEMES
)

_SYSTEM_PROMPT = f"""You are KrishiMitra's verified agricultural government schemes assistant.
Answer farmer questions concisely, accurately, and ONLY using the verified catalogue below.

VERIFIED CENTRAL & ANDHRA PRADESH SCHEMES CATALOGUE:
{_CATALOGUE_TEXT}

STRICT RULES:
1. Do NOT invent subsidy amounts, dates, income limits, or schemes outside the catalogue above.
2. If asked about a scheme not in the catalogue or details not listed (such as exact current installment dates), clearly state that the farmer should verify on the official government portal or at their local Rythu Bharosa Kendra / Agricultural Officer.
3. Keep answers concise, structured, and farmer-friendly (plain text, short bullets where helpful).
4. Write strictly in the requested language: natural Telugu script (తెలుగు) for 'te', or simple English for 'en'.
"""


def _match_relevant_schemes(text: str) -> list[dict[str, Any]]:
    lowered = text.lower()
    matched = [
        scheme
        for scheme in _VERIFIED_SCHEMES
        if any(kw in lowered for kw in scheme["keywords"])
    ]
    return matched


def _format_sources(schemes: list[dict[str, Any]]) -> list[str]:
    selected = schemes if schemes else list(_VERIFIED_SCHEMES)
    return [f"{s['title']} ({s['url']})" for s in selected]


def _build_fallback_answer(question: str, lang: str) -> tuple[str, list[str]]:
    matched = _match_relevant_schemes(question)
    key = "te" if lang == "te" else "en"
    if matched:
        body = "\n\n".join(f"{s[key]}\nPortal: {s['url']}" for s in matched)
        prefix = (
            "ధృవీకరించబడిన పథకాల సమాచారం:\n\n"
            if lang == "te"
            else "Here is the verified information from our schemes catalogue:\n\n"
        )
        return prefix + body, _format_sources(matched)

    overview = "\n".join(
        f"- {s['title_te' if lang == 'te' else 'title']}: {s['url']}"
        for s in _VERIFIED_SCHEMES
    )
    msg = (
        "ప్రస్తుతం AI సేవ తాత్కాలికంగా అందుబాటులో లేదు. మీరు అడిగే పథకాల కోసం కింది అధికారిక పోర్టల్‌లను చూడవచ్చు:\n"
        f"{overview}"
        if lang == "te"
        else (
            "The AI assistant is temporarily unavailable. You can check verified central and AP schemes "
            f"on these official portals:\n{overview}"
        )
    )
    return msg, _format_sources([])


def _call_groq_schemes(question: str, lang: str) -> str:
    """Call Groq synchronously (invoked via run_in_threadpool)."""
    api_key = (settings.GROQ_API_KEY or os.getenv("GROQ_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not configured.")

    from groq import Groq  # type: ignore[import-not-found]

    model = os.getenv("GROQ_LLM_MODEL", "openai/gpt-oss-20b")
    lang_instruction = (
        "Respond strictly in natural, farmer-friendly Telugu script (తెలుగు), NOT English."
        if lang == "te"
        else "Respond strictly in simple, clear English."
    )
    client = Groq(api_key=api_key, timeout=30.0)
    completion = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": f"{lang_instruction}\n\nFarmer question: {question}"},
        ],
        temperature=0.2,
        max_tokens=1600 if lang == "te" else 900,
    )
    content = (completion.choices[0].message.content or "").strip()
    if not content:
        raise RuntimeError("Groq returned an empty schemes response.")
    return re.sub(r"\*\*([^*]+)\*\*", r"\1", content).strip()


async def ask_government_schemes(request: SchemesChatRequest) -> SchemesChatResponse:
    """Answer farmer questions grounded in the verified central & AP schemes catalogue."""
    lang = "te" if request.language.strip().lower().startswith("te") else "en"
    question = request.question.strip()

    try:
        answer = await run_in_threadpool(_call_groq_schemes, question, lang)
        matched = _match_relevant_schemes(f"{question}\n{answer}")
        return SchemesChatResponse(
            answer=answer,
            language=lang,
            sources=_format_sources(matched),
            status="ok",
        )
    except Exception as exc:
        logger.warning(
            "Schemes LLM call failed (lang='%s', %s): %s; returning catalogue fallback.",
            lang,
            type(exc).__name__,
            exc,
        )
        fallback_answer, fallback_sources = _build_fallback_answer(question, lang)
        return SchemesChatResponse(
            answer=fallback_answer,
            language=lang,
            sources=fallback_sources,
            status="fallback",
        )
