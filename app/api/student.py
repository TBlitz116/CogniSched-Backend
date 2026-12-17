from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.api.deps import require_role
from app.models.user import User, UserRole
from app.models.meeting import BookedMeeting, MeetingRequest, RequestStatus, MeetingPriority, MeetingTopic
from app.models.mapping import RoleMapping
from app.services.priority_service import classify
from pydantic import BaseModel
from datetime import datetime

router = APIRouter()


class NewRequestBody(BaseModel):
    prompt_text: str


class RequestOut(BaseModel):
    id: int
    prompt_text: str
    detected_priority: int | None
    detected_topic: str | None
    preferred_time_range: str | None
    status: str
    created_at: datetime
    summary: str | None = None

    class Config:
        from_attributes = True


@router.post("/new", response_model=RequestOut)
def submit_request(
    body: NewRequestBody,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.STUDENT)),
):
    mapping = db.query(RoleMapping).filter(RoleMapping.student_id == current_user.id).first()
    if not mapping:
        raise HTTPException(status_code=400, detail="You are not assigned to a TA yet")

    classification = classify(body.prompt_text)

    request = MeetingRequest(
        student_id=current_user.id,
        ta_id=mapping.ta_id,
        prompt_text=body.prompt_text,
        detected_priority=MeetingPriority(classification["priority"]),
        detected_topic=MeetingTopic(classification["topic"]),
        preferred_time_range=classification.get("extracted_time_hint"),
        status=RequestStatus.PENDING,
    )
    db.add(request)
    db.commit()
    db.refresh(request)

    result = RequestOut.model_validate(request)
    result.summary = classification.get("summary")
    return result


@router.get("/mine", response_model=list[RequestOut])
def my_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.STUDENT)),
):
    return db.query(MeetingRequest).filter(
        MeetingRequest.student_id == current_user.id
    ).order_by(MeetingRequest.created_at.desc()).all()


@router.get("/meetings")
def my_meetings(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.STUDENT)),
):
    """Returns booked meetings for the current student with Meet link and TA details."""
    meetings = (
        db.query(BookedMeeting)
        .filter(BookedMeeting.student_id == current_user.id)
        .order_by(BookedMeeting.start_time.asc())
        .all()
    )
    out = []
    for m in meetings:
        ta = db.query(User).filter(User.id == m.ta_id).first()
        req = db.query(MeetingRequest).filter(MeetingRequest.id == m.request_id).first()
        out.append({
            "id": m.id,
            "request_id": m.request_id,
            "start_time": m.start_time,
            "end_time": m.end_time,
            "google_meet_link": m.google_meet_link,
            "ta": {"id": ta.id, "name": ta.name, "email": ta.email} if ta else None,
            "topic": req.detected_topic.value if req and req.detected_topic else None,
            "prompt_text": req.prompt_text if req else None,
        })
    return out
