from datetime import datetime

import httpx
from langchain_core.tools import tool
from app.core.config import settings
from app.core.logging_config import logger
from app.schemas.tool_results import BookAppointmentResult


def make_book_appointment_tool(user_token: str):
    """
    Factory that builds a book_appointment tool scoped to a single request's
    authenticated user. The token is captured via closure and is NEVER exposed
    to the LLM as a callable argument — the model can only supply doctor_id,
    slot_date, and slot_time; it never sees or controls authentication.
    """

    @tool
    async def book_appointment(doctor_id: str, slot_date: str, slot_time: str) -> BookAppointmentResult:
        """
        Book an appointment for the currently authenticated patient.
        doctor_id must be a real doctor ID (from a prior search_doctors call).
        slot_date must be in the format day_month_year (no zero-padding), e.g. '25_7_2026'.
        slot_time must exactly match a slot returned by a prior check_slots call, e.g. '10:00 AM'.
        Only call this after the patient has explicitly confirmed they want to book
        this specific doctor, date, and time.
        """
        try:
            day, month, year = map(int, slot_date.split('_'))
            time_part, meridiem = slot_time.split(' ')
            hour, minute = map(int, time_part.split(':'))
            if meridiem.upper() == 'PM' and hour != 12:
                hour += 12
            if meridiem.upper() == 'AM' and hour == 12:
                hour = 0
            requested_dt = datetime(year, month, day, hour, minute)
        except (ValueError, IndexError):
            return BookAppointmentResult(success=False, message="Invalid date or time format.")

        if requested_dt < datetime.now():
            logger.warning(f"book_appointment: rejected past-dated booking attempt for {slot_date} {slot_time}")
            return BookAppointmentResult(success=False, message="That time has already passed. Please choose a future date and time.")

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{settings.node_api_base_url}/api/user/book-appointment",
                    json={"docId": doctor_id, "slotDate": slot_date, "slotTime": slot_time},
                    headers={"token": user_token},
                )
                data = response.json()
        except httpx.HTTPError as e:
            logger.error(f"book_appointment: failed to reach Node backend: {str(e)}")
            return BookAppointmentResult(success=False, message="Could not complete the booking right now. Please try again.")

        if not data.get("success"):
            logger.warning(f"book_appointment: Node rejected booking: {data.get('message')}")
            return BookAppointmentResult(success=False, message=data.get("message", "Booking failed."))

        logger.info(f"book_appointment: successfully booked doctor={doctor_id} date={slot_date} time={slot_time}")
        return BookAppointmentResult(success=True, message="Appointment booked successfully.")

    return book_appointment