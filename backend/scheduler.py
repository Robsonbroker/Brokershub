"""APScheduler integration for cron jobs (nurture sequence processing)."""
import logging
import os
from datetime import datetime, timezone
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)

# Global scheduler instance
scheduler = AsyncIOScheduler(timezone="UTC")


async def process_nurture_job(db):
    """Job: process due nurture touchpoints automatically. Mirrors /api/nurture/process logic."""
    try:
        from services.whatsapp import send_message as send_msg
        now = datetime.now(timezone.utc)
        active = await db.nurture_sequences.find({"status": "active"}, {"_id": 0}).to_list(1000)
        processed = 0
        
        for seq in active:
            lead = await db.leads.find_one({"id": seq["lead_id"]})
            if not lead:
                continue
            
            # Check auto-pause
            auto_stop = None
            if lead.get("classification") == "quente":
                auto_stop = "classification_hot"
            else:
                responses = await db.conversations.count_documents({
                    "lead_id": seq["lead_id"],
                    "role": "lead",
                    "timestamp": {"$gt": seq["created_at"]}
                })
                if responses > 0:
                    auto_stop = "lead_responded"
            
            if auto_stop:
                await db.nurture_sequences.update_one(
                    {"id": seq["id"]},
                    {"$set": {"status": "paused", "stop_reason": auto_stop, "stopped_at": now}}
                )
                await db.events.insert_one({
                    "lead_id": seq["lead_id"],
                    "type": "nurture_auto_paused",
                    "title": "Sequência pausada automaticamente",
                    "description": "Lead respondeu" if auto_stop == "lead_responded" else "Lead virou QUENTE",
                    "user_id": "system",
                    "user_name": "Sistema (cron)",
                    "timestamp": now
                })
                continue
            
            # Process pending touchpoints
            updated_tps = list(seq["touchpoints"])
            any_changes = False
            for i, tp in enumerate(updated_tps):
                if tp["status"] == "pending":
                    sched = tp["scheduled_for"]
                    if isinstance(sched, str):
                        sched = datetime.fromisoformat(sched.replace("Z", "+00:00"))
                    if sched.tzinfo is None:
                        sched = sched.replace(tzinfo=timezone.utc)
                    
                    if sched <= now:
                        # Send via service (Twilio or simulated)
                        send_result = await send_msg(lead["phone"], tp["message"], tp["channel"])
                        
                        import uuid
                        await db.followups.insert_one({
                            "id": str(uuid.uuid4()),
                            "lead_id": seq["lead_id"],
                            "message": tp["message"],
                            "channel": tp["channel"],
                            "status": "sent" if send_result["success"] else "error",
                            "source": "nurture_sequence",
                            "sequence_id": seq["id"],
                            "touchpoint_day": tp["day"],
                            "sent_by_id": "system",
                            "sent_by_name": "Sistema (cron)",
                            "twilio_sid": send_result.get("sid"),
                            "simulated": send_result.get("simulated", True),
                            "created_at": now,
                            "sent_at": now,
                        })
                        
                        await db.events.insert_one({
                            "lead_id": seq["lead_id"],
                            "type": "nurture_touchpoint_sent",
                            "title": f"Touchpoint {tp['label']} enviado via {tp['channel']}" + (" (simulado)" if send_result.get("simulated") else " (Twilio)"),
                            "description": tp["message"][:150] + ("..." if len(tp["message"]) > 150 else ""),
                            "metadata": {"day": tp["day"], "channel": tp["channel"], "simulated": send_result.get("simulated", True)},
                            "user_id": "system",
                            "user_name": "Sistema (cron)",
                            "timestamp": now
                        })
                        
                        await db.leads.update_one(
                            {"id": seq["lead_id"]},
                            {"$set": {"last_interaction": now}}
                        )
                        
                        updated_tps[i]["status"] = "sent"
                        updated_tps[i]["sent_at"] = now
                        any_changes = True
                        processed += 1
            
            if any_changes:
                all_sent = all(tp["status"] == "sent" for tp in updated_tps)
                upd = {"touchpoints": updated_tps}
                if all_sent:
                    upd["status"] = "completed"
                    upd["stopped_at"] = now
                    upd["stop_reason"] = "all_sent"
                await db.nurture_sequences.update_one({"id": seq["id"]}, {"$set": upd})
        
        if processed > 0:
            logger.info(f"[CRON] Nurture: processed {processed} touchpoints across {len(active)} sequences")
    except Exception as e:
        logger.error(f"[CRON] Nurture job error: {e}")


def start_scheduler(db):
    """Schedule nurture processing every 1 minute."""
    if not scheduler.running:
        scheduler.add_job(
            process_nurture_job,
            IntervalTrigger(minutes=1),
            args=[db],
            id="nurture_process",
            replace_existing=True,
        )
        scheduler.start()
        logger.info("Scheduler started - nurture_process every 1min")


def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
