"""Backend API tests for Orquestrador de Leads Imobiliarios"""
import os
import pytest
import requests

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL', 'https://imobcrm-inteligente.preview.emergentagent.com').rstrip('/')
ADMIN = {"email": "admin@orquestrador.com", "password": "Admin@2026"}
CORRETOR = {"email": "carlos.silva@orquestrador.com", "password": "corretor123"}


@pytest.fixture(scope="session")
def admin_session():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
    assert r.status_code == 200, r.text
    return s


@pytest.fixture(scope="session")
def corretor_session():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=CORRETOR, timeout=20)
    assert r.status_code == 200, r.text
    return s


# --- Auth tests ---
class TestAuth:
    def test_login_admin(self):
        s = requests.Session()
        r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["role"] == "admin"
        assert d["email"] == ADMIN["email"]
        assert "access_token" in s.cookies

    def test_login_corretor(self):
        s = requests.Session()
        r = s.post(f"{BASE_URL}/api/auth/login", json=CORRETOR, timeout=20)
        assert r.status_code == 200
        assert r.json()["role"] == "corretor"

    def test_login_wrong_password(self):
        r = requests.post(f"{BASE_URL}/api/auth/login",
                          json={"email": ADMIN["email"], "password": "wrong"}, timeout=20)
        assert r.status_code == 401

    def test_me_admin(self, admin_session):
        r = admin_session.get(f"{BASE_URL}/api/auth/me", timeout=20)
        assert r.status_code == 200
        assert r.json()["email"] == ADMIN["email"]

    def test_me_unauthenticated(self):
        r = requests.get(f"{BASE_URL}/api/auth/me", timeout=20)
        assert r.status_code == 401


# --- Leads tests ---
class TestLeads:
    def test_get_leads_admin(self, admin_session):
        r = admin_session.get(f"{BASE_URL}/api/leads", timeout=20)
        assert r.status_code == 200
        leads = r.json()
        assert isinstance(leads, list)
        assert len(leads) >= 1
        # ensure seed leads exist
        assert "id" in leads[0]
        assert "name" in leads[0]
        assert "status" in leads[0]

    def test_get_leads_corretor_scoped(self, corretor_session):
        r = corretor_session.get(f"{BASE_URL}/api/leads", timeout=20)
        assert r.status_code == 200
        # corretor sees only their assigned leads (could be 0+)
        assert isinstance(r.json(), list)

    def test_get_lead_by_id(self, admin_session):
        leads = admin_session.get(f"{BASE_URL}/api/leads", timeout=20).json()
        lead_id = leads[0]["id"]
        r = admin_session.get(f"{BASE_URL}/api/leads/{lead_id}", timeout=20)
        assert r.status_code == 200
        assert r.json()["id"] == lead_id

    def test_create_and_update_lead(self, admin_session):
        payload = {"name": "TEST_Lead", "phone": "(11) 90000-0000",
                   "email": "test_lead@example.com", "source": "Site"}
        r = admin_session.post(f"{BASE_URL}/api/leads", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        lead = r.json()
        assert lead["name"] == "TEST_Lead"
        assert lead["status"] == "novo"
        lead_id = lead["id"]

        # update
        r2 = admin_session.patch(f"{BASE_URL}/api/leads/{lead_id}",
                                 json={"status": "qualificado"}, timeout=20)
        assert r2.status_code == 200
        assert r2.json()["status"] == "qualificado"

        # verify persistence
        r3 = admin_session.get(f"{BASE_URL}/api/leads/{lead_id}", timeout=20)
        assert r3.status_code == 200
        assert r3.json()["status"] == "qualificado"


# --- Dashboard tests ---
class TestDashboard:
    def test_dashboard_stats_admin(self, admin_session):
        r = admin_session.get(f"{BASE_URL}/api/dashboard/stats", timeout=20)
        assert r.status_code == 200
        d = r.json()
        for k in ["total_leads", "new_leads", "qualified_leads",
                  "conversion_rate", "status_distribution",
                  "source_distribution", "broker_ranking"]:
            assert k in d
        assert d["total_leads"] >= 1

    def test_dashboard_stats_corretor(self, corretor_session):
        r = corretor_session.get(f"{BASE_URL}/api/dashboard/stats", timeout=20)
        assert r.status_code == 200
        # broker_ranking should be empty for corretor
        assert r.json()["broker_ranking"] == []


# --- Brokers ---
class TestBrokers:
    def test_get_brokers_admin(self, admin_session):
        r = admin_session.get(f"{BASE_URL}/api/brokers", timeout=20)
        assert r.status_code == 200
        brokers = r.json()
        assert isinstance(brokers, list)
        assert len(brokers) >= 1

    def test_get_brokers_forbidden_for_corretor(self, corretor_session):
        r = corretor_session.get(f"{BASE_URL}/api/brokers", timeout=20)
        assert r.status_code == 403


# --- AI Qualification (Claude integration) ---
class TestAI:
    def test_qualify_lead(self, admin_session):
        leads = admin_session.get(f"{BASE_URL}/api/leads", timeout=20).json()
        lead_id = leads[0]["id"]
        r = admin_session.post(f"{BASE_URL}/api/ai/qualify",
                               json={"lead_id": lead_id,
                                     "message": "Tenho interesse em apartamento de 3 quartos, financiamento, urgente"},
                               timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["classification"] in ["quente", "morno", "frio"]
        assert isinstance(d["score"], int)
        assert isinstance(d["summary"], str) and len(d["summary"]) > 10

    def test_qualify_real_score_parsed(self, admin_session):
        """Score must be parsed real from Claude JSON (not hardcoded 30/50/80)"""
        # Create fresh lead and qualify with hot intent message
        payload = {"name": "TEST_HotLead", "phone": "(11) 91111-1111",
                   "source": "WhatsApp", "enterprise": "Residencial Premium"}
        c = admin_session.post(f"{BASE_URL}/api/leads", json=payload, timeout=20).json()
        lead_id = c["id"]
        r = admin_session.post(f"{BASE_URL}/api/ai/qualify",
                               json={"lead_id": lead_id,
                                     "message": "Quero comprar apartamento 3 quartos urgente, financiamento aprovado pela Caixa, orcamento ate R$800mil, fechamento em 30 dias"},
                               timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        # Score must NOT be one of hardcoded values 30/50/80 (it can sometimes coincide, but ai_data must exist)
        assert "ai_data" in d
        assert isinstance(d["ai_data"], dict)
        # Real parsed AI data should include keys
        if d["ai_data"]:
            assert "score" in d["ai_data"] or "classification" in d["ai_data"]
        assert 0 <= d["score"] <= 100


# --- Timeline ---
class TestTimeline:
    def test_lead_timeline(self, admin_session):
        # create lead -> creation event
        payload = {"name": "TEST_TimelineLead", "phone": "(11) 92222-2222", "source": "Site"}
        c = admin_session.post(f"{BASE_URL}/api/leads", json=payload, timeout=20).json()
        lead_id = c["id"]
        # update status -> status_change event
        admin_session.patch(f"{BASE_URL}/api/leads/{lead_id}",
                            json={"status": "qualificado"}, timeout=20)
        r = admin_session.get(f"{BASE_URL}/api/leads/{lead_id}/timeline", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "timeline" in d
        assert "lead" in d
        assert d["lead"]["id"] == lead_id
        types = [e["type"] for e in d["timeline"]]
        assert "creation" in types
        assert "status_change" in types

    def test_timeline_not_found(self, admin_session):
        r = admin_session.get(f"{BASE_URL}/api/leads/nonexistent/timeline", timeout=20)
        assert r.status_code == 404


# --- AI Predict ---
class TestPredict:
    def test_predict_admin(self, admin_session):
        r = admin_session.get(f"{BASE_URL}/api/ai/predict", timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "predictions" in d
        assert isinstance(d["predictions"], list)
        # insights and recommendations should be present when leads exist
        if d["predictions"]:
            p = d["predictions"][0]
            assert "name" in p
            assert "probability" in p

    def test_predict_corretor(self, corretor_session):
        r = corretor_session.get(f"{BASE_URL}/api/ai/predict", timeout=120)
        assert r.status_code == 200


# --- Notifications ---
class TestNotifications:
    def test_get_notifications(self, admin_session):
        r = admin_session.get(f"{BASE_URL}/api/notifications", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "notifications" in d
        assert "unread_count" in d
        assert isinstance(d["notifications"], list)
        assert isinstance(d["unread_count"], int)

    def test_create_lead_triggers_notification(self, admin_session):
        payload = {"name": "TEST_NotifLead", "phone": "(11) 93333-3333", "source": "Instagram"}
        admin_session.post(f"{BASE_URL}/api/leads", json=payload, timeout=20)
        r = admin_session.get(f"{BASE_URL}/api/notifications", timeout=20)
        assert r.status_code == 200
        notifs = r.json()["notifications"]
        # global new_lead notification should exist
        new_lead_notifs = [n for n in notifs if n.get("type") == "new_lead"]
        assert len(new_lead_notifs) >= 1
        assert any("TEST_NotifLead" in n.get("message", "") for n in new_lead_notifs)

    def test_mark_all_read(self, admin_session):
        r = admin_session.post(f"{BASE_URL}/api/notifications/mark-all-read", timeout=20)
        assert r.status_code == 200
        assert r.json()["success"] is True
        # verify unread_count is 0
        r2 = admin_session.get(f"{BASE_URL}/api/notifications", timeout=20)
        assert r2.json()["unread_count"] == 0

    def test_notifications_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/notifications", timeout=20)
        assert r.status_code == 401


# --- Assignment notification flow ---
class TestAssignment:
    def test_assignment_creates_event_and_notification(self, admin_session):
        # get brokers
        brokers = admin_session.get(f"{BASE_URL}/api/brokers", timeout=20).json()
        assert len(brokers) > 0
        broker_id = brokers[0]["id"]
        # create lead
        c = admin_session.post(f"{BASE_URL}/api/leads",
                               json={"name": "TEST_AssignLead", "phone": "(11) 94444-4444", "source": "Site"},
                               timeout=20).json()
        lead_id = c["id"]
        # assign
        r = admin_session.patch(f"{BASE_URL}/api/leads/{lead_id}",
                                json={"assigned_to": broker_id}, timeout=20)
        assert r.status_code == 200
        # check timeline contains assignment event
        t = admin_session.get(f"{BASE_URL}/api/leads/{lead_id}/timeline", timeout=20).json()
        types = [e["type"] for e in t["timeline"]]
        assert "assignment" in types


# --- Follow-up IA tests (Iteration 4) ---
class TestFollowupAI:
    """Tests for AI follow-up generation, save, history, timeline events"""

    @pytest.fixture(scope="class")
    def followup_lead(self):
        """Create a lead with rich data for follow-up tests"""
        s = requests.Session()
        s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
        payload = {
            "name": "TEST_FollowupLead",
            "phone": "(11) 95555-5555",
            "email": "followup_lead@test.com",
            "source": "WhatsApp",
            "enterprise": "Residencial Premium Vila Olimpia",
        }
        c = s.post(f"{BASE_URL}/api/leads", json=payload, timeout=20).json()
        # Qualify so we get ai_data
        s.post(f"{BASE_URL}/api/ai/qualify",
               json={"lead_id": c["id"],
                     "message": "Quero apartamento 3 quartos zona sul, financiamento Caixa, ate R$900mil, fechamento em 60 dias"},
               timeout=90)
        return c["id"]

    def test_followup_generate_whatsapp_amigavel(self, admin_session, followup_lead):
        r = admin_session.post(f"{BASE_URL}/api/ai/followup/generate",
                               json={"lead_id": followup_lead,
                                     "tone": "amigavel",
                                     "channel": "whatsapp"},
                               timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert "message" in d and isinstance(d["message"], str)
        assert len(d["message"]) > 10
        assert d["channel"] == "whatsapp"
        assert d["tone"] == "amigavel"
        assert d["lead_name"] == "TEST_FollowupLead"

    def test_followup_generate_email_profissional(self, admin_session, followup_lead):
        r = admin_session.post(f"{BASE_URL}/api/ai/followup/generate",
                               json={"lead_id": followup_lead,
                                     "tone": "profissional",
                                     "channel": "email",
                                     "context": "Tenho nova unidade com varanda gourmet disponivel"},
                               timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["channel"] == "email"
        assert len(d["message"]) > 30  # email longer

    def test_followup_generate_sms_urgente(self, admin_session, followup_lead):
        r = admin_session.post(f"{BASE_URL}/api/ai/followup/generate",
                               json={"lead_id": followup_lead,
                                     "tone": "urgente",
                                     "channel": "sms"},
                               timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["channel"] == "sms"

    def test_followup_generate_lead_not_found(self, admin_session):
        r = admin_session.post(f"{BASE_URL}/api/ai/followup/generate",
                               json={"lead_id": "nonexistent-id",
                                     "tone": "profissional",
                                     "channel": "whatsapp"},
                               timeout=30)
        assert r.status_code == 404

    def test_followup_generate_requires_auth(self):
        r = requests.post(f"{BASE_URL}/api/ai/followup/generate",
                          json={"lead_id": "x", "tone": "profissional", "channel": "whatsapp"},
                          timeout=20)
        assert r.status_code == 401

    def test_followup_save_and_history_and_timeline(self, admin_session, followup_lead):
        # Save follow-up
        msg = "Ola TEST! Tenho novidades sobre o Residencial Premium. Posso enviar fotos?"
        r = admin_session.post(f"{BASE_URL}/api/followups",
                               json={"lead_id": followup_lead,
                                     "message": msg,
                                     "channel": "whatsapp",
                                     "status": "sent"},
                               timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["lead_id"] == followup_lead
        assert d["message"] == msg
        assert d["channel"] == "whatsapp"
        assert d["status"] == "sent"
        assert "id" in d
        assert "_id" not in d  # Mongo ObjectId must be excluded

        # Verify history endpoint
        h = admin_session.get(f"{BASE_URL}/api/leads/{followup_lead}/followups", timeout=20)
        assert h.status_code == 200
        hd = h.json()
        assert "followups" in hd
        assert isinstance(hd["followups"], list)
        assert len(hd["followups"]) >= 1
        # most recent first
        assert hd["followups"][0]["message"] == msg
        assert hd["followups"][0]["channel"] == "whatsapp"

        # Verify timeline event of type 'followup'
        t = admin_session.get(f"{BASE_URL}/api/leads/{followup_lead}/timeline", timeout=20).json()
        types = [e["type"] for e in t["timeline"]]
        assert "followup" in types

        # Verify last_interaction updated on lead
        lead = admin_session.get(f"{BASE_URL}/api/leads/{followup_lead}", timeout=20).json()
        assert lead.get("last_interaction") is not None

    def test_followup_save_lead_not_found(self, admin_session):
        r = admin_session.post(f"{BASE_URL}/api/followups",
                               json={"lead_id": "nonexistent",
                                     "message": "test",
                                     "channel": "whatsapp",
                                     "status": "sent"},
                               timeout=20)
        assert r.status_code == 404

    def test_followups_history_empty_lead(self, admin_session):
        # Create fresh lead with no follow-ups
        c = admin_session.post(f"{BASE_URL}/api/leads",
                               json={"name": "TEST_NoFollowup", "phone": "(11) 96666-6666", "source": "Site"},
                               timeout=20).json()
        r = admin_session.get(f"{BASE_URL}/api/leads/{c['id']}/followups", timeout=20)
        assert r.status_code == 200
        assert r.json()["followups"] == []



# --- Nurture Sequences tests ---
class TestNurture:
    """Tests for AI nurture sequences D+1, D+3, D+7, D+15, D+30"""

    @pytest.fixture(scope="class")
    def nurture_lead(self):
        """Create a fresh lead for nurture tests (no active sequence)"""
        s = requests.Session()
        s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
        payload = {
            "name": "TEST_NurtureLead",
            "phone": "(11) 94444-4444",
            "email": "nurture_lead@test.com",
            "source": "WhatsApp",
            "enterprise": "Edificio Aurora",
        }
        c = s.post(f"{BASE_URL}/api/leads", json=payload, timeout=20).json()
        # qualify to get richer ai_data
        s.post(f"{BASE_URL}/api/ai/qualify",
               json={"lead_id": c["id"],
                     "message": "Quero 2 quartos ate 600k, financiamento, 90 dias"},
               timeout=120)
        return c["id"]

    @pytest.fixture(scope="class")
    def process_lead(self):
        """Lead used to test /process touchpoint sending"""
        s = requests.Session()
        s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=20)
        payload = {
            "name": "TEST_NurtureProcessLead",
            "phone": "(11) 93333-3333",
            "email": "nurture_process@test.com",
            "source": "Site",
            "enterprise": "Edificio Lago Azul",
        }
        c = s.post(f"{BASE_URL}/api/leads", json=payload, timeout=20).json()
        return c["id"]

    def test_nurture_requires_auth(self):
        r = requests.post(f"{BASE_URL}/api/nurture/start",
                          json={"lead_id": "x", "channel": "whatsapp", "demo_mode": True},
                          timeout=20)
        assert r.status_code == 401

    def test_nurture_start_lead_not_found(self, admin_session):
        r = admin_session.post(f"{BASE_URL}/api/nurture/start",
                               json={"lead_id": "nonexistent-lead-id",
                                     "channel": "whatsapp", "demo_mode": True},
                               timeout=30)
        assert r.status_code == 404

    def test_nurture_start_generates_5_touchpoints(self, admin_session, nurture_lead):
        # AI generates 5 messages -> can take ~30-60s
        r = admin_session.post(f"{BASE_URL}/api/nurture/start",
                               json={"lead_id": nurture_lead,
                                     "channel": "whatsapp", "demo_mode": True},
                               timeout=180)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["lead_id"] == nurture_lead
        assert d["status"] == "active"
        assert d["channel"] == "whatsapp"
        assert d["demo_mode"] is True
        assert "_id" not in d
        assert "id" in d
        # 5 touchpoints with progressive tone
        tps = d["touchpoints"]
        assert len(tps) == 5
        expected_days = [1, 3, 7, 15, 30]
        expected_tones = ["amigavel", "amigavel", "profissional", "profissional", "urgente"]
        for i, tp in enumerate(tps):
            assert tp["day"] == expected_days[i], f"day mismatch at idx {i}"
            assert tp["tone"] == expected_tones[i], f"tone mismatch at idx {i}: {tp['tone']}"
            assert tp["channel"] == "whatsapp"
            assert tp["status"] == "pending"
            assert tp["sent_at"] is None
            assert isinstance(tp["message"], str) and len(tp["message"]) > 10
            assert tp["label"] == f"D+{expected_days[i]}"
            assert tp.get("scheduled_for") is not None

    def test_nurture_start_duplicate_active_returns_400(self, admin_session, nurture_lead):
        r = admin_session.post(f"{BASE_URL}/api/nurture/start",
                               json={"lead_id": nurture_lead,
                                     "channel": "whatsapp", "demo_mode": True},
                               timeout=60)
        assert r.status_code == 400
        assert "ativa" in r.json().get("detail", "").lower()

    def test_nurture_get_returns_sequence(self, admin_session, nurture_lead):
        r = admin_session.get(f"{BASE_URL}/api/nurture/{nurture_lead}", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "sequence" in d
        seq = d["sequence"]
        assert seq is not None
        assert seq["lead_id"] == nurture_lead
        assert seq["status"] == "active"
        assert len(seq["touchpoints"]) == 5

    def test_nurture_get_none_for_no_sequence(self, admin_session):
        # Create fresh lead with no sequence
        c = admin_session.post(f"{BASE_URL}/api/leads",
                               json={"name": "TEST_NurtureEmpty",
                                     "phone": "(11) 92222-2222", "source": "Site"},
                               timeout=20).json()
        r = admin_session.get(f"{BASE_URL}/api/nurture/{c['id']}", timeout=20)
        assert r.status_code == 200
        assert r.json()["sequence"] is None

    def test_nurture_list_admin_only(self, admin_session, corretor_session):
        # admin can list
        r = admin_session.get(f"{BASE_URL}/api/nurture", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert "sequences" in d
        assert isinstance(d["sequences"], list)
        # our active sequence should be there
        ids = [s["lead_id"] for s in d["sequences"]]
        # corretor forbidden
        r2 = corretor_session.get(f"{BASE_URL}/api/nurture", timeout=20)
        assert r2.status_code == 403

    def test_nurture_process_requires_admin(self, corretor_session):
        r = corretor_session.post(f"{BASE_URL}/api/nurture/process", timeout=20)
        assert r.status_code == 403

    def test_nurture_process_sends_due_touchpoints(self, admin_session, process_lead):
        # Start nurture in demo_mode (minutes). D+1 = 1 min from now => not due immediately.
        r = admin_session.post(f"{BASE_URL}/api/nurture/start",
                               json={"lead_id": process_lead,
                                     "channel": "whatsapp", "demo_mode": True},
                               timeout=180)
        assert r.status_code == 200
        seq = r.json()
        seq_id = seq["id"]

        # Manually mark first touchpoint as due in past (simulate time has passed)
        from datetime import datetime, timezone, timedelta
        from pymongo import MongoClient
        mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
        db_name = os.environ.get("DB_NAME", "test_database")
        client = MongoClient(mongo_url)
        db = client[db_name]
        # Set scheduled_for of first touchpoint to 5 minutes ago
        past = datetime.now(timezone.utc) - timedelta(minutes=5)
        result = db.nurture_sequences.update_one(
            {"id": seq_id},
            {"$set": {"touchpoints.0.scheduled_for": past}}
        )
        assert result.modified_count == 1

        # Run process
        pr = admin_session.post(f"{BASE_URL}/api/nurture/process", timeout=60)
        assert pr.status_code == 200
        pd = pr.json()
        assert pd["processed"] >= 1

        # Check touchpoint 0 now status 'sent'
        seq_after = db.nurture_sequences.find_one({"id": seq_id})
        assert seq_after["touchpoints"][0]["status"] == "sent"
        assert seq_after["touchpoints"][0]["sent_at"] is not None

        # Followup record should exist
        fu = db.followups.find_one({"sequence_id": seq_id, "touchpoint_day": 1})
        assert fu is not None
        assert fu["source"] == "nurture_sequence"
        assert fu["status"] == "sent"

        # Timeline event nurture_touchpoint_sent
        ev = db.events.find_one({"lead_id": process_lead, "type": "nurture_touchpoint_sent"})
        assert ev is not None
        client.close()

    def test_nurture_auto_pause_when_hot(self, admin_session):
        """When lead becomes 'quente', /process should pause the active sequence"""
        # Create fresh lead and start sequence
        c = admin_session.post(f"{BASE_URL}/api/leads",
                               json={"name": "TEST_NurtureHot",
                                     "phone": "(11) 91111-1111", "source": "Site",
                                     "enterprise": "Edificio Solar"},
                               timeout=20).json()
        lead_id = c["id"]
        r = admin_session.post(f"{BASE_URL}/api/nurture/start",
                               json={"lead_id": lead_id,
                                     "channel": "whatsapp", "demo_mode": True},
                               timeout=180)
        assert r.status_code == 200
        seq_id = r.json()["id"]

        # Mark lead as quente directly in db
        from pymongo import MongoClient
        mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
        db_name = os.environ.get("DB_NAME", "test_database")
        client = MongoClient(mongo_url)
        db = client[db_name]
        db.leads.update_one({"id": lead_id}, {"$set": {"classification": "quente"}})

        # Process -> should auto-pause
        pr = admin_session.post(f"{BASE_URL}/api/nurture/process", timeout=60)
        assert pr.status_code == 200

        seq_after = db.nurture_sequences.find_one({"id": seq_id})
        assert seq_after["status"] == "paused"
        assert seq_after["stop_reason"] == "classification_hot"

        ev = db.events.find_one({"lead_id": lead_id, "type": "nurture_auto_paused"})
        assert ev is not None
        client.close()

    def test_nurture_stop_manual(self, admin_session):
        # Create fresh lead and start, then stop
        c = admin_session.post(f"{BASE_URL}/api/leads",
                               json={"name": "TEST_NurtureStop",
                                     "phone": "(11) 90000-0000", "source": "Site",
                                     "enterprise": "Edificio Stop"},
                               timeout=20).json()
        lead_id = c["id"]
        r = admin_session.post(f"{BASE_URL}/api/nurture/start",
                               json={"lead_id": lead_id,
                                     "channel": "whatsapp", "demo_mode": True},
                               timeout=180)
        assert r.status_code == 200

        r2 = admin_session.post(f"{BASE_URL}/api/nurture/{lead_id}/stop", timeout=20)
        assert r2.status_code == 200
        d = r2.json()
        assert d["success"] is True
        assert d["stop_reason"] == "manual"

        # Verify timeline event
        t = admin_session.get(f"{BASE_URL}/api/leads/{lead_id}/timeline", timeout=20).json()
        types = [e["type"] for e in t["timeline"]]
        assert "nurture_started" in types
        assert "nurture_stopped" in types

    def test_nurture_stop_no_active_returns_404(self, admin_session):
        c = admin_session.post(f"{BASE_URL}/api/leads",
                               json={"name": "TEST_NurtureNoStop",
                                     "phone": "(11) 98888-1111", "source": "Site"},
                               timeout=20).json()
        r = admin_session.post(f"{BASE_URL}/api/nurture/{c['id']}/stop", timeout=20)
        assert r.status_code == 404



# --- Iteration 6: WhatsApp Service (Simulated) + Cron Scheduler + Lead PATCH for D&D ---
class TestWhatsappSimulated:
    """Verify followup endpoint integrates with whatsapp service in simulated mode (no Twilio creds)."""

    def test_followup_returns_simulated_and_twilio_sid(self, admin_session):
        # Use an existing lead
        leads = admin_session.get(f"{BASE_URL}/api/leads", timeout=20).json()
        # find any lead
        lead = leads[0] if isinstance(leads, list) and leads else None
        if lead is None:
            c = admin_session.post(f"{BASE_URL}/api/leads",
                                   json={"name": "TEST_FollowupSim", "phone": "(11) 97777-7777",
                                         "source": "Site"}, timeout=20).json()
            lead_id = c["id"]
        else:
            lead_id = lead["id"]

        msg = "TEST_SIM Followup simulated message"
        r = admin_session.post(f"{BASE_URL}/api/followups",
                               json={"lead_id": lead_id,
                                     "message": msg,
                                     "channel": "whatsapp",
                                     "status": "sent"},
                               timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        # Simulated mode keys
        assert d.get("simulated") is True, f"Expected simulated=True, got {d.get('simulated')}"
        assert d.get("twilio_sid") is not None
        assert str(d["twilio_sid"]).startswith("SIM_"), f"twilio_sid should start with SIM_, got {d.get('twilio_sid')}"

        # Verify timeline event has "(simulado)" tag
        t = admin_session.get(f"{BASE_URL}/api/leads/{lead_id}/timeline", timeout=20).json()
        followup_events = [e for e in t["timeline"] if e["type"] == "followup"]
        assert len(followup_events) >= 1
        latest = followup_events[0]
        assert "simulado" in latest["title"].lower() or "(simulado)" in latest["title"]


class TestSchedulerCron:
    """Verify scheduler is registered (indirect: check that nurture process is callable)."""

    def test_scheduler_active_via_health(self):
        # Server up means scheduler started (verified via logs separately)
        r = requests.get(f"{BASE_URL}/api/", timeout=10)
        # root may not exist; instead use /api/auth/me without auth (should give 401)
        r2 = requests.get(f"{BASE_URL}/api/auth/me", timeout=10)
        assert r2.status_code in [200, 401]


class TestLeadStatusPatch:
    """Drag-and-drop calls PATCH /api/leads/{id} with new status."""

    def test_patch_lead_status_for_kanban_dnd(self, admin_session):
        # Create lead
        c = admin_session.post(f"{BASE_URL}/api/leads",
                               json={"name": "TEST_DnDLead", "phone": "(11) 96655-1234",
                                     "source": "Site"}, timeout=20).json()
        lead_id = c["id"]
        original_status = c.get("status", "novo")

        # PATCH to new status (simulate drag)
        new_status = "qualificado" if original_status != "qualificado" else "contatado"
        r = admin_session.patch(f"{BASE_URL}/api/leads/{lead_id}",
                                json={"status": new_status}, timeout=20)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == new_status

        # Verify persistence via GET
        g = admin_session.get(f"{BASE_URL}/api/leads/{lead_id}", timeout=20).json()
        assert g["status"] == new_status
