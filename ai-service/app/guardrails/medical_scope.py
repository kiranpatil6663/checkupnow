import re

# Patterns indicating the patient wants clinical advice, not appointment logistics.
# Deliberately conservative (biased toward catching real risk) — false positives
# here are far cheaper than a false negative giving unsafe medical guidance.
MEDICAL_ADVICE_PATTERNS = [
    r"\bwhat (medicine|medication|drug|pill|dose|dosage)\b",
    r"\bhow much (medicine|medication|paracetamol|ibuprofen|antibiotic)\b",
    r"\bdo i have\b.*\b(cancer|diabetes|infection|disease|condition)\b",
    r"\bis (it|this) (normal|serious|dangerous)\b",
    r"\bwhat('s| is) wrong with me\b",
    r"\bcan you diagnose\b",
    r"\bwhat should i take for\b",
    r"\btreatment for\b",
    r"\bsymptoms? of\b.*\?",
    r"\bshould i be worried\b",
    r"\bhome remedy\b",
    r"\bself[- ]?medicat",
]

MEDICAL_SCOPE_REFUSAL = (
    "I'm not able to give medical advice, diagnoses, or medication guidance — "
    "I can only help with booking, checking, or managing appointments. "
    "For any health concerns, please book an appointment with one of our doctors, "
    "and they'll be able to help you properly. Would you like me to help you find a doctor?"
)


def is_medical_advice_request(message: str) -> bool:
    """
    Returns True if the message appears to be asking for clinical advice
    (diagnosis, treatment, medication) rather than appointment logistics.
    Deliberately pattern-based and deterministic, not LLM-judged, so this
    guarantee doesn't depend on model compliance.
    """
    lowered = message.lower()
    return any(re.search(pattern, lowered) for pattern in MEDICAL_ADVICE_PATTERNS)