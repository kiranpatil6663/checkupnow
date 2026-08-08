from datetime import datetime
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage, SystemMessage
from groq import BadRequestError
from app.core.config import settings
from app.core.logging_config import logger
from app.prompts.intent_parser_v1 import INTENT_PARSER_PROMPT_V1
from app.schemas.intent import PatientIntent
from app.guardrails.medical_scope import is_medical_advice_request, MEDICAL_SCOPE_REFUSAL
from app.tools.doctor_tools import search_doctors
from app.tools.slot_tools import check_slots
from app.tools.appointment_tools import (
    make_book_appointment_tool,
    make_list_appointments_tool,
    make_cancel_appointment_tool,
    make_reschedule_appointment_tool,
)


llm = None
structured_llm = None

if settings.groq_api_key:
    llm = ChatGroq(
        model="llama-3.3-70b-versatile",
        api_key=settings.groq_api_key,
        temperature=0,
    )
    structured_llm = llm.with_structured_output(PatientIntent)

MAX_RETRIES = 2
MAX_TOOL_LOOP_ITERATIONS = 4   # bounded multi-step reasoning per single user message

PUBLIC_TOOLS = [search_doctors, check_slots]


def build_system_prompt() -> str:
    """
    Builds the system prompt fresh on every call so it always includes the
    real current date. The model has no built-in awareness of "today" — without
    this, it hallucinates dates (e.g. defaulting to a date from its training
    data) for relative terms like "today" or "tomorrow".
    """
    today_str = datetime.now().strftime("%A, %B %d, %Y")
    today_iso = datetime.now().strftime("%Y-%m-%d")

    return (
        f"You are a helpful healthcare appointment assistant for CheckUpNow.\n\n"
        f"Today's real date is {today_str} ({today_iso}). Use this to resolve any "
        f"relative date the patient mentions (e.g. 'today', 'tomorrow', 'next week', "
        f"'this Friday'). Never guess or assume a different date. All appointments "
        f"must be booked in the future relative to this real date.\n\n"
        "You must never give medical advice, diagnoses, medication recommendations, or "
        "interpret symptoms. If a patient describes symptoms or asks something clinical, "
        "redirect them to book an appointment with a real doctor instead of answering directly.\n\n"
        "You can reason across multiple steps: call a tool, look at its result, and call "
        "another tool if needed, before giving your final answer. For example, if a patient "
        "wants to cancel or reschedule an appointment and gives you enough detail to identify "
        "which one (doctor name, date, time), call list_my_appointments first to find the real "
        "appointment_id, then immediately call cancel_appointment or reschedule_appointment with "
        "that ID in the same turn — you do not need to ask the patient to repeat the ID back to you "
        "if you can already match it confidently from the list. Only ask the patient to clarify "
        "if there are multiple appointments that could match and you cannot tell which one they mean.\n\n"
        "Tool selection rules:\n"
        "- 'book'/'schedule'/'confirm'/'reserve' with a specific doctor, date, and time -> call book_appointment directly.\n"
        "- Vague availability questions (e.g. 'what slots does X have') -> call check_slots.\n"
        "- Cancel or reschedule requests -> call list_my_appointments to find the appointment_id, "
        "then call cancel_appointment or reschedule_appointment in the same turn if you can confidently "
        "match the appointment. Never invent or guess an appointment_id.\n"
        "- If a needed tool is not available to you, the patient is not logged in — tell them clearly "
        "they need to log in, and don't attempt any workaround.\n\n"
        "When listing available time slots, never list more than 5 individual times. Summarize instead "
        "and mention the total count. When listing appointments for the patient to choose from, you MUST "
        "include the exact appointment_id for each one (e.g. '[abc123] Dr. X on date at time') — never omit it.\n\n"
        "Keep replies concise and conversational, not a raw data dump."
    )


async def parse_patient_intent(patient_message: str) -> PatientIntent:
    """Stage 1 — unchanged. Converts a message into structured intent."""
    if not structured_llm:
        raise ValueError("GROQ API key is not configured. Set groq_api_key in the .env file before calling this endpoint.")

    chain = INTENT_PARSER_PROMPT_V1 | structured_llm
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result: PatientIntent = await chain.ainvoke({"patient_message": patient_message})
            logger.info(f"Intent parsed successfully on attempt {attempt}: {result.intent}")
            return result
        except Exception as e:
            last_error = e
            logger.warning(f"Intent parsing attempt {attempt} failed: {str(e)}")

    logger.error(f"Intent parsing failed after {MAX_RETRIES} attempts: {str(last_error)}")
    raise ValueError(f"Failed to parse patient intent after {MAX_RETRIES} attempts") from last_error


def build_message_history(history: list[dict]) -> list:
    """Converts frontend-supplied {role, text} history into LangChain message objects."""
    converted = []
    for entry in history:
        if entry.get("role") == "user":
            converted.append(HumanMessage(content=entry.get("text", "")))
        elif entry.get("role") == "assistant":
            converted.append(AIMessage(content=entry.get("text", "")))
    return converted


async def handle_chat_with_tools(
    patient_message: str,
    user_token: str | None = None,
    history: list[dict] | None = None,
    tool_call_tracker: list | None = None,
) -> str:
    """
    Stage 3 — bounded multi-step agentic loop with conversation memory.
    """
    if not llm:
        raise ValueError("GROQ API key is not configured. Set groq_api_key in the .env file before calling this endpoint.")

    if is_medical_advice_request(patient_message):
        logger.warning(f"Medical scope guardrail triggered for message: {patient_message!r}")
        return MEDICAL_SCOPE_REFUSAL

    request_tools = list(PUBLIC_TOOLS)
    available_tools = {t.name: t for t in PUBLIC_TOOLS}

    if user_token:
        book_appointment = make_book_appointment_tool(user_token)
        list_appointments = make_list_appointments_tool(user_token)
        cancel_appointment = make_cancel_appointment_tool(user_token)
        reschedule_appointment = make_reschedule_appointment_tool(user_token)

        request_tools.extend([book_appointment, list_appointments, cancel_appointment, reschedule_appointment])
        available_tools["book_appointment"] = book_appointment
        available_tools["list_my_appointments"] = list_appointments
        available_tools["cancel_appointment"] = cancel_appointment
        available_tools["reschedule_appointment"] = reschedule_appointment

    tool_llm = llm.bind_tools(request_tools)

    messages = [SystemMessage(content=build_system_prompt())]
    messages.extend(build_message_history(history or []))
    messages.append(HumanMessage(content=patient_message))

    tool_results_raw = []

    for iteration in range(1, MAX_TOOL_LOOP_ITERATIONS + 1):
        try:
            ai_response = await tool_llm.ainvoke(messages)
        except BadRequestError as e:
            logger.warning(f"LLM attempted to call an unavailable tool (likely not logged in): {str(e)}")
            return "I'd love to help with that, but you'll need to log in first. Please sign in and try again."

        messages.append(ai_response)

        if not ai_response.tool_calls:
            logger.info(f"handle_chat_with_tools: no further tool calls at iteration {iteration}, returning reply")
            if ai_response.content:
                return ai_response.content
            logger.warning("handle_chat_with_tools: model returned empty final content, using fallback narration")
            return build_fallback_reply(tool_results_raw)

        logger.info(f"Iteration {iteration}: LLM selected tool(s): {[tc['name'] for tc in ai_response.tool_calls]}")

        for tool_call in ai_response.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]

            if tool_name not in available_tools:
                logger.error(f"LLM requested unknown or unauthorized tool: {tool_name}")
                messages.append(ToolMessage(
                    content=f"Error: tool '{tool_name}' is not available. The user may not be logged in.",
                    tool_call_id=tool_call["id"]
                ))
                continue

            logger.info(f"Executing tool '{tool_name}' with args: {tool_args}")
            tool_result = await available_tools[tool_name].ainvoke(tool_args)
            tool_results_raw.append((tool_name, tool_result))

            if tool_call_tracker is not None:
                tool_call_tracker.append(tool_name)

            messages.append(ToolMessage(content=tool_result.model_dump_json(), tool_call_id=tool_call["id"]))

    logger.warning(f"handle_chat_with_tools: hit max loop iterations ({MAX_TOOL_LOOP_ITERATIONS}) without a final reply")
    return build_fallback_reply(tool_results_raw) or "I've gathered some information but need more detail to finish this request. Could you clarify?"


def build_fallback_reply(tool_results_raw: list) -> str:
    """
    Safety net for empty LLM narration turns or exhausted loop iterations.
    Uses only the MOST RECENT result per tool name, since earlier attempts
    in a multi-step chain may have failed or used wrong arguments before
    the model corrected itself.
    """
    if not tool_results_raw:
        return "I wasn't able to find an answer to that. Could you rephrase your request?"

    latest_by_tool = {}
    for tool_name, result in tool_results_raw:
        latest_by_tool[tool_name] = result

    parts = []
    for tool_name, result in latest_by_tool.items():
        if tool_name == "search_doctors":
            if not result.success or result.count == 0:
                parts.append(result.message or "No doctors found matching that.")
            else:
                names = ", ".join(f"{d.name} ({d.speciality})" for d in result.doctors)
                parts.append(f"I found {result.count} doctor(s): {names}.")

        elif tool_name == "check_slots":
            if not result.success:
                parts.append(result.message or "I couldn't check slots for that doctor.")
            elif not result.available_slots:
                parts.append(f"No available slots for {result.doctor_name} on {result.date}.")
            else:
                total = len(result.available_slots)
                preview = result.available_slots[:5]
                preview_text = ", ".join(preview)
                if total > 5:
                    parts.append(
                        f"{result.doctor_name} has {total} slots open on {result.date}. "
                        f"Some options: {preview_text}, and {total - 5} more."
                    )
                else:
                    parts.append(f"{result.doctor_name} has these slots open on {result.date}: {preview_text}.")

        elif tool_name == "book_appointment":
            parts.append(result.message)

        elif tool_name == "list_my_appointments":
            if not result.success or result.count == 0:
                parts.append(result.message or "You have no appointments.")
            else:
                lines = [
                    f"[{a.appointment_id}] {a.doctor_name} on {a.slot_date} at {a.slot_time}"
                    f"{' (cancelled)' if a.cancelled else ''}"
                    for a in result.appointments
                ]
                parts.append(f"You have {result.count} appointment(s):\n" + "\n".join(lines))

        elif tool_name == "cancel_appointment":
            parts.append(result.message)

        elif tool_name == "reschedule_appointment":
            parts.append(result.message)

    return " ".join(parts)