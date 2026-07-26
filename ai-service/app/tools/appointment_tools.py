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
    RescheduleAppointmentResult,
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

def make_reschedule_appointment_tool(user_token: str):
    """
    Factory for a tool that reschedules an existing appointment by composing
    a lookup, a cancel, and a book_appointment call. Not atomic — if the new
    slot fails to book after the old one is cancelled, the patient is left
    with no appointment and must be told clearly so they can rebook manually.
    """

    @tool
    async def reschedule_appointment(appointment_id: str, new_slot_date: str, new_slot_time: str) -> RescheduleAppointmentResult:
        """
        Reschedule an existing appointment to a new date/time, keeping the same doctor.
        appointment_id must be a real ID from a prior list_my_appointments call.
        new_slot_date must be in the format day_month_year (no zero-padding), e.g. '26_7_2026'.
        new_slot_time must exactly match a slot returned by a prior check_slots call for
        that doctor, e.g. '10:00 AM'. Never invent or guess the appointment_id.
        """
        # Step 1: find the doctor for this appointment
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get(
                    f"{settings.node_api_base_url}/api/user/MyAppointment",
                    headers={"token": user_token},
                )
                data = response.json()
        except httpx.HTTPError as e:
            logger.error(f"reschedule_appointment: failed to fetch appointments: {str(e)}")
            return RescheduleAppointmentResult(success=False, message="Could not look up your appointment right now.")

        if not data.get("success"):
            return RescheduleAppointmentResult(success=False, message="Could not look up your appointment.")

        matching = next((a for a in data.get("appointments", []) if a.get("_id") == appointment_id), None)
        if not matching:
            return RescheduleAppointmentResult(success=False, message="Appointment not found. Please check the ID and try again.")

        if matching.get("cancelled"):
            return RescheduleAppointmentResult(success=False, message="That appointment is already cancelled and cannot be rescheduled.")

        doctor_id = matching.get("docId")

        # Step 2: validate the new slot isn't in the past (same logic as book_appointment)
        try:
            day, month, year = map(int, new_slot_date.split('_'))
            time_part, meridiem = new_slot_time.split(' ')
            hour, minute = map(int, time_part.split(':'))
            if meridiem.upper() == 'PM' and hour != 12:
                hour += 12
            if meridiem.upper() == 'AM' and hour == 12:
                hour = 0
            requested_dt = datetime(year, month, day, hour, minute)
        except (ValueError, IndexError):
            return RescheduleAppointmentResult(success=False, message="Invalid new date or time format.")

        if requested_dt < datetime.now():
            return RescheduleAppointmentResult(success=False, message="That time has already passed. Please choose a future date and time.")

        # Step 3: cancel the old appointment
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                cancel_response = await client.post(
                    f"{settings.node_api_base_url}/api/user/cancel-appointment",
                    json={"appointmentId": appointment_id},
                    headers={"token": user_token},
                )
                cancel_data = cancel_response.json()
        except httpx.HTTPError as e:
            logger.error(f"reschedule_appointment: failed to cancel old slot: {str(e)}")
            return RescheduleAppointmentResult(success=False, message="Could not reschedule right now. Your original appointment is unchanged.")

        if not cancel_data.get("success"):
            logger.warning(f"reschedule_appointment: cancel step failed: {cancel_data.get('message')}")
            return RescheduleAppointmentResult(success=False, message="Could not cancel your original slot, so nothing was changed.")

        # Step 4: book the new slot
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                book_response = await client.post(
                    f"{settings.node_api_base_url}/api/user/book-appointment",
                    json={"docId": doctor_id, "slotDate": new_slot_date, "slotTime": new_slot_time},
                    headers={"token": user_token},
                )
                book_data = book_response.json()
        except httpx.HTTPError as e:
            logger.error(f"reschedule_appointment: failed to book new slot after cancelling old one: {str(e)}")
            return RescheduleAppointmentResult(
                success=False,
                message="Your original appointment was cancelled, but I couldn't book the new time. Please book a new appointment manually — I'm sorry for the inconvenience."
            )

        if not book_data.get("success"):
            logger.warning(f"reschedule_appointment: book step failed after cancel: {book_data.get('message')}")
            return RescheduleAppointmentResult(
                success=False,
                message=f"Your original appointment was cancelled, but the new slot could not be booked ({book_data.get('message', 'unknown error')}). Please book a new appointment manually."
            )

        logger.info(f"reschedule_appointment: successfully rescheduled {appointment_id} to {new_slot_date} {new_slot_time}")
        return RescheduleAppointmentResult(success=True, message="Your appointment has been rescheduled successfully.")

    return reschedule_appointment