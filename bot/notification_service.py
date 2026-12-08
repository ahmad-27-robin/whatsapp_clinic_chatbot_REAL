"""Clinic staff notifications for bookings and payment changes."""

from typing import Any, Dict, List

import config


class NotificationService:
    """Sends operational notices without exposing them to the patient agent."""

    def __init__(self, send_message):
        self._send_message = send_message

    def appointment_booked(self, appointment: Dict[str, Any], staff: List[Dict[str, Any]]) -> None:
        payment = appointment.get("payment_status", "pending")
        if payment == "awaiting_receipt":
            payment = "pending"
        message = (
            "New appointment booked\n\n"
            f"Patient: {appointment.get('patient_name', 'Patient')}\n"
            f"Service: {appointment.get('service')}\n"
            f"Doctor: {appointment.get('doctor', config.CLINIC_DOCTOR_NAME)}\n"
            f"Time: {appointment.get('slot_start')}\n"
            f"Reference: {appointment.get('confirmation_reference')}\n"
            f"Payment: {payment.upper()}"
        )
        for member in staff:
            if member.get("active", True):
                self._send_message(member["phone_number"], message)

    def payment_receipt_received(self, appointment: Dict[str, Any], staff: List[Dict[str, Any]]) -> None:
        message = (
            "Payment receipt received\n\n"
            f"Patient: {appointment.get('patient_name', 'Patient')}\n"
            f"Appointment: {appointment.get('confirmation_reference')}\n"
            "Status: Awaiting staff verification"
        )
        for member in staff:
            if member.get("active", True) and member.get("role") in {"doctor", "receptionist", "payment_reviewer", "admin"}:
                self._send_message(member["phone_number"], message)
