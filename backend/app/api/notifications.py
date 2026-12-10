from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.api.errors import SERVICE_ERRORS, http_error
from app.core.config import (
    NOTIFICATION_LIST_DEFAULT_LIMIT,
    NOTIFICATION_LIST_MAX_LIMIT,
    NOTIFICATION_LIST_MIN_LIMIT,
    NOTIFICATION_LIST_MIN_OFFSET,
    NOTIFICATION_READ_ROUTE,
    NOTIFICATION_ROUTE,
    NOTIFICATION_SETTINGS_ROUTE,
    NOTIFICATIONS_READ_ALL_ROUTE,
    NOTIFICATIONS_READ_ROUTE,
    NOTIFICATIONS_ROUTE_PREFIX,
    NOTIFICATIONS_ROUTE_TAG,
    ROUTE_ROOT,
)
from app.database.models import User
from app.database.session import get_db
from app.schemas.notification import NotificationPage, NotificationSettings
from app.services.notifications.notifications import (
    delete_notification,
    delete_read_notifications,
    list_notifications,
    mark_all_read,
    mark_read,
    read_settings,
    update_settings,
)

router = APIRouter(prefix=NOTIFICATIONS_ROUTE_PREFIX, tags=[NOTIFICATIONS_ROUTE_TAG])

# Every route needs a signed-in user and only reaches that user's notifications (MS3 §1.1.6).


# List the user's notifications, newest first, with the number still unread.
# Source: T4.39 (bell with the unread count; the list opens newest first).
@router.get(ROUTE_ROOT, response_model=NotificationPage)
def read_all(
    limit: int = Query(
        default=NOTIFICATION_LIST_DEFAULT_LIMIT, ge=NOTIFICATION_LIST_MIN_LIMIT, le=NOTIFICATION_LIST_MAX_LIMIT
    ),
    offset: int = Query(default=NOTIFICATION_LIST_MIN_OFFSET, ge=NOTIFICATION_LIST_MIN_OFFSET),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return list_notifications(db, user, limit=limit, offset=offset)


# The email choice of Settings → Notifications; off until the user turns it on.
# Source: T4.39 (optional email, off by default, one switch in Settings).
@router.get(NOTIFICATION_SETTINGS_ROUTE, response_model=NotificationSettings)
def read_email_settings(user: User = Depends(get_current_user)):
    return read_settings(user)


@router.patch(NOTIFICATION_SETTINGS_ROUTE, response_model=NotificationSettings)
def update_email_settings(
    body: NotificationSettings, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return update_settings(db, user, body)


# Mark every notification of the user as read, which clears the bell's count.
# Source: T4.39 ("Mark all as read" clears the count).
@router.post(NOTIFICATIONS_READ_ALL_ROUTE, status_code=status.HTTP_204_NO_CONTENT)
def read_everything(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    mark_all_read(db, user)


# Mark one notification as read, when the user opens it.
# Source: T4.39 (opening a notification marks it as read).
@router.post(NOTIFICATION_READ_ROUTE, status_code=status.HTTP_204_NO_CONTENT)
def read_one(notification_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        mark_read(db, user, notification_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc


# Delete the notifications already read; declared before NOTIFICATION_ROUTE, which would also match its path.
# Source: T4.39 (notifications page: delete).
@router.delete(NOTIFICATIONS_READ_ROUTE, status_code=status.HTTP_204_NO_CONTENT)
def delete_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    delete_read_notifications(db, user)


@router.delete(NOTIFICATION_ROUTE, status_code=status.HTTP_204_NO_CONTENT)
def delete_one(notification_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        delete_notification(db, user, notification_id)
    except SERVICE_ERRORS as exc:
        raise http_error(exc) from exc
