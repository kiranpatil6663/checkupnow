import httpx
from datetime import datetime
from langchain_core.tools import tool
from app.core.config import settings
from app.core.logging_config import logger
from app.schemas.tool_results import (
    BookAppointmentResult,
    ListAppointmentsResult,
    AppointmentSummary,
    CancelAppointmentResult,
)


def make_book_appointment_tool(user_token: str):
    """
    Factory that builds a book_appointment tool scoped to a single request's
    authenticated user. The token is captured via closure and is NEVER exposed
    to the LLM as a callable argument.
    """

    @tool
    async def book_appointment(doctor_id: str, slot_date: str, slot_time: str) -> BookAppointmentResult:
        """
        Book an appointment for the currently authenticated patient.
        doctor_id must be a real doctor ID (from a prior search_doctors call).
        slot_date must be in the format day_month_year (no zero-padding), e.g. '25_7_2026'.
        slot_time must exactly match a slot returned by a prior check_slots call, e.g. '10:00 AM'.
        Only call this after the patient has explicitly confirmed they want to book
        this specific doctor, date, and time. Never book a date/time that has already passed.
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


def make_list_appointments_tool(user_token: str):
    """
    Factory for a tool that lists the authenticated patient's own appointments.
    Used so the LLM can look up a real appointment_id before cancelling —
    it must never guess or invent one.
    """

    @tool
    async def list_my_appointments() -> ListAppointmentsResult:
        """
        List the currently authenticated patient's appointments, including past,
        upcoming, and cancelled ones. Use this before cancel_appointment if you
        don't already know the exact appointment_id the patient means — match it
        by doctor name and date/time from what the patient describes.
        """
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    f"{settings.node_api_base_url}/api/user/MyAppointment",
                    headers={"token": user_token},
                )
                data = response.json()
        except httpx.HTTPError as e:
            logger.error(f"list_my_appointments: failed to reach Node backend: {str(e)}")
            return ListAppointmentsResult(success=False, count=0, appointments=[], message="Could not retrieve appointments right now.")

        if not data.get("success"):
            return ListAppointmentsResult(success=False, count=0, appointments=[], message="Could not retrieve appointments.")

        raw_appointments = data.get("appointments", [])

        summaries = [
            AppointmentSummary(
                appointment_id=a.get("_id"),
                doctor_name=a.get("docData", {}).get("name", "Unknown"),
                slot_date=a.get("slotDate"),
                slot_time=a.get("slotTime"),
                cancelled=a.get("cancelled", False),
                payment=a.get("payment", False),
            )
            for a in raw_appointments
        ]

        logger.info(f"list_my_appointments: found {len(summaries)} appointment(s)")

        return ListAppointmentsResult(
            success=True,
            count=len(summaries),
            appointments=summaries,
            message=None if summaries else "You have no appointments."
        )

    return list_my_appointments


def make_cancel_appointment_tool(user_token: str):
    """
    Factory for a tool that cancels one of the authenticated patient's own
    appointments. Token-scoped via closure, same pattern as book_appointment.
    """

    @tool
    async def cancel_appointment(appointment_id: str) -> CancelAppointmentResult:
        """
        Cancel a specific appointment belonging to the currently authenticated patient.
        appointment_id must be a real ID obtained from a prior list_my_appointments call —
        never guess or invent this ID. Only call this after the patient has explicitly
        confirmed which appointment to cancel.
        """
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{settings.node_api_base_url}/api/user/cancel-appointment",
                    json={"appointmentId": appointment_id},
                    headers={"token": user_token},
                )
                data = response.json()
        except httpx.HTTPError as e:
            logger.error(f"cancel_appointment: failed to reach Node backend: {str(e)}")
            return CancelAppointmentResult(success=False, message="Could not cancel the appointment right now. Please try again.")

        if not data.get("success"):
            logger.warning(f"cancel_appointment: Node rejected cancellation: {data.get('message')}")
            return CancelAppointmentResult(success=False, message=data.get("message", "Cancellation failed."))

        logger.info(f"cancel_appointment: successfully cancelled appointment={appointment_id}")
        return CancelAppointmentResult(success=True, message="Appointment cancelled successfully.")

    return cancel_appointment