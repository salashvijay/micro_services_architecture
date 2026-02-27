"""
Microservices Architecture for Claims Processing
Multiple independent services communicating via APIs and message queues
Designed for horizontal scaling and resilience

Author: Vijaya Kumar Sala
"""

import json
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime
from fastapi import FastAPI, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field
import httpx
import asyncio
from enum import Enum


# ==================== Shared Models ====================

class ClaimStatus(str, Enum):
    PENDING = "pending"
    VALIDATED = "validated"
    ASSESSED = "assessed"
    AUTHORIZED = "authorized"
    NOTIFIED = "notified"
    REJECTED = "rejected"


class ClaimRequest(BaseModel):
    customer_id: str
    claim_type: str
    amount: float
    description: str = ""


class ClaimResponse(BaseModel):
    claim_id: str
    customer_id: str
    amount: float
    status: ClaimStatus
    created_at: str
    updated_at: str


class ValidationRequest(BaseModel):
    claim_id: str
    data: Dict[str, Any]


class ValidationResponse(BaseModel):
    claim_id: str
    is_valid: bool
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class AssessmentRequest(BaseModel):
    claim_id: str
    amount: float
    claim_type: str


class AssessmentResponse(BaseModel):
    claim_id: str
    risk_score: float
    risk_level: str
    recommendation: str


# ==================== 1. API Gateway ====================

class APIGateway:
    """
    API Gateway - Single entry point for all client requests
    Handles routing, rate limiting, authentication
    """
    
    def __init__(self):
        self.app = FastAPI(title="Claims API Gateway")
        self.services = {
            "claims": "http://localhost:8001",
            "validation": "http://localhost:8002",
            "assessment": "http://localhost:8003",
            "authorization": "http://localhost:8004",
            "notification": "http://localhost:8005"
        }
        self.setup_routes()
    
    def setup_routes(self):
        """Setup gateway routes"""
        
        @self.app.post("/api/claims")
        async def create_claim(request: ClaimRequest):
            """Create new claim through gateway"""
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"{self.services['claims']}/claims",
                    json=request.dict()
                )
                return response.json()
        
        @self.app.get("/api/claims/{claim_id}")
        async def get_claim(claim_id: str):
            """Get claim details through gateway"""
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.services['claims']}/claims/{claim_id}"
                )
                return response.json()
        
        @self.app.get("/api/claims")
        async def list_claims(customer_id: Optional[str] = None):
            """List claims through gateway"""
            async with httpx.AsyncClient() as client:
                response = await client.get(
                    f"{self.services['claims']}/claims",
                    params={"customer_id": customer_id}
                )
                return response.json()
        
        @self.app.get("/api/health")
        async def health_check():
            """Check all services health"""
            health_status = {}
            for service_name, service_url in self.services.items():
                try:
                    async with httpx.AsyncClient(timeout=2.0) as client:
                        response = await client.get(f"{service_url}/health")
                        health_status[service_name] = "healthy"
                except:
                    health_status[service_name] = "unhealthy"
            return {"status": "operational", "services": health_status}


# ==================== 2. Claims Service ====================

class ClaimsService:
    """
    Claims Service - Manages claim creation and retrieval
    Core service that other services depend on
    """
    
    def __init__(self):
        self.app = FastAPI(title="Claims Service")
        self.database = {}
        self.claim_counter = 0
        self.setup_routes()
    
    def setup_routes(self):
        """Setup claims service routes"""
        
        @self.app.post("/claims")
        async def create_claim(request: ClaimRequest):
            """Create new claim"""
            self.claim_counter += 1
            claim_id = f"CLM-{self.claim_counter:06d}"
            
            claim = {
                "claim_id": claim_id,
                "customer_id": request.customer_id,
                "amount": request.amount,
                "type": request.claim_type,
                "description": request.description,
                "status": ClaimStatus.PENDING,
                "created_at": datetime.now().isoformat(),
                "updated_at": datetime.now().isoformat()
            }
            
            self.database[claim_id] = claim
            
            logging.info(f"Created claim {claim_id}")
            return {"claim_id": claim_id, "status": "pending"}
        
        @self.app.get("/claims/{claim_id}")
        async def get_claim(claim_id: str):
            """Get claim details"""
            if claim_id not in self.database:
                raise HTTPException(status_code=404, detail="Claim not found")
            
            return self.database[claim_id]
        
        @self.app.get("/claims")
        async def list_claims(customer_id: Optional[str] = None):
            """List claims"""
            claims = list(self.database.values())
            
            if customer_id:
                claims = [c for c in claims if c["customer_id"] == customer_id]
            
            return {"claims": claims, "count": len(claims)}
        
        @self.app.put("/claims/{claim_id}/status")
        async def update_status(claim_id: str, status: str):
            """Update claim status"""
            if claim_id not in self.database:
                raise HTTPException(status_code=404, detail="Claim not found")
            
            self.database[claim_id]["status"] = status
            self.database[claim_id]["updated_at"] = datetime.now().isoformat()
            
            logging.info(f"Updated claim {claim_id} to {status}")
            return {"claim_id": claim_id, "status": status}
        
        @self.app.get("/health")
        async def health():
            return {"status": "healthy", "service": "claims"}


# ==================== 3. Validation Service ====================

class ValidationService:
    """
    Validation Service - Validates claim data
    Checks completeness, format, business rules
    """
    
    def __init__(self):
        self.app = FastAPI(title="Validation Service")
        self.setup_routes()
    
    def validate_claim(self, claim_data: Dict) -> ValidationResponse:
        """Validate claim data"""
        errors = []
        warnings = []
        
        # Check required fields
        if not claim_data.get("customer_id"):
            errors.append("customer_id is required")
        if not claim_data.get("amount") or claim_data["amount"] <= 0:
            errors.append("amount must be positive")
        if not claim_data.get("claim_type"):
            errors.append("claim_type is required")
        
        # Check business rules
        if claim_data.get("amount", 0) > 1000000:
            warnings.append("Amount exceeds typical threshold")
        
        return ValidationResponse(
            claim_id=claim_data.get("claim_id", "unknown"),
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings
        )
    
    def setup_routes(self):
        """Setup validation service routes"""
        
        @self.app.post("/validate")
        async def validate(request: Dict):
            """Validate claim"""
            result = self.validate_claim(request)
            logging.info(f"Validated claim - Valid: {result.is_valid}")
            return result.dict()
        
        @self.app.get("/health")
        async def health():
            return {"status": "healthy", "service": "validation"}


# ==================== 4. Assessment Service ====================

class AssessmentService:
    """
    Assessment Service - Assesses claim risk
    ML-based risk scoring and fraud detection
    """
    
    def __init__(self):
        self.app = FastAPI(title="Assessment Service")
        self.setup_routes()
    
    def assess_claim(self, claim_data: Dict) -> AssessmentResponse:
        """Assess claim risk"""
        amount = claim_data.get("amount", 0)
        claim_type = claim_data.get("claim_type", "")
        
        # Simple risk model
        base_risk = min(amount / 100000, 1.0)
        
        # Type modifiers
        type_risk = {
            "medical": 0.3,
            "accident": 0.5,
            "theft": 0.7,
            "natural_disaster": 0.6
        }.get(claim_type, 0.4)
        
        risk_score = (base_risk + type_risk) / 2
        
        # Risk level classification
        if risk_score > 0.7:
            risk_level = "high"
            recommendation = "escalate"
        elif risk_score > 0.4:
            risk_level = "medium"
            recommendation = "manual_review"
        else:
            risk_level = "low"
            recommendation = "auto_approved"
        
        return AssessmentResponse(
            claim_id=claim_data.get("claim_id"),
            risk_score=risk_score,
            risk_level=risk_level,
            recommendation=recommendation
        )
    
    def setup_routes(self):
        """Setup assessment service routes"""
        
        @self.app.post("/assess")
        async def assess(request: Dict):
            """Assess claim"""
            result = self.assess_claim(request)
            logging.info(f"Assessed claim - Risk: {result.risk_level}")
            return result.dict()
        
        @self.app.get("/health")
        async def health():
            return {"status": "healthy", "service": "assessment"}


# ==================== 5. Authorization Service ====================

class AuthorizationService:
    """
    Authorization Service - Authorizes claim payments
    Checks policies, coverage, approval limits
    """
    
    def __init__(self):
        self.app = FastAPI(title="Authorization Service")
        self.setup_routes()
    
    def authorize_claim(self, claim_data: Dict) -> Dict:
        """Authorize claim for payment"""
        amount = claim_data.get("amount", 0)
        risk_level = claim_data.get("risk_level", "medium")
        
        # Authorization rules
        if risk_level == "high":
            authorized = False
            reason = "high_risk_requires_review"
        elif amount > 50000:
            authorized = amount <= 100000  # Approval limit
            reason = "approval_limit_check" if not authorized else "approved"
        else:
            authorized = True
            reason = "auto_approved"
        
        return {
            "claim_id": claim_data.get("claim_id"),
            "authorized": authorized,
            "reason": reason,
            "approval_date": datetime.now().isoformat() if authorized else None
        }
    
    def setup_routes(self):
        """Setup authorization service routes"""
        
        @self.app.post("/authorize")
        async def authorize(request: Dict):
            """Authorize claim"""
            result = self.authorize_claim(request)
            logging.info(f"Authorization result: {result['authorized']}")
            return result
        
        @self.app.get("/health")
        async def health():
            return {"status": "healthy", "service": "authorization"}


# ==================== 6. Notification Service ====================

class NotificationService:
    """
    Notification Service - Sends notifications
    Email, SMS, webhook notifications
    """
    
    def __init__(self):
        self.app = FastAPI(title="Notification Service")
        self.notifications = []
        self.setup_routes()
    
    def send_notification(self, notification_data: Dict) -> Dict:
        """Send notification"""
        notification = {
            "id": len(self.notifications) + 1,
            "claim_id": notification_data.get("claim_id"),
            "customer_id": notification_data.get("customer_id"),
            "subject": notification_data.get("subject"),
            "message": notification_data.get("message"),
            "sent_at": datetime.now().isoformat(),
            "status": "sent"
        }
        
        self.notifications.append(notification)
        logging.info(f"Sent notification for claim {notification['claim_id']}")
        
        return notification
    
    def setup_routes(self):
        """Setup notification service routes"""
        
        @self.app.post("/notify")
        async def notify(request: Dict):
            """Send notification"""
            result = self.send_notification(request)
            return result
        
        @self.app.get("/notifications/{claim_id}")
        async def get_notifications(claim_id: str):
            """Get notifications for claim"""
            notifications = [
                n for n in self.notifications 
                if n["claim_id"] == claim_id
            ]
            return {"notifications": notifications}
        
        @self.app.get("/health")
        async def health():
            return {"status": "healthy", "service": "notification"}


# ==================== Orchestrator ====================

class ClaimsOrchestrator:
    """
    Orchestrates the multi-service workflow
    Coordinates calls between services
    """
    
    def __init__(self, base_url: str = "http://localhost"):
        self.base_url = base_url
        self.services = {
            "claims": f"{base_url}:8001",
            "validation": f"{base_url}:8002",
            "assessment": f"{base_url}:8003",
            "authorization": f"{base_url}:8004",
            "notification": f"{base_url}:8005"
        }
    
    async def process_claim(self, claim_request: Dict) -> Dict:
        """
        Process claim through entire workflow
        1. Create claim
        2. Validate
        3. Assess risk
        4. Authorize
        5. Notify
        """
        
        async with httpx.AsyncClient() as client:
            try:
                # Step 1: Create claim
                log_msg = "Step 1: Creating claim"
                print(log_msg)
                claim_response = await client.post(
                    f"{self.services['claims']}/claims",
                    json=claim_request
                )
                claim_id = claim_response.json()["claim_id"]
                claim_request["claim_id"] = claim_id
                
                # Step 2: Validate
                log_msg = "Step 2: Validating claim"
                print(log_msg)
                validation_response = await client.post(
                    f"{self.services['validation']}/validate",
                    json=claim_request
                )
                validation = validation_response.json()
                
                if not validation["is_valid"]:
                    await self._notify_rejection(
                        client, claim_id, "Validation failed", validation
                    )
                    return {"success": False, "reason": "validation_failed"}
                
                # Step 3: Assess risk
                log_msg = "Step 3: Assessing risk"
                print(log_msg)
                assessment_response = await client.post(
                    f"{self.services['assessment']}/assess",
                    json=claim_request
                )
                assessment = assessment_response.json()
                
                # Step 4: Authorize
                log_msg = "Step 4: Authorizing claim"
                print(log_msg)
                auth_request = {
                    "claim_id": claim_id,
                    "amount": claim_request.get("amount"),
                    "risk_level": assessment.get("risk_level")
                }
                authorization_response = await client.post(
                    f"{self.services['authorization']}/authorize",
                    json=auth_request
                )
                authorization = authorization_response.json()
                
                # Step 5: Notify
                log_msg = "Step 5: Sending notification"
                print(log_msg)
                notification_request = {
                    "claim_id": claim_id,
                    "customer_id": claim_request.get("customer_id"),
                    "subject": f"Claim {claim_id} Status Update",
                    "message": f"Authorization: {authorization.get('authorized')}"
                }
                await client.post(
                    f"{self.services['notification']}/notify",
                    json=notification_request
                )
                
                return {
                    "success": True,
                    "claim_id": claim_id,
                    "validation": validation,
                    "assessment": assessment,
                    "authorization": authorization
                }
            
            except Exception as e:
                logging.error(f"Orchestration error: {e}")
                return {"success": False, "error": str(e)}
    
    async def _notify_rejection(self, client, claim_id: str, reason: str, details: Dict):
        """Send rejection notification"""
        await client.post(
            f"{self.services['notification']}/notify",
            json={
                "claim_id": claim_id,
                "subject": "Claim Rejected",
                "message": f"{reason}: {details}"
            }
        )


# ==================== Main Runner ====================

def run_services():
    """Run all services"""
    import uvicorn
    import threading
    
    # Initialize services
    gateway = APIGateway()
    claims = ClaimsService()
    validation = ValidationService()
    assessment = AssessmentService()
    authorization = AuthorizationService()
    notification = NotificationService()
    
    # Start each service in separate thread
    services = [
        ("API Gateway", gateway.app, 8000),
        ("Claims Service", claims.app, 8001),
        ("Validation Service", validation.app, 8002),
        ("Assessment Service", assessment.app, 8003),
        ("Authorization Service", authorization.app, 8004),
        ("Notification Service", notification.app, 8005),
    ]
    
    threads = []
    for name, app, port in services:
        def run_service(app, port, name):
            print(f"Starting {name} on port {port}")
            uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
        
        thread = threading.Thread(target=run_service, args=(app, port, name), daemon=True)
        thread.start()
        threads.append(thread)
    
    # Keep services running
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_services()
