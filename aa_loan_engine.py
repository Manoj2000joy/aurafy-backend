from fastapi import FastAPI, HTTPException, BackgroundTasks, Header, status
from pydantic import BaseModel, Field
from typing import Dict, List, Any, Optional
from datetime import datetime
from collections import defaultdict
import requests
import os

app = FastAPI(
    title="Aurafy AA & Loan Evaluation Engine",
    version="1.0.0",
    description="Automated AA consent orchestration, statement parsing, and lender matching engine."
)

# Configuration / Environment Variables
AA_GATEWAY_URL = os.getenv("AA_GATEWAY_URL", "https://api.setu.co/data/account-aggregator")
AA_CLIENT_ID = os.getenv("AA_CLIENT_ID", "mock_client_id")
AA_CLIENT_SECRET = os.getenv("AA_CLIENT_SECRET", "mock_client_secret")

# In-memory storage for demo purposes (Use Redis or PostgreSQL in production)
CONSENT_DB: Dict[str, Dict[str, Any]] = {}

# ------------------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------------------

class InitiateConsentRequest(BaseModel):
    applicant_name: str
    phone_number: str = Field(..., pattern=r"^[6-9]\d{9}$", description="10-digit Indian phone number")
    cibil_score: int = Field(..., ge=300, le=900)
    vintage_months: int = Field(..., ge=0)
    annual_gst_turnover: float = Field(..., ge=0)

class InitiateConsentResponse(BaseModel):
    consent_id: str
    redirect_url: str
    status: str

class AAWebhookPayload(BaseModel):
    consent_id: str
    event: str  # "CONSENT_APPROVED", "CONSENT_REJECTED", "DATA_READY"
    timestamp: str

class EvaluationResult(BaseModel):
    applicant_name: str
    cibil_score: int
    parsed_banking_metrics: Dict[str, Any]
    evaluation_decision: Dict[str, Any]

# ------------------------------------------------------------------------------
# Helper & Parser Logic
# ------------------------------------------------------------------------------

def parse_rebit_aa_statement(transactions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Parses standard ReBIT AA transaction array to compute AMB and bounces."""
    monthly_balances = defaultdict(list)
    inward_bounces = 0
    outward_bounces = 0
    total_credits = 0.0

    bounce_keywords = ["INSUFFICIENT FUNDS", "BOUNCE", "NACH RET", "ECS RET", "DISHONOUR"]

    for tx in transactions:
        amount = float(tx.get("amount", 0))
        tx_type = tx.get("type")
        narration = tx.get("narration", "").upper()
        balance_after = float(tx.get("currentBalance", 0))

        tx_date_str = tx.get("transactionTimestamp", "")[:10]
        month_key = tx_date_str[:7]

        if month_key:
            monthly_balances[month_key].append(balance_after)

        if tx_type == "CREDIT":
            total_credits += amount

        if any(keyword in narration for keyword in bounce_keywords):
            if tx_type == "DEBIT":
                outward_bounces += 1
            elif tx_type == "CREDIT":
                inward_bounces += 1

    monthly_amb_list = [sum(bals) / len(bals) for bals in monthly_balances.values() if bals]
    overall_amb = sum(monthly_amb_list) / len(monthly_amb_list) if monthly_amb_list else 0.0

    return {
        "average_monthly_balance": round(overall_amb, 2),
        "total_bank_credits": round(total_credits, 2),
        "inward_bounces": inward_bounces,
        "outward_bounces": outward_bounces,
        "months_evaluated": len(monthly_balances)
    }

def evaluate_lender_match(cibil: int, vintage_months: int, turnover: float, banking: Dict[str, Any]) -> Dict[str, Any]:
    """Applies lender routing matrix based on CIBIL, vintage, and banking metrics."""
    bounces = banking.get("inward_bounces", 0) + banking.get("outward_bounces", 0)

    # 1. Hard Knockouts
    if cibil < 600 or vintage_months < 6 or bounces > 4:
        return {
            "status": "REJECT",
            "tier": "NO_FIT",
            "reason": "CIBIL below 600, business vintage under 6 months, or excessive cheque bounces."
        }

    # 2. Tier-1 Bank Routing
    if cibil >= 700 and vintage_months >= 36 and turnover >= 5000000 and bounces == 0:
        return {
            "status": "ELIGIBLE",
            "recommended_tier": "TIER_1_BANK",
            "estimated_rate_range": "11% - 16%",
            "expected_payout_pct": "1.0% - 1.5%",
            "top_partners": ["HDFC Bank", "ICICI Bank", "Axis Bank"]
        }

    # 3. Tier-2 NBFC Routing
    elif cibil >= 650 and vintage_months >= 24 and turnover >= 2000000 and bounces <= 2:
        return {
            "status": "ELIGIBLE",
            "recommended_tier": "TIER_2_NBFC",
            "estimated_rate_range": "15% - 22%",
            "expected_payout_pct": "1.5% - 2.5%",
            "top_partners": ["Bajaj Finance", "Tata Capital", "Aditya Birla Capital"]
        }

    # 4. Digital FinTech Routing
    else:
        return {
            "status": "ELIGIBLE",
            "recommended_tier": "FINTECH_DIGITAL",
            "estimated_rate_range": "18% - 28%",
            "expected_payout_pct": "2.0% - 3.5%",
            "top_partners": ["Lendingkart", "FlexiLoans", "Indifi"]
        }

# ------------------------------------------------------------------------------
# API Endpoints
# ------------------------------------------------------------------------------

@app.post("/aa/consent/initiate", response_model=InitiateConsentResponse, status_code=status.HTTP_201_CREATED)
async def initiate_consent(payload: InitiateConsentRequest):
    """
    1. Initiates an AA consent handle via the Gateway API.
    2. Stores applicant details in context.
    3. Returns webview/redirect URL for mobile/web client.
    """
    headers = {
        "x-client-id": AA_CLIENT_ID,
        "x-client-secret": AA_CLIENT_SECRET,
        "Content-Type": "application/json"
    }

    req_body = {
        "phoneNumber": payload.phone_number,
        "purpose": {
            "code": "101",
            "text": "Screening business loan eligibility for Aurafy"
        },
        "fiTypes": ["DEPOSIT"],
        "dataRange": {
            "from": "2025-08-01T00:00:00.000Z",
            "to": "2026-07-29T00:00:00.000Z"
        }
    }

    try:
        # Note: Replace with live HTTP call when client credentials are connected
        # response = requests.post(f"{AA_GATEWAY_URL}/consent", json=req_body, headers=headers)
        # data = response.json()

        # Simulated response for architecture demonstration
        mock_consent_id = f"cnt_{payload.phone_number[-4:]}_{int(datetime.now().timestamp())}"
        mock_redirect_url = f"https://aa-gateway.setu.co/consent/{mock_consent_id}"

        # Store context in DB
        CONSENT_DB[mock_consent_id] = {
            "applicant_info": payload.model_dump(),
            "status": "PENDING",
            "created_at": datetime.now().isoformat()
        }

        return InitiateConsentResponse(
            consent_id=mock_consent_id,
            redirect_url=mock_redirect_url,
            status="PENDING"
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to initiate AA consent: {str(e)}")

@app.post("/aa/webhook", status_code=status.HTTP_200_OK)
async def handle_aa_webhook(
    payload: AAWebhookPayload,
    x_signature: Optional[str] = Header(None)
):
    """
    2. Receives asynchronous callbacks from AA Gateway when applicant approves/rejects consent.
    """
    consent_id = payload.consent_id

    if consent_id not in CONSENT_DB:
        raise HTTPException(status_code=404, detail="Consent ID not found")

    # Update local consent state
    CONSENT_DB[consent_id]["status"] = payload.event
    CONSENT_DB[consent_id]["updated_at"] = payload.timestamp

    return {"status": "SUCCESS", "message": f"Consent state updated to {payload.event}"}

@app.post("/aa/evaluate/{consent_id}", response_model=EvaluationResult)
async def evaluate_application(consent_id: str):
    """
    3. Fetches financial statements via AA API, runs ReBIT parsing, and outputs lender eligibility.
    """
    if consent_id not in CONSENT_DB:
        raise HTTPException(status_code=404, detail="Consent ID not found in database.")

    record = CONSENT_DB[consent_id]

    if record["status"] not in ["CONSENT_APPROVED", "DATA_READY", "PENDING"]: # Included PENDING for manual testing
        raise HTTPException(status_code=400, detail=f"Cannot evaluate application. Current status: {record['status']}")

    # Simulated ReBIT transaction payload fetched from AA Gateway API
    mock_transactions = [
        {"transactionTimestamp": "2026-05-10T11:00:00Z", "amount": 250000, "type": "CREDIT", "currentBalance": 310000, "narration": "NEFT from client ABC"},
        {"transactionTimestamp": "2026-05-15T09:30:00Z", "amount": 500, "type": "DEBIT", "currentBalance": 309500, "narration": "INSUFFICIENT FUNDS EMI BOUNCE"},
        {"transactionTimestamp": "2026-06-01T10:00:00Z", "amount": 180000, "type": "CREDIT", "currentBalance": 489500, "narration": "IMPS settlement"},
        {"transactionTimestamp": "2026-06-20T14:20:00Z", "amount": 120000, "type": "CREDIT", "currentBalance": 609500, "narration": "UPI transfer"}
    ]

    # 1. Parse AA Banking Statement
    parsed_metrics = parse_rebit_aa_statement(mock_transactions)

    # 2. Extract Applicant Parameters
    applicant_data = record["applicant_info"]
    cibil = applicant_data["cibil_score"]
    vintage = applicant_data["vintage_months"]
    turnover = applicant_data["annual_gst_turnover"]

    # 3. Execute Decision Engine
    decision = evaluate_lender_match(cibil, vintage, turnover, parsed_metrics)

    return EvaluationResult(
        applicant_name=applicant_data["applicant_name"],
        cibil_score=cibil,
        parsed_banking_metrics=parsed_metrics,
        evaluation_decision=decision
    )

# ------------------------------------------------------------------------------
# Entry Point
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("aa_loan_engine:app", host="0.0.0.0", port=8000, reload=True)
