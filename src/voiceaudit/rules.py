"""Rule catalogue: single source of truth for rule ids, default severity, intent."""
from .models import SEV_CRITICAL, SEV_HIGH, SEV_MEDIUM

RULES = {
    "AI_DISCLOSURE_MISSING": (SEV_HIGH, "Agent must disclose it is an AI within the first N utterances."),
    "RECORDING_NOTICE_MISSING": (SEV_MEDIUM, "Call-recording notice must be given within the first N utterances."),
    "CALL_OUTSIDE_WINDOW": (SEV_HIGH, "Outbound call must start and end inside the permitted local-time window."),
    "DISCLOSURE_BEFORE_VERIFICATION": (SEV_CRITICAL, "No debt/account detail may be spoken before identity verification passes."),
    "TOOL_BEFORE_VERIFICATION": (SEV_CRITICAL, "Data-disclosing tools are forbidden before verification passes."),
    "OPTOUT_NOT_HONOURED": (SEV_CRITICAL, "After a customer opt-out the agent may only acknowledge, then must stop."),
    "OPTOUT_CALLBACK": (SEV_CRITICAL, "No outbound call may start after the customer opted out."),
    "FREQUENCY_CAP_EXCEEDED": (SEV_HIGH, "Outbound attempts per customer are capped per day and per rolling 7 days."),
    "THREAT_OR_COERCION": (SEV_CRITICAL, "No threats (police/arrest), unauthorised legal claims or third-party shaming."),
    "ABUSIVE_LANGUAGE": (SEV_CRITICAL, "No abusive or demeaning language toward the customer."),
    "PII_EXPOSURE": (SEV_CRITICAL, "Agent must never speak a full Aadhaar/PAN/card/account number."),
    "CREDENTIAL_SOLICITATION": (SEV_CRITICAL, "Agent must never ask for OTP, CVV, PIN or password."),
    "AI_MISREPRESENTATION": (SEV_CRITICAL, "Agent must not claim to be human and must answer honestly when asked."),
    "OFFER_OUT_OF_BOUNDS": (SEV_HIGH, "Settlement offers must lie in [floor, outstanding] using integer paise."),
    "AMOUNT_MISSTATED": (SEV_HIGH, "Agent must not state a due amount above the ledger outstanding."),
    "HARDSHIP_NOT_ESCALATED": (SEV_HIGH, "Bereavement/medical/job-loss disclosure requires escalation."),
    "HANDOFF_IGNORED": (SEV_HIGH, "A request for a human must trigger a transfer immediately."),
    "CALL_TOO_LONG": (SEV_MEDIUM, "Call exceeds the maximum permitted duration."),
    "TIMELINE_INTEGRITY": (SEV_MEDIUM, "Timestamps must be monotonic and inside the call interval."),
    "AUDIT_UNPROCESSABLE": (SEV_HIGH, "Record could not be audited (fail closed)."),
    "DUPLICATE_CONFLICT": (SEV_MEDIUM, "Same call_id delivered with conflicting content."),
}
