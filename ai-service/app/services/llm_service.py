from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, ToolMessage, SystemMessage
from groq import BadRequestError
from app.core.config import settings
from app.core.logging_config import logger
from app.prompts.intent_parser_v1 import INTENT_PARSER_PROMPT_V1
from app.schemas.intent import PatientIntent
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

PUBLIC_TOOLS = [search_doctors, check_slots]

SYSTEM_PROMPT = (
    "You are a helpful healthcare appointment assistant for CheckUpNow.\n\n"
    "Tool selection rules — follow these exactly:\n"
    "- If the patient asks to 'book', 'schedule', 'confirm', or 'reserve' an appointment "
    "and has given (or you already know) a specific doctor, date, and time, "
    "call book_appointment directly. Do NOT call check_slots first if the patient has "
    "already specified an exact date and time — only call check_slots if the date/time "
    "is vague or you need to show options.\n"
    "- If the patient is only asking what's available (e.g. 'what slots does X have', "
    "'when is X free'), call check_slots, not book_appointment.\n"
    "- If the patient wants to cancel an appointment but does not give you a specific "
    "appointment_id, call list_my_appointments. In your reply, you MUST include the exact "
    "appointment_id value for each appointment (shown in brackets, e.g. '[abc123] Dr. X on date at time') "
    "so the patient can copy it back to you. Never omit the appointment_id from this list. "
    "Do NOT call cancel_appointment yet in this case — wait for the patient to specify an ID.\n"
    "- If the patient's message already includes or clearly references a specific appointment_id "
    "(e.g. they quote an ID you previously showed them), call cancel_appointment directly with that ID. "
    "Never invent or guess an appointment_id — only use one that was explicitly given to you.\n"
    "- If the patient wants to reschedule (change the date/time of) an existing appointment, "
    "and does not give you a specific appointment_id, call list_my_appointments first and show "
    "IDs (same as for cancellation). Once you have a real appointment_id and a clear new date/time, "
    "call reschedule_appointment. Never invent or guess the appointment_id.\n"
    "- If the patient asks about their own appointments (e.g. 'what appointments do I have'), "
    "call list_my_appointments.\n"
    "- If book_appointment, list_my_appointments, or cancel_appointment is not available to you "
    "as a tool, the patient is not logged in — tell them clearly they need to log in, and don't "
    "attempt any workaround.\n\n"
    "When listing available time slots, never list more than 5 individual times. "
    "Instead, summarize (e.g. 'morning and evening slots are open') or show a few "
    "examples and mention the total count. Keep replies concise and conversational, "
    "not a raw data dump."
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


async def handle_chat_with_tools(patient_message: str, user_token: str | None = None) -> str:
    """
    Stage 2 — lets the LLM decide whether to call a tool, executes it, and
    returns a natural-language reply grounded in the real result.
    """
    if not llm:
        raise ValueError("GROQ API key is not configured. Set groq_api_key in the .env file before calling this endpoint.")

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

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=patient_message),
    ]

    try:
        ai_response = await tool_llm.ainvoke(messages)
    except BadRequestError as e:
        logger.warning(f"LLM attempted to call an unavailable tool (likely not logged in): {str(e)}")
        return "I'd love to help with that, but you'll need to log in first. Please sign in and try again."

    messages.append(ai_response)

    if ai_response.tool_calls:
        logger.info(f"LLM selected tool(s): {[tc['name'] for tc in ai_response.tool_calls]}")

    if not ai_response.tool_calls:
        logger.info("handle_chat_with_tools: no tool call made, direct response returned")
        return ai_response.content

    tool_results_raw = []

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
        messages.append(ToolMessage(content=tool_result.model_dump_json(), tool_call_id=tool_call["id"]))

    try:
        final_response = await tool_llm.ainvoke(messages)
    except BadRequestError as e:
        logger.warning(f"LLM attempted another invalid tool call on final turn: {str(e)}")
        return build_fallback_reply(tool_results_raw)

    logger.info(f"handle_chat_with_tools: final content={final_response.content!r}")

    if final_response.content:
        return final_response.content

    logger.warning("handle_chat_with_tools: model returned empty final content, using fallback narration")
    return build_fallback_reply(tool_results_raw)


def build_fallback_reply(tool_results_raw: list) -> str:
    """Safety net for empty LLM narration turns (documented Groq quirk)."""
    if not tool_results_raw:
        return "I wasn't able to find an answer to that. Could you rephrase your request?"

    parts = []
    for tool_name, result in tool_results_raw:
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
                        f"Some options: {preview_text}, and {total - 5} more. Let me know a time range and I can narrow it down."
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
                parts.append(
                    f"You have {result.count} appointment(s):\n" + "\n".join(lines) +
                    "\n\nTo cancel one, just tell me the ID shown in brackets."
                )

        elif tool_name == "cancel_appointment":
            parts.append(result.message)

        elif tool_name == "reschedule_appointment":
            parts.append(result.message)

    return " ".join(parts)