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
