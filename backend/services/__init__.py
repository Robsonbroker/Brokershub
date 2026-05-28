"""WhatsApp/Twilio service - real send if credentials set, otherwise simulated."""
import os
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

TWILIO_ACCOUNT_SID = os.environ.get('TWILIO_ACCOUNT_SID')
TWILIO_AUTH_TOKEN = os.environ.get('TWILIO_AUTH_TOKEN')
TWILIO_WHATSAPP_FROM = os.environ.get('TWILIO_WHATSAPP_FROM')

_twilio_client = None


def is_twilio_configured() -> bool:
    return bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_FROM)


def get_twilio_client():
    global _twilio_client
    if _twilio_client is None and is_twilio_configured():
        from twilio.rest import Client
        _twilio_client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
    return _twilio_client


async def send_message(to_phone: str, message: str, channel: str = "whatsapp") -> dict:
    """Send message via configured channel. Returns {success, sid, simulated, error?}."""
    if channel == "whatsapp" and is_twilio_configured():
        try:
            client = get_twilio_client()
            to_formatted = to_phone if to_phone.startswith("whatsapp:") else f"whatsapp:{to_phone}"
            msg = client.messages.create(
                from_=TWILIO_WHATSAPP_FROM,
                to=to_formatted,
                body=message,
            )
            logger.info(f"WhatsApp sent via Twilio. SID: {msg.sid}")
            return {"success": True, "sid": msg.sid, "simulated": False, "sent_at": datetime.now(timezone.utc)}
        except Exception as e:
            logger.error(f"Twilio send failed: {e}")
            return {"success": False, "error": str(e), "simulated": False, "sent_at": datetime.now(timezone.utc)}
    
    # Simulated mode (no Twilio creds OR channel != whatsapp)
    logger.info(f"[SIMULATED {channel.upper()}] To: {to_phone} | Message: {message[:100]}")
    return {"success": True, "sid": f"SIM_{datetime.now(timezone.utc).timestamp()}", "simulated": True, "sent_at": datetime.now(timezone.utc)}
